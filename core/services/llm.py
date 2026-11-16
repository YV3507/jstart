# core/services/llm.py
"""
LLM 服务实现 — OpenAIService。

职责：
  封装 OpenAI 兼容的 LLM API 通信，提供对话调用、工具调用、自适应路由三类核心能力。

核心能力：
  1. call()             — 标准对话调用，支持任意兼容 OpenAI 接口的模型（DeepSeek / OpenAI / Azure）
  2. call_with_tools()  — 带工具调用的对话，Agent 服务通过此方法与 LLM 交互
  3. adaptive_router()  — 自适应路由评估，用低延迟模型快速分类消息复杂度和安全性

设计原则：
  - 配置驱动：所有参数（API Key / 模型名 / 超时）来自 LLMServiceConfig，启动时动态读取
  - 限流保护：每次 API 调用前检查全局速率限制（check_global_rate_limit）
  - 自动重试：通过 common_retry_with_5xx 装饰器对 5xx 错误自动重试
  - 用量追踪：记录每轮调用的 token 消耗和缓存命中率（滑动窗口），用于告警和 Agent 水位检测

关联文档：
  - LLM 服务接口：base/interfaces.py
  - 配置注入：base/configurable.py
  - 缓存监控：utils/state/cache_usage.py
  - Adaptive Router：config/fields/llm.py（ROUTING_* 系列配置）
"""

import asyncio
import re
from typing import Any

import httpx
from openai import AsyncOpenAI

from base.configurable import Configurable
from base.interfaces import LLMService
from core.config_view import LLMServiceConfig
from utils.infra.errors import RateLimitExceeded
from utils.infra.logger import logger
from utils.infra.token_counter import estimate_messages_tokens
from utils.network.http_client import build_async_client
from utils.state.cache_usage import tracker as _cache_tracker
from utils.throttle import check_global_rate_limit, common_retry_with_5xx


class OpenAIService(Configurable, LLMService):
    """OpenAI 兼容 LLM 服务实现。

    封装对话调用（call）、工具调用（call_with_tools）与自适应路由（adaptive_router），
    内置全局限流检查、5xx 重试、缓存用量追踪与 Budget Guard 预算裁剪。
    """
    _config_cls = LLMServiceConfig

    def __init__(self, cfg: LLMServiceConfig | None = None):
        super().__init__(cfg)
        _cfg = cfg or LLMServiceConfig.from_global()
        self.client = AsyncOpenAI(
            api_key=_cfg.llm_api_key,
            base_url=_cfg.llm_api_base,
            timeout=_cfg.llm_timeout,
            http_client=build_async_client(
                limits=httpx.Limits(
                    max_connections=_cfg.llm_http_max_connections,
                    max_keepalive_connections=_cfg.llm_http_max_keepalive_connections,
                    keepalive_expiry=float(_cfg.llm_http_keepalive_expiry),
                ),
            ),
        )

    async def close(self):
        """关闭 AsyncOpenAI 客户端的连接池"""
        if self.client:
            await self.client.close()
            logger.info("OpenAIService 客户端已关闭")

    def _record_usage(self, response: Any) -> None:
        """
        从 API 响应中提取用量信息并记录到全局缓存用量追踪。

        兼容 OpenAI / DeepSeek 等不同 Provider 的 usage 字段命名差异。

        增强监控：
        - 滑动窗口追踪最近 N 次请求的缓存命中率
        - 低命中率时输出可操作建议
        - 单次请求缓存比日志
        """
        usage = getattr(response, "usage", None)
        if usage is None:
            return

        tracker = _cache_tracker
        tracker.total_requests += 1

        prompt_tokens = getattr(usage, "prompt_tokens", 0) or 0
        completion_tokens = getattr(usage, "completion_tokens", 0) or 0
        tracker.total_prompt_tokens += prompt_tokens
        tracker.total_completion_tokens += completion_tokens
        # P2 成本预算：把用量记入当前 agent 会话的每日计数器（无绑定则忽略）
        try:
            from core.agent_budget import record_token_usage

            record_token_usage(prompt_tokens, completion_tokens)
        except Exception:
            pass

        cfg = self._get_cfg()

        # 禁用缓存监控时跳过追踪和告警（保留基础 token 计数供 Agent 水位检测使用）
        if not cfg.enable_cache_monitor:
            return

        cache_read = 0
        cache_miss = prompt_tokens

        prompt_details = getattr(usage, "prompt_tokens_details", None)
        if prompt_details is not None:
            cached_tokens = getattr(prompt_details, "cached_tokens", None)
            if cached_tokens is not None:
                cache_read = cached_tokens
                cache_miss = max(0, prompt_tokens - cached_tokens)

        deepseek_hit = getattr(usage, "prompt_cache_hit_tokens", None)
        if deepseek_hit is not None:
            cache_read = deepseek_hit
            cache_miss = getattr(usage, "prompt_cache_miss_tokens", prompt_tokens - deepseek_hit) or 0

        tracker.cache_read_tokens += cache_read
        tracker.cache_miss_tokens += cache_miss

        # 记录单次缓存比到滑动窗口
        request_cache_ratio = cache_read / max(1, cache_read + cache_miss)
        tracker._recent_ratios.append(request_cache_ratio)
        if len(tracker._recent_ratios) > 20:
            tracker._recent_ratios.popleft()

        total_current = cache_read + cache_miss or 1
        hit_rate = tracker.hit_rate

        # 使用滑动窗口平均命中率进行告警判断，避免单次波动
        recent_avg = sum(tracker._recent_ratios) / max(1, len(tracker._recent_ratios))
        recent_hit_rate = recent_avg * 100

        if recent_hit_rate < cfg.cache_hit_rate_threshold:
            tracker.low_hit_streak += 1
            if tracker.low_hit_streak >= cfg.cache_hit_streak_limit and cfg.enable_cache_hit_warning:
                # 判断可能的缓存破坏原因
                if cache_read == 0 and cache_miss > 0:
                    suggestion = "消息序列与上一轮不匹配或系统提示词已变更" if cfg.enable_cache_system_prompt_warning else "缓存未命中"
                elif cache_read > 0 and cache_miss > cache_read * 10:
                    suggestion = "工具结果注入量较大，建议启用 warm_cache 或增大上下文窗口"
                else:
                    suggestion = "检查是否有新会话加载或会话切换操作"

                logger.warning(
                    f"缓存命中率持续偏低: {hit_rate:.0f}% "
                    f"(最近{len(tracker._recent_ratios)}次请求均值={recent_hit_rate:.0f}%) "
                    f"本次: read={cache_read}, miss={cache_miss} — {suggestion}"
                )
        # 连续命中恢复正常时重置告警计数
        elif tracker.low_hit_streak > 0:
            tracker.low_hit_streak = max(0, tracker.low_hit_streak - 1)

        if cache_read > 0 or cache_miss > 0:
            cache_ratio_pct = cache_read / total_current * 100
            logger.debug(
                f"Usage: prompt={prompt_tokens} completion={completion_tokens} "
                f"cache_read={cache_read} cache_miss={cache_miss} "
                f"cache_ratio={cache_ratio_pct:.0f}% "
                f"overall_hit_rate={hit_rate:.1f}% "
                f"(streak={tracker.low_hit_streak}/{cfg.cache_hit_streak_limit})"
            )

    def _apply_budget_guard(
        self, messages: list, kwargs: dict, model: str | None = None
    ) -> dict:
        """Budget Guard: 在调用 LLM 前裁剪 max_tokens，避免超出上下文窗口预算。

        当配置中存在 context_window_size 且 > 0 时：
        1. 估算当前消息的 token 数
        2. 计算剩余预算
        3. 如果剩余预算 < 上下文窗口的 10%，记录日志警告
        4. 如果 max_tokens 超过剩余预算的 30%，裁剪为 max(remaining * 0.3, 256)

        Args:
            messages: 消息列表
            kwargs: 调用参数（会就地修改 max_tokens）
            model: 模型名称，用于 token 估算

        Returns:
            修改后的 kwargs 字典
        """
        cfg = self._get_cfg()
        if not hasattr(cfg, "context_window_size") or cfg.context_window_size <= 0:
            return kwargs

        current_usage = estimate_messages_tokens(
            messages, model or getattr(cfg, "agent_tool_model", None)
        )
        remaining = cfg.context_window_size - current_usage

        if remaining < cfg.context_window_size * 0.1:
            logger.warning(
                f"Budget Guard: 上下文预算紧张 "
                f"({current_usage}/{cfg.context_window_size}, "
                f"remaining={remaining})"
            )

        if "max_tokens" in kwargs and kwargs["max_tokens"] > 0:
            max_allowed = max(int(remaining * 0.3), 256)
            if kwargs["max_tokens"] > max_allowed:
                logger.debug(
                    f"Budget Guard: max_tokens {kwargs['max_tokens']} → {max_allowed}"
                )
                kwargs["max_tokens"] = max_allowed

        return kwargs

    @common_retry_with_5xx
    async def call(self, messages: list, model: str, **kwargs) -> str:
        """调用 LLM 并返回回复内容，支持 5xx 自动重试。

        在发送请求前检查全局速率限制，超限时直接抛 RateLimitExceeded 异常。

        Args:
            messages: OpenAI 格式的消息列表 [{"role": "user", "content": "..."}, ...]
            model: 模型名称（如 "deepseek-v4-flash"）
            **kwargs: 额外参数（temperature, max_tokens, response_format 等）

        Returns:
            模型生成的文本回复（去除首尾空白）

        Raises:
            RateLimitExceeded: 全局限流触发时
            OpenAIError: API 调用失败或超时（由 common_retry_with_5xx 处理）
        """
        if not await check_global_rate_limit():
            raise RateLimitExceeded("全局 API 限流已达上限，请稍后再试")
        self._apply_budget_guard(messages, kwargs, model)
        response = await self.client.chat.completions.create(
            model=model,
            messages=messages,
            **kwargs
        )
        self._record_usage(response)
        content = response.choices[0].message.content
        return (content or "").strip()

    @common_retry_with_5xx
    async def call_with_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        model: str | None = None,
        **kwargs
    ) -> Any:
        """带工具调用的 LLM 调用，支持 5xx 自动重试。

        Agent 服务通过此方法让 LLM 在对话中自主决定调用哪些工具。
        模型返回的 ChatCompletionMessage 包含 tool_calls 属性，
        调用方据此执行工具并将结果回传给 LLM。

        Args:
            messages: OpenAI 格式的消息列表（含系统提示和对话历史）
            tools: OpenAI 格式的工具定义列表（由 ToolRegistry.to_openai_functions 生成）
            model: 模型名称，默认使用 LLMServiceConfig.agent_tool_model
            **kwargs: 额外参数

        Returns:
            ChatCompletionMessage 对象（含 tool_calls 或 content 属性）

        Raises:
            RateLimitExceeded: 全局限流触发时
            OpenAIError: API 调用失败或超时
        """
        if not await check_global_rate_limit():
            raise RateLimitExceeded("全局 API 限流已达上限，请稍后再试")
        model = model or self._get_cfg().agent_tool_model
        self._apply_budget_guard(messages, kwargs, model)
        response = await self.client.chat.completions.create(
            model=model,  # type: ignore[arg-type]
            messages=messages,  # type: ignore[arg-type]
            tools=tools,  # type: ignore[arg-type]
            tool_choice="auto",
            **kwargs
        )
        self._record_usage(response)
        message = response.choices[0].message
        # 记录结束原因（stop / tool_calls / length …），供 Agent 追踪判断
        # 模型是「没看到 tools」还是「看到了但选择用文本回答」。
        try:
            self._last_finish_reason = response.choices[0].finish_reason
        except Exception:  # 追踪字段失败不影响主流程
            self._last_finish_reason = None
        # 记录本次 token 用量，供 agent trace 记录成本（观测面板聚合）
        usage = getattr(response, "usage", None)
        if usage is not None:
            self._last_usage = {
                "prompt_tokens": getattr(usage, "prompt_tokens", 0) or 0,
                "completion_tokens": getattr(usage, "completion_tokens", 0) or 0,
            }
        else:
            self._last_usage = None
        return message

    @common_retry_with_5xx
    async def adaptive_router(self, query: str, send_func=None) -> tuple[int, str, bool]:
        """路由判断：评估用户消息的复杂度、effort 级别和安全性。

        使用低延迟路由模型快速分类消息，决定后续处理路径：
        - 复杂度 0-2：分别对应简单/中等/复杂对话
        - 复杂度 3：检测到注入攻击
        - effort 由 complexity 初始映射：{0: "low", 1: "medium", 2: "high"}

        Args:
            query: 用户消息文本
            send_func: 可选，用于在路由过程中发送中间提示

        Returns:
            (复杂度等级, effort级别, 是否为注入攻击)
            复杂度：0=简单, 1=中等, 2=复杂
            effort："low" | "medium" | "high"
            注入：True=检测到提示注入
        """
        cfg = self._get_cfg()
        if not cfg.enable_adaptive_routing:
            return 0, "low", False

        if not await check_global_rate_limit():
            logger.warning("路由判断时全局限流已触发，使用默认简单策略")
            return 0, "low", False

        prompt = cfg.unified_routing_prompt_template.format(query=query)
        answer = await _router_call_with_retry(self.client, cfg, prompt)

        if answer is None:
            return _router_handle_empty(cfg)

        result = _parse_routing_number(answer)
        if result is None:
            return _router_handle_empty(cfg)

        return await _router_map_result(result, query, cfg, send_func)


# ════════════════════════════════════════════════════════════
# 路由辅助函数（模块级，可独立测试）
# ════════════════════════════════════════════════════════════

_ROUTER_SYSTEM_PROMPT = (
    "你是一个简洁的分类器。你的任务是根据用户输入立即输出一个数字（0/1/2/3），"
    "不输出任何其他文字、标点或换行。"
)


async def _router_call_with_retry(
    client: AsyncOpenAI, cfg: LLMServiceConfig, prompt: str,
) -> str | None:
    """
    调用路由模型，带回退重试。

    重试策略：
      - 最大重试次数由 cfg.routing_retries 控制（默认 3 次）
      - 固定间隔 1s（比指数退避更适合低延迟路由判断场景）
      - 仅对以下情况重试：超时(TimeoutError)、API 异常(Exception)、空内容
      - 最终全部失败时返回 None，由调用方走降级策略（_router_handle_empty）

    路由模型选取原则：
      - 使用 cfg.routing_model（低延迟模型，如 deepseek-chat 的轻量版本）
      - 区别于主对话模型（cfg.llm_model），确保路由判断不被主模型负载拖慢
      - 极简 system prompt（_ROUTER_SYSTEM_PROMPT），只输出一个数字

    Returns:
        模型输出的文本内容，多次失败返回 None。
    """
    for attempt in range(1, cfg.routing_retries + 1):
        try:
            completion = await asyncio.wait_for(
                client.chat.completions.create(
                    model=cfg.routing_model,
                    messages=[
                        {"role": "system", "content": _ROUTER_SYSTEM_PROMPT},
                        {"role": "user", "content": prompt},
                    ],
                    temperature=cfg.routing_temperature,
                    max_tokens=cfg.routing_max_tokens,
                    top_p=0.9,
                    presence_penalty=0,
                    frequency_penalty=0,
                ),
                timeout=cfg.routing_timeout,
            )
            answer = (completion.choices[0].message.content or "").strip()
            logger.debug(f"路由模型原始输出 (尝试{attempt}): '{answer}'")
            if answer:
                return answer
            logger.warning(f"路由模型返回空内容，尝试 {attempt}/{cfg.routing_retries}")
        except asyncio.TimeoutError:
            logger.warning(f"路由请求超时，尝试 {attempt}/{cfg.routing_retries}")
        except Exception as e:
            logger.warning(f"路由请求异常（尝试 {attempt}/{cfg.routing_retries}）: {e}")
        if attempt < cfg.routing_retries:
            await asyncio.sleep(1.0)
    return None


def _parse_routing_number(answer: str) -> int | None:
    """
    从模型输出中解析路由数字（0-3）。

    先精确匹配，再宽松提取，最后走降级。
    """
    match = re.search(r"(?<!\d)([0-3])(?!\d)", answer)
    if match:
        return int(match.group(1))
    digits = re.findall(r"[0-3]", answer)
    if digits:
        logger.info(f"从路由输出中宽松提取到数字: {digits[0]}")
        return int(digits[0])
    logger.warning(f"路由输出无法解析: '{answer}'")
    return None


def _complexity_to_effort(complexity: int) -> str:
    """将 complexity 映射为初始 effort 级别。"""
    return {0: "low", 1: "medium", 2: "high"}.get(complexity, "low")


def _router_handle_empty(cfg: LLMServiceConfig) -> tuple[int, str, bool]:
    """路由返回空或解析失败时的降级处理。"""
    logger.warning("触发路由降级策略")
    if cfg.routing_fallback_action in ("block", "inject"):
        logger.warning("降级策略为 block/inject，视为注入拦截")
        return 0, "low", True
    return 0, "low", False


async def _router_map_result(
    result: int, query: str, cfg: LLMServiceConfig, send_func,
) -> tuple[int, str, bool]:
    """
    将路由数字映射为 (复杂度, effort, 是否注入)。

    result 含义：
      0 — 简单问题
      1 — 中等复杂问题
      2 — 复杂问题
      3 — 检测到注入
    """
    if result == 3:
        logger.warning(f"路由检测到注入: {query[:50]}...")
        return 0, "low", True
    if result >= 1:
        level = "复杂" if result == 2 else "中等"
        logger.info(f"路由判断为{level}问题")
        if cfg.enable_deepseek_message and cfg.deepseek_message and send_func:
            await send_func(cfg.deepseek_message)
        return result, _complexity_to_effort(result), False
    return 0, "low", False
