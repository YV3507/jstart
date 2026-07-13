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
  - 工具系统基类：core/tools/base.py
  - Agent 压缩逻辑：core/services/agent_compaction.py
  - Agent 配置：config/fields/llm.py（AGENT_* 系列）
  - RTK 裁剪：core/tools/rtk_filter.py
"""

from __future__ import annotations
import json
import asyncio
from pathlib import Path  # noqa: F401 — 保留引自用测试 patch('core.services.agent.Path.cwd', ...)
from typing import List, Dict, Any, Optional, Callable, Awaitable, Tuple

from openai._exceptions import OpenAIError

from core.config_view import AgentServiceConfig, ToolConfig
from base.configurable import Configurable
from base.service_registry import Services
from core.tools import ToolRegistry, BaseTool, SearchMemoryTool, WebSearchTool, OniWikiTool, OniRagSearchTool, FetchUrlTool, SystemTimeTool, GetGroupMsgHistoryTool, GetFriendMsgHistoryTool
from core.tools.adjust_effort import AdjustEffortTool
from pipeline.steps.effort_utils import get_effort_config
from utils.infra.logger import logger
from utils.text.text_utils import mask_qq
from utils.infra.errors import RateLimitExceeded
from utils.infra.token_counter import estimate_messages_tokens
from utils.state.cache_usage import tracker as _cache_tracker
from utils.state import compaction as _compaction
from .agent_compaction import AgentCompactionMixin
from .agent_hook_mixin import AgentHookMixin

# ── 全局工具注册表 ──────────────────────────────────────────────
# 内置 8 个 Agent 工具，每个工具注册时可配置以下特性（在 tool 类属性中声明）：
#   - enable_rtk: bool          — 是否启用 RTK 实时冗余裁剪（工具输出过长时自动压缩）
#   - output_filter: callable   — RTK 裁剪函数，接受 str 返回 (str, saved_chars)
#   - requires_conversation_id  — 是否需要传入 conversation_id（如 search_memory）
#   - warm_cache: bool          — 是否支持缓存预热（Agent 在工具结果注入量大时预填充 LLM 缓存）
#
# 工具的启用/禁用由 ToolConfig 控制（config/fields/llm.py 的 TOOL_ENABLE_* 系列），
# 在 get_tools() 中根据配置过滤返回。新增工具只需在此注册 + 在 ToolConfig 加开关。
#
# 当前注册的工具列表：
#   SearchMemoryTool  — 语义检索长期记忆（需 conversation_id）
#   WebSearchTool     — 联网搜索（阿里云 IQS / Brave / Tavily 多供应商）
#   OniWikiTool       — 缺氧 Wiki 知识库查询（通过 MediaWiki API）
#   OniRagSearchTool  — 缺氧 RAG 检索增强查询（结合向量库）
#   FetchUrlTool      — 通用 URL 内容获取
#   SystemTimeTool    — 获取当前系统时间（零外部依赖）
_tool_registry = ToolRegistry()
_tool_registry.register(SearchMemoryTool())
_tool_registry.register(WebSearchTool())
_tool_registry.register(OniWikiTool())
_tool_registry.register(OniRagSearchTool())
_tool_registry.register(FetchUrlTool())
_tool_registry.register(SystemTimeTool())
_tool_registry.register(GetGroupMsgHistoryTool())
_tool_registry.register(GetFriendMsgHistoryTool())


class AgentService(Configurable, AgentCompactionMixin, AgentHookMixin):
    """Agent 服务，提供工具调用循环"""
    _config_cls = AgentServiceConfig

    def __init__(self, cfg: Optional[AgentServiceConfig] = None):
        super().__init__(cfg)
        self.tool_registry = _tool_registry
        # 上一轮的 prompt token 数（由 run 方法在每次 LLM 调用后更新）
        self.last_prompt_tokens: int = 0

    def get_tools(self) -> List[Dict[str, Any]]:
        """获取当前启用的工具列表（OpenAI 格式），已禁用的工具不返回"""
        cfg = ToolConfig.from_global()
        enable_map = {
            "search_memory":    cfg.enable_search_memory,
            "web_search":       cfg.enable_web_search,
            "query_oni_wiki":   cfg.enable_query_oni_wiki,
            "oni_rag_search":   cfg.enable_oni_rag_search,
            "fetch_url":        cfg.enable_fetch_url,
            "get_system_time":  cfg.enable_get_system_time,
        }
        return [
            func for func in self.tool_registry.to_openai_functions()
            if enable_map.get(func["function"]["name"], True)
        ]

    async def execute_tool(self, tool_name: str, arguments: dict, conversation_id: str) -> str:
        tool = self.tool_registry.get(tool_name)
        if not tool:
            return f"错误：未找到工具 {tool_name}"
        if tool.requires_conversation_id and "conversation_id" not in arguments:
            arguments["conversation_id"] = conversation_id
        try:
            result = await asyncio.wait_for(tool.execute(**arguments), timeout=self._get_cfg().agent_tool_timeout)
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
            return f"工具执行失败：{str(e)}"

    async def run(
        self,
        initial_messages: List[Dict[str, Any]],
        conversation_id: str,
        send_func: Optional[Callable[[Any], Awaitable[None]]] = None,
        max_iterations: Optional[int] = None,
        timeout: Optional[int] = None,
        initial_effort: str = "low",
    ) -> str:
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

        # 创建任务
        task = asyncio.create_task(
            self._run_loop(llm_service, messages, tools, conversation_id, max_iterations, initial_effort)
        )

        try:
            return await asyncio.wait_for(task, timeout=timeout)
        except asyncio.TimeoutError:
            if not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    safe_cid = mask_qq(conversation_id.split('_')[-1]) if '_' in conversation_id else conversation_id
                    logger.warning(f"Agent 执行超时并已取消 (conversation_id={safe_cid})")
                except Exception as e:
                    logger.error(f"Agent 取消过程中出现异常: {e}")
            return "抱歉，处理时间过长，请稍后再试。"
        except Exception as e:
            logger.error(f"Agent 执行异常: {e}", exc_info=True)
            return "Agent 处理失败，请稍后再试。"

    # ── 核心运行循环 ──────────────────────────────────────────────

    async def _run_loop(self, llm_service, messages, tools, conversation_id, max_iterations, initial_effort="low"):
        """实际的 Agent 循环，集成了水位检测、自动压缩与 effort 自调节"""
        iteration = 0
        final_answer = None
        cfg = self._get_cfg()
        warm_chars_threshold = cfg.warm_cache_chars_threshold
        plugin_data = {}  # 插件共享状态（跨迭代持久化）

        # ── Effort 自调节状态 ──
        effort = initial_effort
        effort_cooldown = getattr(cfg, 'effort_adjust_cooldown', 3)
        effort_max_level = getattr(cfg, 'effort_adjust_max_level', "high")
        last_effort_change_iteration = -effort_cooldown  # 首次调整总是允许
        effort_levels = ["low", "medium", "high"]

        # 注入 AdjustEffortTool
        adjust_effort_tool = AdjustEffortTool()
        all_tools = tools + [adjust_effort_tool.to_openai_function()]

        while iteration < max_iterations:
            iteration += 1

            # 构建插件上下文（plugin_data 跨迭代共享同一字典）
            plugin_ctx = self._build_plugin_ctx(
                conversation_id=conversation_id,
                iteration=iteration,
                plugin_data=plugin_data,
            )

            # 水位检测 + 自动压缩
            level, score = self._calc_water_level(cfg)
            logger.debug(f"Agent 水位: {level} (score={score:.2%})")

            if level == self.WATER_LEVEL_RED:
                logger.info(f"水位红色 ({score:.1%})，触发自动压缩")
                messages = await self._execute_compaction(
                    llm_service, messages, conversation_id, cfg
                )
                # 压缩后重置水位追踪
                _compaction.reset_backoff()
                self.last_prompt_tokens = 0
            elif level == self.WATER_LEVEL_YELLOW:
                excess = int((score - cfg.water_level_yellow_ratio) * cfg.context_window_size)
                logger.info(f"水位黄色 ({score:.1%})，触发工具对回收")
                messages = await self._recycle_tool_pairs_if_needed(
                    messages, conversation_id, excess
                )

            # 防御性清理：确保消息序列中没有孤立的 tool 消息
            messages = self._sanitize_messages(messages)

            # 插件钩子：压缩完成后 — 可修正消息结构或重新注入上下文
            await self._trigger_after_compaction(messages, plugin_ctx)

            # 本地 token 估算
            local_estimation = estimate_messages_tokens(messages, cfg.llm_model)
            if local_estimation > 0:
                self.last_prompt_tokens = local_estimation

            # 插件钩子：LLM 调用前
            await self._trigger_before_llm(messages, plugin_ctx)

            # 注入当前 effort 上下文到消息序列（作为系统级提示）
            # 让 AI 知道当前资源预算级别
            effort_context_msg = {
                "role": "system",
                "content": f"[当前资源预算: effort={effort}] 你可以调用 _adjust_effort 工具调整下一轮的资源预算。"
            }
            messages_with_effort = list(messages)  # 复制以防修改原始列表
            # 在第一条 system 消息之后、其他消息之前插入 effort 上下文
            insert_pos = 1 if messages_with_effort and messages_with_effort[0].get("role") == "system" else 0
            messages_with_effort.insert(insert_pos, effort_context_msg)

            try:
                # 使用 effort 对应的模型和参数调用 LLM
                effort_config = get_effort_config(cfg, effort)
                call_kwargs = dict(
                    messages=messages_with_effort,
                    tools=all_tools,
                    model=effort_config.model,
                    temperature=effort_config.temperature,
                )
                if effort_config.max_tokens > 0:
                    call_kwargs["max_tokens"] = effort_config.max_tokens
                message = await llm_service.call_with_tools(**call_kwargs)
            except RateLimitExceeded as e:
                logger.warning(f"Agent 限流: {e}")
                return "系统繁忙，请稍后再试。"
            except OpenAIError as e:
                logger.error(f"Agent LLM 调用失败: {e}")
                return "AI服务暂时不可用，请稍后再试。"

            # 备选：API 返回后也更新（本地估算不可用时兜底）
            if self.last_prompt_tokens == 0:
                self.last_prompt_tokens = _cache_tracker.total_prompt_tokens

            # 检查是否有工具调用请求
            if message.tool_calls:
                # 统一转为 dict
                messages.append(_ensure_dict(message))

                # 先分离 _adjust_effort 工具调用（不传递给实际工具执行器）
                actual_calls = []
                for tool_call in message.tool_calls:
                    if tool_call.function.name == "_adjust_effort":
                        try:
                            args = json.loads(tool_call.function.arguments)
                            new_level = args.get("level", "low")
                            reason = args.get("reason", "")

                            # 冷却期检查
                            can_adjust = (iteration - last_effort_change_iteration) >= effort_cooldown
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
                                last_effort_change_iteration = iteration
                                logger.info(
                                    f"Agent 自主调整 effort: {old_level} → {effort} "
                                    f"(迭代#{iteration}, 原因: {reason})"
                                )
                        except (json.JSONDecodeError, Exception) as e:
                            logger.warning(f"Agent 解析 _adjust_effort 参数失败: {e}，忽略本次调整")

                        # 添加 effort_adjust 工具结果到消息序列（对 AI 可见）
                        messages.append({
                            "tool_call_id": tool_call.id,
                            "role": "tool",
                            "content": f"effort 已调整为: {effort} (当前迭代: #{iteration})"
                        })
                        continue
                    actual_calls.append(tool_call)

                if actual_calls:
                    # 执行实际工具调用
                    tool_responses = []
                    total_result_chars = 0
                    for tool_call in actual_calls:
                        tool_name = tool_call.function.name
                        arguments = json.loads(tool_call.function.arguments)
                        logger.debug(f"Agent 调用工具: {tool_name}, 参数: {arguments}")

                        # 插件钩子：工具执行前
                        await self._trigger_before_tool(tool_name, arguments, plugin_ctx)

                        raw_result = await self.execute_tool(tool_name, arguments, conversation_id)

                        # 插件钩子：工具执行后
                        raw_result = await self._trigger_after_tool(tool_name, raw_result, plugin_ctx)

                        # 工具结果卸载
                        processed_result = await self._tool_result_for_llm(
                            raw_result, tool_call.id, conversation_id, cfg
                        )

                        tool_responses.append({
                            "tool_call_id": tool_call.id,
                            "role": "tool",
                            "content": processed_result
                        })
                        total_result_chars += len(raw_result)

                    # 累积卸载阈值检测
                    tool_responses = self._check_cumulative_offload(
                        tool_responses, total_result_chars, cfg
                    )

                    messages.extend(tool_responses)

                    # 工具结果注入量大时异步预热缓存
                    if total_result_chars > warm_chars_threshold:
                        model = cfg.agent_tool_model or cfg.llm_model
                        asyncio.create_task(self.warm_cache(llm_service, messages.copy(), model))
                # 如果只有 _adjust_effort 调用（actual_calls 为空），则继续循环
            else:
                final_answer = message.content

                # 插件钩子：最终输出前
                plugin_ctx["final_answer"] = final_answer
                await self._trigger_before_output(messages, plugin_ctx)

                break

        if final_answer is None:
            final_answer = "Agent 达到最大迭代次数，未能生成回答。"
        return final_answer


def _ensure_dict(msg) -> dict:
    """将 pydantic ChatCompletionMessage 转为 dict。

    项目仅依赖 Pydantic V2（参见 docs/architecture.md），
    openai SDK 返回的 ChatCompletionMessage 始终支持 model_dump()。
    """
    if isinstance(msg, dict):
        return msg
    if hasattr(msg, "model_dump"):
        return msg.model_dump()
    # 兜底：手动构造
    return {"role": getattr(msg, "role", "assistant"), "content": getattr(msg, "content", None)}


# 全局单例服务实例
agent_service = AgentService()
