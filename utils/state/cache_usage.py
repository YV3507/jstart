# utils/state/cache_usage.py
"""
LLM 缓存用量追踪 — 记录请求与缓存命中率

职责：
  追踪 LLM API 调用的 token 用量和缓存命中率，支持滑动窗口监控。

用法：
    from utils.state.cache_usage import tracker
    tracker.total_requests += 1
    tracker.cache_read_tokens += n
"""

from collections import deque


class _CacheUsageTracker:
    """LLM 缓存用量追踪器（模块级单例）。"""

    def __init__(self):
        self.total_requests: int = 0
        self.cache_read_tokens: int = 0
        self.cache_miss_tokens: int = 0
        self.total_prompt_tokens: int = 0
        self.total_completion_tokens: int = 0
        self.low_hit_streak: int = 0
        # 缓存命中率滑动窗口，最多 20 次请求
        self._recent_ratios: deque = deque(maxlen=20)

    @property
    def hit_rate(self) -> float:
        """当前缓存命中率（百分比 0~100）。"""
        total = self.cache_read_tokens + self.cache_miss_tokens
        if total == 0:
            return 0.0
        return self.cache_read_tokens / total * 100

    def reset(self) -> dict[str, int]:
        """清零全部统计（热重载时调用）。返回重置前的请求数与 token 数。"""
        sizes = {
            "total_requests": self.total_requests,
            "cache_read_tokens": self.cache_read_tokens,
            "cache_miss_tokens": self.cache_miss_tokens,
        }
        self.total_requests = 0
        self.cache_read_tokens = 0
        self.cache_miss_tokens = 0
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0
        self.low_hit_streak = 0
        self._recent_ratios.clear()
        return sizes


tracker = _CacheUsageTracker()
"""全局缓存用量追踪器单例。"""
