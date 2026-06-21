# core/services/llm.py
import re
import asyncio
import httpx
from typing import List, Dict, Any, Optional

from openai import AsyncOpenAI

from core.config_view import LLMServiceConfig
from base.configurable import Configurable
from base.interfaces import LLMService
from utils.infra.logger import logger
from utils.throttle import check_global_rate_limit, common_retry_with_5xx
from utils.infra.errors import RateLimitExceeded
from utils.state.cache_usage import tracker as _cache_tracker


class OpenAIService(Configurable, LLMService):
    _config_cls = LLMServiceConfig

    def __init__(self, cfg: Optional[LLMServiceConfig] = None):
        super().__init__(cfg)
        _cfg = cfg or LLMServiceConfig.from_global()
        self.client = AsyncOpenAI(
            api_key=_cfg.llm_api_key,
            base_url=_cfg.llm_api_base,
            timeout=_cfg.llm_timeout,
            http_client=httpx.AsyncClient(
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
        else:
            # 连续命中恢复正常时重置告警计数
            if tracker.low_hit_streak > 0:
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

    @common_retry_with_5xx
    async def call(self, messages: list, model: str, **kwargs) -> str:
        """
        调用 LLM 并返回回复内容，支持重试。
        """
        if not await check_global_rate_limit():
            raise RateLimitExceeded("全局 API 限流已达上限，请稍后再试")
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
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
        model: Optional[str] = None,
        **kwargs
    ) -> Any:
        """
        带工具调用的 LLM 调用，支持重试。
        """
        if not await check_global_rate_limit():
            raise RateLimitExceeded("全局 API 限流已达上限，请稍后再试")
        model = model or self._get_cfg().agent_tool_model
        response = await self.client.chat.completions.create(
            model=model,  # type: ignore[arg-type]
            messages=messages,  # type: ignore[arg-type]
            tools=tools,  # type: ignore[arg-type]
            tool_choice="auto",
            **kwargs
        )
        self._record_usage(response)
        return response.choices[0].message
        
    @common_retry_with_5xx
    async def adaptive_router(self, query: str, send_func=None) -> tuple[int, bool]:
        """
        路由判断：返回 (复杂度等级, 是否注入)
        """
        cfg = self._get_cfg()
        if not cfg.enable_adaptive_routing:
            return 0, False

        if not await check_global_rate_limit():
            logger.warning("路由判断时全局限流已触发，使用默认简单策略")
            return 0, False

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
) -> Optional[str]:
    """
    调用路由模型，带回退重试。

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


def _parse_routing_number(answer: str) -> Optional[int]:
    """
    从模型输出中解析路由数字（0-3）。

    先精确匹配，再宽松提取，最后走降级。
    """
    match = re.search(r'(?<!\d)([0-3])(?!\d)', answer)
    if match:
        return int(match.group(1))
    digits = re.findall(r'[0-3]', answer)
    if digits:
        logger.info(f"从路由输出中宽松提取到数字: {digits[0]}")
        return int(digits[0])
    logger.warning(f"路由输出无法解析: '{answer}'")
    return None


def _router_handle_empty(cfg: LLMServiceConfig) -> tuple[int, bool]:
    """路由返回空或解析失败时的降级处理。"""
    logger.warning("触发路由降级策略")
    if cfg.routing_fallback_action in ("block", "inject"):
        logger.warning("降级策略为 block/inject，视为注入拦截")
        return 0, True
    return 0, False


async def _router_map_result(
    result: int, query: str, cfg: LLMServiceConfig, send_func,
) -> tuple[int, bool]:
    """
    将路由数字映射为 (复杂度等级, 是否注入)。

    result 含义：
      0 — 简单问题
      1 — 中等复杂问题
      2 — 复杂问题
      3 — 检测到注入
    """
    if result == 3:
        logger.warning(f"路由检测到注入: {query[:50]}...")
        return 0, True
    if result >= 1:
        level = "复杂" if result == 2 else "中等"
        logger.info(f"路由判断为{level}问题")
        if cfg.enable_deepseek_message and cfg.deepseek_message and send_func:
            await send_func(cfg.deepseek_message)
        return result, False
    return 0, False