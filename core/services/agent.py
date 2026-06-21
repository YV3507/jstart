# core/services/agent.py
"""Agent 服务，负责处理工具调用循环"""
import json
import asyncio
from pathlib import Path  # noqa: F401 — 保留引自用测试 patch('core.services.agent.Path.cwd', ...)
from typing import List, Dict, Any, Optional, Callable, Awaitable, Tuple

from openai._exceptions import OpenAIError

from core.config_view import AgentServiceConfig, ToolConfig
from base.configurable import Configurable
from base.service_registry import Services
from core.tools import ToolRegistry, BaseTool, SearchMemoryTool, WebSearchTool, OniWikiTool, OniRagSearchTool, FetchUrlTool, SystemTimeTool
from utils.infra.logger import logger
from utils.text.text_utils import mask_qq
from utils.infra.errors import RateLimitExceeded
from utils.infra.token_counter import estimate_messages_tokens
from utils.state.cache_usage import tracker as _cache_tracker
from utils.state import compaction as _compaction
from .agent_compaction import AgentCompactionMixin

_tool_registry = ToolRegistry()
_tool_registry.register(SearchMemoryTool())
_tool_registry.register(WebSearchTool())
_tool_registry.register(OniWikiTool())
_tool_registry.register(OniRagSearchTool())
_tool_registry.register(FetchUrlTool())
_tool_registry.register(SystemTimeTool())


class AgentService(Configurable, AgentCompactionMixin):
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
        timeout: Optional[int] = None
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
            self._run_loop(llm_service, messages, tools, conversation_id, max_iterations)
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

    async def _run_loop(self, llm_service, messages, tools, conversation_id, max_iterations):
        """实际的 Agent 循环，集成了水位检测与自动压缩"""
        iteration = 0
        final_answer = None
        cfg = self._get_cfg()
        warm_chars_threshold = cfg.warm_cache_chars_threshold

        while iteration < max_iterations:
            iteration += 1

            # P0: 水位检测 + 自动压缩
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

            # P0: 本地 token 估算 — 在调用 LLM 之前估算当前消息序列的 token 数，
            # 用于水位检测的精确计算。避免依赖 API 返回的延迟数据（含缓存命中部分，
            # 且不同模型分词器不同）。
            local_estimation = estimate_messages_tokens(messages, cfg.llm_model)
            if local_estimation > 0:
                self.last_prompt_tokens = local_estimation

            try:
                # 调用 LLM 并允许工具调用
                message = await llm_service.call_with_tools(
                    messages=messages,
                    tools=tools,
                    temperature=0.7
                )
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
                # 统一转为 dict（LLM 返回的 ChatCompletionMessage pydantic 对象没有 .get() 方法）
                messages.append(_ensure_dict(message))

                # 执行所有工具调用并收集结果
                tool_responses = []
                total_result_chars = 0
                for tool_call in message.tool_calls:
                    tool_name = tool_call.function.name
                    arguments = json.loads(tool_call.function.arguments)
                    logger.debug(f"Agent 调用工具: {tool_name}, 参数: {arguments}")
                    raw_result = await self.execute_tool(tool_name, arguments, conversation_id)

                    # P1: 工具结果卸载
                    processed_result = await self._tool_result_for_llm(
                        raw_result, tool_call.id, conversation_id, cfg
                    )

                    tool_responses.append({
                        "tool_call_id": tool_call.id,
                        "role": "tool",
                        "content": processed_result
                    })
                    total_result_chars += len(raw_result)

                # P1: 累积卸载阈值检测
                tool_responses = self._check_cumulative_offload(
                    tool_responses, total_result_chars, cfg
                )

                messages.extend(tool_responses)

                # P0: 工具结果注入量大时异步预热缓存
                if total_result_chars > warm_chars_threshold:
                    model = cfg.agent_tool_model or cfg.llm_model
                    asyncio.create_task(self.warm_cache(llm_service, messages.copy(), model))

            else:
                final_answer = message.content
                break

        if final_answer is None:
            final_answer = "Agent 达到最大迭代次数，未能生成回答。"
        return final_answer


def _ensure_dict(msg) -> dict:
    """将 pydantic ChatCompletionMessage 统一转换为 dict，兼容两种类型"""
    if isinstance(msg, dict):
        return msg
    # Pydantic v2 BaseModel → dict
    if hasattr(msg, "model_dump"):
        d = msg.model_dump()
        return d
    # Pydantic v1 fallback
    if hasattr(msg, "dict"):
        return msg.dict()
    # 兜底：手动构造
    return {"role": getattr(msg, "role", "assistant"), "content": getattr(msg, "content", None)}


# 全局单例服务实例
agent_service = AgentService()
