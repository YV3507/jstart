# core/services/agent.py
"""
Agent 服务 — 工具调用循环与多步推理引擎。

职责：
  在 LLM 对话基础上附加工具调用能力，使机器人能够自主执行联网搜索、
  知识库查询、记忆检索等操作以回答用户问题。

核心循环（agent_run_loop）：
  1. LLM 生成回复（可能含 tool_calls 请求）
  2. 若有工具调用 → 执行工具 → 将结果追加到消息序列 → 跳回步骤 1
  3. 若无工具调用 → 返回最终回复文本

功能特性：
  - 工具注册：通过 ToolRegistry 管理所有可用工具，按需启用/禁用
  - 水位检测：监控上下文 token 使用量，黄色水位回收工具对，红色水位自动压缩
  - 结果卸载：工具返回结果过长时自动裁剪（LLM 已读确认）
  - 缓存预热：对工具调用回复做预填充，提高 LLM 缓存命中率
  - 并发安全：Agent 历史采用延迟提交（本地副本 + per-conversation 锁 append）

关联文档：
  - 工具系统基类：base/tool_base.py
  - Agent 压缩逻辑：core/services/agent_compaction.py
  - Agent 配置：config/fields/agent.py（AGENT_* 系列）
  - RTK 裁剪：utils/text/rtk_filter.py
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
from pathlib import (
    Path,  # noqa: F401 — 保留引自用测试 patch('core.services.agent.Path.cwd', ...)
)
from typing import TYPE_CHECKING, Any

import httpx
from openai._exceptions import OpenAIError

from base.configurable import Configurable
from base.service_registry import Services
from base.tool_base import BaseTool, ToolRegistry, collect_tool_images
from core.agent_session import get_current_session
from core.agent_trace import (
    create_agent_trace,
    get_agent_trace,
    reset_agent_trace,
    set_agent_trace,
)
from core.config_view import AgentServiceConfig, ToolConfig
from core.tools import (
    FetchUrlTool,
    GenerateImageTool,
    GetFriendMsgHistoryTool,
    GetGroupMsgHistoryTool,
    GetMemeImageByIdTool,
    GetMemeImageByKeywordTool,
    ListMemesTool,
    OniWikiTool,
    ReadToolResultTool,
    SearchMemoryTool,
    SendReplyTool,
    SystemTimeTool,
    WaitTool,
    WebSearchTool,
)
from core.tools.adjust_effort import AdjustEffortTool
from core.tools.skill_execution import SkillExecutionTool
from utils.effort_utils import get_effort_config
from utils.infra.errors import RateLimitExceeded
from utils.infra.logger import logger
from utils.infra.token_counter import estimate_messages_tokens
from utils.state import bg_tasks
from utils.text.text_utils import mask_qq

from .agent_compaction import AgentCompactionMixin
from .agent_hook_mixin import AgentHookMixin

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

# ── 全局工具注册表 ──────────────────────────────────────────────
# 内置 8 个 Agent 工具，每个工具注册时可配置以下特性（在 tool 类属性中声明）：
#   - enable_rtk: bool          — 是否启用 RTK 实时冗余裁剪（工具输出过长时自动压缩）
#   - output_filter: callable   — RTK 裁剪函数，接受 str 返回 (str, saved_chars)
#   - requires_conversation_id  — 是否需要传入 conversation_id（如 search_memory）
#   - warm_cache: bool          — 是否支持缓存预热（Agent 在工具结果注入量大时预填充 LLM 缓存）
#
# 工具的启用/禁用由 ToolConfig 控制（config/fields/agent.py 的 ENABLE_* 系列），
# 在 get_tools() 中根据配置过滤返回。新增工具只需在此注册 + 在 ToolConfig 加开关。
#
# 当前注册的工具列表：
#   SearchMemoryTool       — 语义检索长期记忆（需 conversation_id）
#   WebSearchTool          — 联网搜索（阿里云 IQS / DuckDuckGo / Brave / Tavily 多引擎）
#   OniWikiTool            — 缺氧知识库查询：本地 Markdown 数据库（data/oni_rag）优先，
#                            top_k=1 查找 / top_k>1 搜索 + 分类过滤，命中即后台刷新
#                            写回 Markdown（原 oni_rag_search 已于 2026-08 并入）
#   FetchUrlTool           — 通用 URL 内容获取
#   SystemTimeTool         — 获取当前系统时间（零外部依赖）
#   GetGroupMsgHistoryTool — 查询指定群的近期聊天记录
#   GetFriendMsgHistoryTool— 查询与指定好友的近期聊天记录
#   SkillExecutionTool     — 执行用户自定义 Skills（沙箱隔离）
# ── 工具返回图片（视觉识别）────────────────────────────────
# 工具结果只能是文本；开启主模型视觉识别后，工具可通过 emit_tool_image()
# 附带原图，由这里以多模态 user 消息注入后续 LLM 请求。
_TOOL_IMAGE_MAX_COUNT = 4
_TOOL_IMAGE_MAX_BYTES = 8 * 1024 * 1024


def _image_mime_type(image_data: bytes) -> str:
    """按文件头推断图片 MIME 类型（无法识别时默认 image/jpeg）。"""
    if image_data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if image_data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if image_data[:4] == b"RIFF" and image_data[8:12] == b"WEBP":
        return "image/webp"
    if image_data.startswith(b"BM"):
        return "image/bmp"
    return "image/jpeg"


def _build_tool_image_message(images: list[bytes]) -> dict:
    """构造携带工具返回图片的多模态 user 消息。

    Args:
        images: 工具通过 emit_tool_image() 发出的图片数据

    Returns:
        {"role": "user", "content": [text, image_url, ...]}
    """
    parts: list[dict[str, Any]] = [
        {"type": "text", "text": "（工具返回的图片如下，请结合图片内容回答）"}
    ]
    for image_data in images[:_TOOL_IMAGE_MAX_COUNT]:
        if not image_data or len(image_data) > _TOOL_IMAGE_MAX_BYTES:
            continue
        encoded = base64.b64encode(image_data).decode("ascii")
        parts.append({
            "type": "image_url",
            "image_url": {
                "url": f"data:{_image_mime_type(image_data)};base64,{encoded}"
            },
        })
    return {"role": "user", "content": parts}


_tool_registry = ToolRegistry()
_tool_registry.register(SearchMemoryTool())
_tool_registry.register(SendReplyTool())
_tool_registry.register(WebSearchTool())
_tool_registry.register(OniWikiTool())
_tool_registry.register(FetchUrlTool())
_tool_registry.register(SystemTimeTool())
_tool_registry.register(GetGroupMsgHistoryTool())
_tool_registry.register(GetFriendMsgHistoryTool())
_tool_registry.register(ListMemesTool())
_tool_registry.register(GetMemeImageByIdTool())
_tool_registry.register(GetMemeImageByKeywordTool())
_tool_registry.register(SkillExecutionTool())
_tool_registry.register(ReadToolResultTool())
_tool_registry.register(WaitTool())
_tool_registry.register(GenerateImageTool())

# ── fire-and-forget 后台任务追踪 ─────────────────────────────
# 保持强引用防止任务被 GC 提前回收，完成时自动清理（统一设施见 utils/state/bg_tasks.py）


class AgentService(Configurable, AgentCompactionMixin, AgentHookMixin):
    """Agent 服务，提供工具调用循环"""
    _config_cls = AgentServiceConfig

    def __init__(self, cfg: AgentServiceConfig | None = None):
        super().__init__(cfg)
        self.tool_registry = _tool_registry
        # 上一轮的 prompt token 数（由 run 方法在每次 LLM 调用后更新）
        # AgentService 是全局单例，多会话并发共享实例；水位追踪必须
        # per-conversation 隔离，否则跨会话串扰导致水位误判。
        self.last_prompt_tokens: int = 0
        self._prompt_tokens_by_cid: dict[str, int] = {}

    def get_tools(self) -> list[dict[str, Any]]:
        """获取当前启用的工具列表（OpenAI 格式），已禁用的工具不返回"""
        cfg = ToolConfig.from_global()
        enable_map = {
            "search_memory":    cfg.enable_search_memory,
            "web_search":       cfg.enable_web_search,
            # 合并后的缺氧知识库工具：任一旧开关开启即启用（ENABLE_ONI_RAG_SEARCH 为兼容别名）
            "query_oni_wiki":   cfg.enable_query_oni_wiki or cfg.enable_oni_rag_search,
            "fetch_url":        cfg.enable_fetch_url,
            "get_system_time":  cfg.enable_get_system_time,
            "execute_skill":    cfg.enable_skill_execution,
            "get_group_msg_history":  cfg.enable_get_group_msg_history,
            "get_friend_msg_history": cfg.enable_get_friend_msg_history,
            "list_memes":             cfg.enable_list_memes,
            "get_meme_image_by_id":   cfg.enable_get_meme_image,
            "get_meme_image_by_keyword": cfg.enable_get_meme_image_by_keyword,
            "send_reply":              cfg.enable_send_reply_tool,
            "wait":                    cfg.enable_wait_tool,
            "generate_image":          cfg.enable_agnes_image,
        }
        return [
            func for func in self.tool_registry.to_openai_functions()
            if enable_map.get(func["function"]["name"], True)
        ]

    async def execute_tool(self, tool_name: str, arguments: dict, conversation_id: str) -> str:
        """执行单个工具调用并返回结果文本。

        Args:
            tool_name: 工具名称（来自 LLM 的 tool_call.function.name）
            arguments: 工具参数字典
            conversation_id: 当前会话 ID（工具声明 requires_conversation_id 时自动注入）

        Returns:
            工具执行结果；工具不存在 / 超时 / 异常时返回错误描述文本
        """
        tool = self.tool_registry.get(tool_name)
        if not tool:
            return f"错误：未找到工具 {tool_name}"
        if tool.requires_conversation_id and "conversation_id" not in arguments:
            arguments["conversation_id"] = conversation_id
        try:
            tool_timeout = self._get_cfg().agent_tool_timeout
            override = getattr(tool, "timeout_seconds", None)
            if isinstance(override, (int, float)) and override > 0:
                tool_timeout = float(override)
            result = await asyncio.wait_for(tool.execute(**arguments), timeout=tool_timeout)
            if isinstance(tool, BaseTool) and tool.enable_rtk:
                filtered, saved_chars = tool.output_filter(result)
                if saved_chars > 0:
                    saved_tokens = max(1, round(saved_chars / 4))
                    logger.debug(f"rtk: {tool_name} saved {saved_tokens} tokens ({saved_chars} chars)")
                result = filtered
            return result
        except asyncio.TimeoutError:
            logger.error(f"工具 {tool_name} 执行超时")
            return f"工具 {tool_name} 执行超时，请稍后再试"
        except Exception as e:
            logger.error(f"工具 {tool_name} 执行失败: {e}")
            return f"工具执行失败：{e!s}"

    async def run(
        self,
        initial_messages: list[dict[str, Any]],
        conversation_id: str,
        send_func: Callable[[Any], Awaitable[None]] | None = None,
        max_iterations: int | None = None,
        timeout: int | None = None,
        initial_effort: str = "low",
    ) -> str:
        """运行 Agent 工具调用循环，返回最终回复文本。

        Args:
            initial_messages: 初始消息序列（含系统提示词与对话历史）
            conversation_id: 会话 ID，用于水位追踪、压缩摘要与记忆检索的隔离
            send_func: 可选发送函数，供部分工具/插件向用户推送中间消息
            max_iterations: 最大迭代次数，默认取 AgentServiceConfig.agent_max_iterations
            timeout: 整体超时（秒），默认取 AgentServiceConfig.agent_timeout
            initial_effort: 初始资源预算级别（"low"/"medium"/"high"）

        Returns:
            最终回复文本；超时或异常时返回对应的兜底提示
        """
        cfg = self._get_cfg()
        max_iterations = max_iterations or cfg.agent_max_iterations
        timeout = timeout or cfg.agent_timeout

        llm_service = Services.llm()
        if llm_service is None:
            logger.error("LLM 服务未注册，无法运行 Agent")
            return "AI服务不可用，请稍后再试"

        # 初始化消息序列：确保系统提示词始终在首位
        messages = self._sync_messages(initial_messages, conversation_id)
        tools = self.get_tools()

        # 运行追踪：runner 已创建则复用（它负责 finish）；否则自建兜底 trace，
        # 覆盖 direct/群聊等不经过 runner 的调用路径。
        trace = get_agent_trace()
        trace_token = None
        if trace is None:
            trace = create_agent_trace(conversation_id=str(conversation_id or ""))
            if trace is not None:
                trace_token = set_agent_trace(trace)

        # 创建任务
        task = asyncio.create_task(
            self._run_loop(llm_service, messages, tools, conversation_id, max_iterations, initial_effort)
        )

        try:
            result = await asyncio.wait_for(task, timeout=timeout)
            if trace_token is not None and trace is not None:
                trace.finish(status="replied", sent=False, text=result)
            return result
        except asyncio.TimeoutError:
            if trace_token is not None and trace is not None:
                trace.finish(status="timeout")
            if not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    safe_cid = mask_qq(conversation_id.rsplit("_", maxsplit=1)[-1]) if "_" in conversation_id else conversation_id
                    logger.warning(f"Agent 执行超时并已取消 (conversation_id={safe_cid})")
                except Exception as e:
                    logger.error(f"Agent 取消过程中出现异常: {e}")
            return "抱歉，处理时间过长，请稍后再试。"
        except Exception as e:
            logger.error(f"Agent 执行异常: {e}", exc_info=True)
            if trace_token is not None and trace is not None:
                trace.finish(status="error", error=f"{type(e).__name__}: {e}")
            return "Agent 处理失败，请稍后再试。"
        finally:
            # 会话结束清理 per-conversation 水位条目，防止 _prompt_tokens_by_cid 无限增长
            self._prompt_tokens_by_cid.pop(conversation_id, None)
            if trace_token is not None:
                reset_agent_trace(trace_token)

    # ── 核心运行循环 ──────────────────────────────────────────────

    async def _run_loop(self, llm_service, messages, tools, conversation_id, max_iterations, initial_effort="low"):
        """实际的 Agent 循环，集成了水位检测、自动压缩与 effort 自调节。

        单次迭代的职责已拆分到独立方法（保持循环骨架可读）：
          - _manage_water_level     — 水位检测后的压缩/回收/MicroCompact
          - _build_messages_with_effort — 注入当前 effort 上下文
          - _apply_effort_adjust    — 处理 _adjust_effort 工具调用
          - _execute_actual_tools   — 执行实际工具调用（含结果卸载/预算/预热）
        """
        iteration = 0
        final_answer = None
        cfg = self._get_cfg()
        warm_chars_threshold = cfg.warm_cache_chars_threshold
        plugin_data = {}  # 插件共享状态（跨迭代持久化）

        # ── Effort 自调节状态 ──
        effort = initial_effort
        effort_cooldown = getattr(cfg, "effort_adjust_cooldown", 3)
        effort_max_level = getattr(cfg, "effort_adjust_max_level", "high")
        last_effort_change_iteration = -effort_cooldown  # 首次调整总是允许
        effort_levels = ["low", "medium", "high"]

        # 注入 AdjustEffortTool
        adjust_effort_tool = AdjustEffortTool()
        all_tools = [*tools, adjust_effort_tool.to_openai_function()]
        # 追踪用：请求侧实际传给 LLM 的工具名（判断是否「没把 tools 给模型」）
        tool_names = ",".join(
            str((tool or {}).get("function", {}).get("name", ""))
            for tool in all_tools
        )

        while iteration < max_iterations:
            iteration += 1

            # 构建插件上下文（plugin_data 跨迭代共享同一字典）
            plugin_ctx = self._build_plugin_ctx(
                conversation_id=conversation_id,
                iteration=iteration,
                plugin_data=plugin_data,
            )

            # 水位检测 + 自动压缩
            level, score = self._calc_water_level(cfg, conversation_id)
            logger.debug(f"Agent 水位: {level} (score={score:.2%})")
            messages = await self._manage_water_level(
                llm_service, messages, conversation_id, cfg, level, score
            )

            # 防御性清理：确保消息序列中没有孤立的 tool 消息
            messages = self._sanitize_messages(messages)

            # 会话 inbox：把「思考期间」到达的新消息并入当前迭代
            self._drain_session_events(messages)

            # 插件钩子：压缩完成后 — 可修正消息结构或重新注入上下文
            await self._trigger_after_compaction(messages, plugin_ctx)

            # 本地 token 估算
            local_estimation = estimate_messages_tokens(messages, cfg.llm_model)
            if local_estimation > 0:
                self._set_prompt_tokens(conversation_id, local_estimation)

            # 插件钩子：LLM 调用前
            await self._trigger_before_llm(messages, plugin_ctx)

            # 注入当前 effort 上下文到消息序列（作为系统级提示）
            # 让 AI 知道当前资源预算级别
            messages_with_effort = self._build_messages_with_effort(messages, effort)

            # 使用 effort 对应的模型和参数调用 LLM
            effort_config = get_effort_config(cfg, effort)
            trace = get_agent_trace()
            llm_started = time.monotonic()
            try:
                call_kwargs = {
                    "messages": messages_with_effort,
                    "tools": all_tools,
                    "model": effort_config.model,
                    "temperature": effort_config.temperature,
                }
                if effort_config.max_tokens > 0:
                    call_kwargs["max_tokens"] = effort_config.max_tokens
                message = await llm_service.call_with_tools(**call_kwargs)
            except RateLimitExceeded as e:
                logger.warning(f"Agent 限流: {e}")
                if trace is not None:
                    trace.llm_call(
                        model=str(effort_config.model),
                        iteration=iteration,
                        message_count=len(messages_with_effort),
                        duration_ms=int((time.monotonic() - llm_started) * 1000),
                        tool_count=len(all_tools),
                        tool_names=tool_names,
                        error=f"RateLimitExceeded: {e}",
                    )
                return "系统繁忙，请稍后再试。"
            except OpenAIError as e:
                logger.error(f"Agent LLM 调用失败: {e}")
                if trace is not None:
                    trace.llm_call(
                        model=str(effort_config.model),
                        iteration=iteration,
                        message_count=len(messages_with_effort),
                        duration_ms=int((time.monotonic() - llm_started) * 1000),
                        tool_count=len(all_tools),
                        tool_names=tool_names,
                        error=f"OpenAIError: {e}",
                    )
                return "AI服务暂时不可用，请稍后再试。"
            except httpx.HTTPError as e:
                logger.error(f"Agent LLM 网络错误: {e}", exc_info=True)
                if trace is not None:
                    trace.llm_call(
                        model=str(effort_config.model),
                        iteration=iteration,
                        message_count=len(messages_with_effort),
                        duration_ms=int((time.monotonic() - llm_started) * 1000),
                        tool_count=len(all_tools),
                        tool_names=tool_names,
                        error=f"HTTPError: {e}",
                    )
                return "AI服务网络异常，请稍后再试。"

            if trace is not None:
                trace.llm_call(
                    model=str(effort_config.model),
                    iteration=iteration,
                    message_count=len(messages_with_effort),
                    duration_ms=int((time.monotonic() - llm_started) * 1000),
                    response=str(getattr(message, "content", "") or ""),
                    tool_calls=[
                        tc.function.name
                        for tc in (getattr(message, "tool_calls", None) or [])
                    ],
                    tool_count=len(all_tools),
                    tool_names=tool_names,
                    finish_reason=getattr(
                        llm_service, "_last_finish_reason", None
                    ),
                    # token 用量（成本观测）；服务未提供时为 None
                    usage=getattr(llm_service, "_last_usage", None),
                )

            # 备选：API 返回后也更新（本地估算不可用时兜底）
            # 注意：不使用 _cache_tracker.total_prompt_tokens 作为后备，
            # 因为是全局累加值，会导致水位检测假阳性。
            # 兜底策略：保持 last_prompt_tokens 为 0，水位检测自动返回绿色。

            # 检查是否有工具调用请求
            if message.tool_calls:
                # 统一转为 dict
                messages.append(_ensure_dict(message))

                # 先分离 _adjust_effort 工具调用（不传递给实际工具执行器）
                actual_calls = []
                for tool_call in message.tool_calls:
                    if tool_call.function.name == "_adjust_effort":
                        effort, last_effort_change_iteration = self._apply_effort_adjust(
                            tool_call, messages,
                            effort=effort,
                            iteration=iteration,
                            effort_cooldown=effort_cooldown,
                            effort_max_level=effort_max_level,
                            effort_levels=effort_levels,
                            last_change_iteration=last_effort_change_iteration,
                        )
                        continue
                    actual_calls.append(tool_call)

                if actual_calls:
                    await self._execute_actual_tools(
                        actual_calls, messages,
                        conversation_id=conversation_id,
                        cfg=cfg,
                        plugin_ctx=plugin_ctx,
                        warm_chars_threshold=warm_chars_threshold,
                        llm_service=llm_service,
                    )
                # 如果只有 _adjust_effort 调用（actual_calls 为空），则继续循环
                # 工具批次结束后同样感知 inbox 中新到的消息
                self._drain_session_events(messages)
            else:
                final_msg = _ensure_dict(message)
                # 将最终回复并入 messages：插件 on_before_output 按契约
                # （docs/plugin-development.md）修改 messages[-1]["content"]
                # 或追加辅助消息；此前最终消息未并入且 final_answer 在钩子
                # 前赋值，导致插件对最终回复的任何修改全部失效。
                messages.append(final_msg)

                # 插件钩子：最终输出前
                plugin_ctx["final_answer"] = final_msg.get("content")
                await self._trigger_before_output(messages, plugin_ctx)
                # 钩子执行后重读，确保插件修改生效
                final_answer = final_msg.get("content")

                break

        if final_answer is None:
            final_answer = "Agent 达到最大迭代次数，未能生成回答。"
        elif not final_answer.strip():
            # 模型返回了空 content 且无工具调用：不误导为"达到最大迭代次数"
            final_answer = "（模型未生成回复内容）"
        return final_answer

    def _drain_session_events(self, messages: list[dict]) -> None:
        """把会话 inbox 中「思考期间」到达的新消息注入当前消息序列。

        P1：同轮感知——agent 运行期间到达的消息不丢失、不另起一轮，
        而是作为一条 user 消息插入，供模型在后续迭代中一并考虑；
        重启恢复的会话额外注入一次性时间提示。
        """
        session = get_current_session()
        if session is None:
            return
        notice = session.consume_resume_notice()
        batch = session.drain_pending()
        if not batch and not notice:
            return
        lines: list[str] = []
        if notice:
            lines.append(notice)
        if batch:
            lines.append("（思考期间收到的新消息，请在本次回复中一并考虑）")
            for event in batch:
                who = event.sender_id or event.platform or "unknown"
                try:
                    clock = time.strftime("%H:%M:%S", time.localtime(event.ts))
                except (OverflowError, OSError, ValueError):
                    clock = "--:--:--"
                lines.append(f"- [{clock}] {who}: {event.text}")
        messages.append({"role": "user", "content": "\n".join(lines)})
        logger.debug(f"Agent 会话注入 {len(batch)} 条新消息（会话 inbox 已清空）")

    # ── _run_loop 拆分出的独立方法 ──────────────────────────────

    async def _manage_water_level(self, llm_service, messages, conversation_id, cfg, level, score):
        """按水位执行自动压缩/工具对回收/MicroCompact，返回更新后的消息序列。

        - 红色水位：触发自动压缩（_execute_compaction 内部按成败维护 backoff）
        - 黄色水位：触发工具对回收
        - 绿/黄水位：MicroCompact 清理过期工具结果（不阻塞 LLM 主路径）
        """
        if level == self.WATER_LEVEL_RED:
            logger.info(f"水位红色 ({score:.1%})，触发自动压缩")
            messages = await self._execute_compaction(
                llm_service, messages, conversation_id, cfg
            )
            # backoff 计数由 _execute_compaction 内部按成败处理：
            # 压缩成功时 reset_backoff 清零、失败时 record_failure 递增。
            # 此处不再无条件重置，否则失败计数每次都被清零、保护失效。
            self._reset_prompt_tokens(conversation_id)
        elif level == self.WATER_LEVEL_YELLOW:
            excess = int((score - cfg.water_level_yellow_ratio) * cfg.context_window_size)
            logger.info(f"水位黄色 ({score:.1%})，触发工具对回收")
            messages = await self._recycle_tool_pairs_if_needed(
                messages, conversation_id, excess
            )

        # MicroCompact: 水位绿/黄时清理过期工具结果（不阻塞 LLM 主路径）
        if level in (self.WATER_LEVEL_GREEN, self.WATER_LEVEL_YELLOW):
            messages = self._micro_compact(messages, conversation_id, cfg)
        return messages

    @staticmethod
    def _build_messages_with_effort(messages: list[dict], effort: str) -> list[dict]:
        """注入当前 effort 上下文到消息序列（作为系统级提示），让 AI 知道当前资源预算级别。

        剥离本地内部字段（_created_at / _plugin_meta）避免污染缓存键，
        并在第一条 system 消息之后、其他消息之前插入。
        """
        effort_context_msg = {
            "role": "system",
            "content": f"[当前资源预算: effort={effort}] 你可以调用 _adjust_effort 工具调整下一轮的资源预算。"
        }
        messages_with_effort = _strip_internal_fields(messages)  # 剥离内部字段，避免污染缓存键
        # 在第一条 system 消息之后、其他消息之前插入 effort 上下文
        insert_pos = 1 if messages_with_effort and messages_with_effort[0].get("role") == "system" else 0
        messages_with_effort.insert(insert_pos, effort_context_msg)
        return messages_with_effort

    def _apply_effort_adjust(
        self,
        tool_call,
        messages: list[dict],
        *,
        effort: str,
        iteration: int,
        effort_cooldown: int,
        effort_max_level: str,
        effort_levels: list[str],
        last_change_iteration: int,
    ) -> tuple[str, int]:
        """处理 _adjust_effort 工具调用，返回调整后的 (effort, last_change_iteration)。

        未实际调整（冷却期内 / 已是目标级别 / 非法级别降级 / 解析失败）时
        如实告知模型当前级别，避免谎报"已调整"误导后续决策。
        工具结果会追加到 messages（内容以 "effort 已调整为:" 开头，
        状态性工具结果识别标记）。
        """
        adjust_desc = f"未调整，当前仍为 {effort}"
        try:
            args = json.loads(tool_call.function.arguments)
            new_level = args.get("level", "low")
            reason = args.get("reason", "")

            # 冷却期检查
            can_adjust = (iteration - last_change_iteration) >= effort_cooldown
            # 上限检查（含非法 level 降级）
            try:
                level_idx = effort_levels.index(new_level)
            except ValueError:
                new_level = "low"
                level_idx = 0
            if level_idx > effort_levels.index(effort_max_level):
                new_level = effort_max_level

            if can_adjust and new_level != effort:
                old_level = effort
                effort = new_level
                last_change_iteration = iteration
                logger.info(
                    f"Agent 自主调整 effort: {old_level} → {effort} "
                    f"(迭代#{iteration}, 原因: {reason})"
                )
                adjust_desc = f"已调整 {old_level} → {effort}"
        except Exception as e:
            logger.warning(f"Agent 解析 _adjust_effort 参数失败: {e}，忽略本次调整")

        # 添加 effort_adjust 工具结果到消息序列（对 AI 可见）
        messages.append({
            "tool_call_id": tool_call.id,
            "role": "tool",
            "content": f"effort 已调整为: {effort} ({adjust_desc}, 当前迭代: #{iteration})"
        })
        return effort, last_change_iteration

    async def _execute_actual_tools(
        self,
        actual_calls,
        messages: list[dict],
        *,
        conversation_id: str,
        cfg,
        plugin_ctx: dict,
        warm_chars_threshold: int,
        llm_service,
    ) -> None:
        """执行实际工具调用（非 _adjust_effort）：参数解析/插件钩子/结果卸载/预算控制/缓存预热。

        工具结果直接追加到 messages；注入量大时异步预热 LLM 缓存。
        """
        tool_responses = []
        total_result_chars = 0
        collected_images: list[bytes] = []
        trace = get_agent_trace()
        for tool_call in actual_calls:
            tool_name = tool_call.function.name
            try:
                arguments = json.loads(tool_call.function.arguments)
            except json.JSONDecodeError as e:
                # LLM 偶发产生非法 JSON：降级为该次工具调用的错误结果，
                # 让循环继续，而非整轮 Agent 对话失败
                logger.warning(f"Agent 工具参数 JSON 解析失败 ({tool_name}): {e}")
                if trace is not None:
                    trace.tool_call(
                        name=tool_name,
                        arguments=tool_call.function.arguments,
                        duration_ms=0,
                        ok=False,
                        error=f"invalid JSON: {e}",
                    )
                tool_responses.append({
                    "tool_call_id": tool_call.id,
                    "role": "tool",
                    "content": f"工具参数解析失败（非法 JSON），请修正后重试: {e}",
                })
                continue
            logger.debug(f"Agent 调用工具: {tool_name}, 参数: {arguments}")

            # 插件钩子：工具执行前
            await self._trigger_before_tool(tool_name, arguments, plugin_ctx)

            tool_started = time.monotonic()
            try:
                with collect_tool_images() as tool_images:
                    raw_result = await self.execute_tool(tool_name, arguments, conversation_id)
                collected_images.extend(tool_images)
            except Exception as exc:
                if trace is not None:
                    trace.tool_call(
                        name=tool_name,
                        arguments=arguments,
                        duration_ms=int((time.monotonic() - tool_started) * 1000),
                        ok=False,
                        error=f"{type(exc).__name__}: {exc}",
                    )
                raise

            if trace is not None:
                trace.tool_call(
                    name=tool_name,
                    arguments=arguments,
                    duration_ms=int((time.monotonic() - tool_started) * 1000),
                    ok=True,
                    result=str(raw_result),
                )

            # 插件钩子：工具执行后
            raw_result = await self._trigger_after_tool(tool_name, raw_result, plugin_ctx)

            # 工具结果卸载
            processed_result = await self._tool_result_for_llm(
                raw_result, tool_call.id, conversation_id, cfg
            )

            tool_responses.append({
                "tool_call_id": tool_call.id,
                "role": "tool",
                "content": processed_result,
                # 创建时间戳供 _micro_compact 按 CACHE_TTL_SECONDS
                # 判断结果是否过期（不发 Provider，见 _strip_internal_fields）
                "_created_at": time.time(),
            })
            total_result_chars += len(raw_result)

        # 批次预算控制（贪心卸载）
        tool_responses = await self._enforce_batch_budget(
            tool_responses, conversation_id, cfg
        )

        messages.extend(tool_responses)

        # 工具返回图片（仅视觉识别开启时工具才会 emit）：注入多模态 user 消息
        if collected_images:
            messages.append(_build_tool_image_message(collected_images))

        # 工具结果注入量大时异步预热缓存
        if total_result_chars > warm_chars_threshold:
            model = cfg.agent_tool_model or cfg.llm_model
            _bg_task = asyncio.create_task(self.warm_cache(llm_service, _strip_internal_fields(messages), model))
            bg_tasks.track(_bg_task)


def _ensure_dict(msg) -> dict:
    """将 pydantic ChatCompletionMessage 转为 dict。

    项目仅依赖 Pydantic V2（参见 docs/architecture.md），
    openai SDK 返回的 ChatCompletionMessage 始终支持 model_dump()。
    """
    if isinstance(msg, dict):
        return msg
    if hasattr(msg, "model_dump"):
        try:
            dumped = msg.model_dump()
            if isinstance(dumped, dict):
                return dumped
        except Exception:
            pass
    # 兜底：手动构造（model_dump 返回非 dict 时也走这里，
    # 避免 MagicMock 等对象的 model_dump() 返回 mock 实例污染结果）
    role = getattr(msg, "role", None)
    return {"role": role if isinstance(role, str) else "assistant", "content": getattr(msg, "content", None)}


# 仅本地使用、不得发往 Provider 的消息字段
_INTERNAL_MESSAGE_FIELDS = frozenset({"_created_at", "_plugin_meta"})


def _strip_internal_fields(messages: list[dict]) -> list[dict]:
    """剥离发往 Provider 的内部字段，逐消息浅拷贝。

    这些字段只服务于本地逻辑，**不得**进入请求体：
      - `_created_at`：工具结果消息携带，供 _micro_compact 按 TTL 判断过期；
      - `_plugin_meta`：插件注入的消息用它声明"受保护、不被压缩回收"
        （契约见 core/plugins/base.py），是本地标记而非 LLM 可理解的字段。
    发送给 LLM / warm_cache 时若保留，会污染请求序列化与 Provider 前缀缓存键，
    部分严格 Provider 还会直接报错。
    """
    return [
        {k: v for k, v in m.items() if k not in _INTERNAL_MESSAGE_FIELDS}
        for m in messages
    ]


# 全局单例服务实例
agent_service = AgentService()
