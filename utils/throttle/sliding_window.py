# utils/throttle/sliding_window.py
"""
通用滑动窗口限流器。

在固定时间窗口内限制成功请求数不超过上限，协程安全（asyncio.Lock）。

收敛自历史上的 4 份重复实现：
  - utils/throttle/throttle.py 的全局 / 用户 / 发送三份 deque+Lock 副本
  - adapters/wechat/rate_limiter.py 的独立副本

统一为本类的不同实例：通过构造参数（max_requests / window_seconds）表达
默认差异，并通过 acquire() / wait_acquire() 的可选参数支持运行时动态覆盖
（配置热更新场景，如全局/用户限流的窗口与配额来自运行时配置）。
"""

import asyncio
import time
from collections import deque
from collections.abc import Callable


def _clamp_window(window_seconds: float) -> float:
    """钳制窗口长度：非正数（含 0/负数）回退到默认 60 秒。

    窗口 ≤ 0 会导致 _evict_expired 中 `now - window > now`，
    所有记录立即过期，限流静默失效。
    """
    return window_seconds if window_seconds > 0 else 60.0


class SlidingWindowRateLimiter:
    """滑动窗口限流器。

    用法:
        limiter = SlidingWindowRateLimiter(max_per_minute=10)
        if await limiter.acquire():
            # 处理请求
        # 或阻塞等待配额（不拒绝请求）
        await limiter.wait_acquire()

    语义:
      - max_requests <= 0 表示不限制
      - 窗口默认 60 秒；acquire/wait_acquire 可传 window_seconds 动态覆盖
      - records 暴露内部时间戳队列，replace_records 支持热重载替换
      - clear() 同步清空（cache cleaner 场景），reset() 为兼容旧名的 async 别名
    """

    def __init__(
        self,
        max_per_minute: int = 0,
        window_seconds: float = 60.0,
        now_fn: Callable[[], float] | None = None,
    ):
        self._max_requests = max_per_minute
        self._window_seconds = _clamp_window(window_seconds)
        self._records: deque[float] = deque()
        self._lock = asyncio.Lock()
        self._now = now_fn or time.time

    # ── 配置 ──────────────────────────────────────────────

    @property
    def max_per_minute(self) -> int:
        """获取当前配额上限。"""
        return self._max_requests

    @max_per_minute.setter
    def max_per_minute(self, value: int) -> None:
        """动态调整配额上限。"""
        self._max_requests = value

    @property
    def window_seconds(self) -> float:
        """获取窗口长度（秒）。"""
        return self._window_seconds

    @window_seconds.setter
    def window_seconds(self, value: float) -> None:
        """动态调整窗口长度（秒）。"""
        self._window_seconds = _clamp_window(value)

    # ── 状态访问（供状态域委托 / 热重载替换）────────────────

    @property
    def records(self) -> deque:
        """内部窗口时间戳队列（按请求时间升序）。"""
        return self._records

    @property
    def lock(self) -> asyncio.Lock:
        """保护窗口记录的锁。"""
        return self._lock

    def replace_records(self, value: deque) -> None:
        """替换内部窗口记录（状态域 setter 委托，保持模块级状态一致）。"""
        self._records = value

    def clear(self) -> None:
        """清空窗口（同步，供 cache cleaner 等同步上下文）。"""
        self._records.clear()

    async def reset(self) -> None:
        """清空窗口（兼容旧命名，等价 clear）。"""
        self._records.clear()

    def size(self) -> int:
        """当前窗口内记录数。"""
        return len(self._records)

    # ── 核心操作 ──────────────────────────────────────────

    async def acquire(
        self,
        *,
        window_seconds: float | None = None,
        max_requests: int | None = None,
    ) -> bool:
        """尝试获取一个请求配额。

        窗口内未超限时记录时间戳并返回 True；超限时返回 False 且不记录。

        Args:
            window_seconds: 覆盖构造时的窗口长度；None 使用构造值
            max_requests: 覆盖构造时的配额上限；None 使用构造值

        Returns:
            True=允许通过，False=触发限流
        """
        window = (
            self._window_seconds
            if window_seconds is None
            else _clamp_window(window_seconds)
        )
        max_req = self._max_requests if max_requests is None else max_requests
        if max_req <= 0:
            return True
        async with self._lock:
            now = self._now()
            self._evict_expired(now, window)
            if len(self._records) >= max_req:
                return False
            self._records.append(now)
            return True

    async def wait_acquire(
        self,
        *,
        window_seconds: float | None = None,
        max_requests: int | None = None,
    ) -> bool:
        """阻塞等待直到获取到配额（不拒绝请求）。

        与 acquire() 不同，配额不足时 async sleep 等待窗口释放出配额，
        替代"超出限额直接丢弃"的硬拒绝行为。

        Returns:
            True=曾因配额不足阻塞等待后才获得配额（发生过限流）
            False=未阻塞直接通过
        """
        window = (
            self._window_seconds
            if window_seconds is None
            else _clamp_window(window_seconds)
        )
        max_req = self._max_requests if max_requests is None else max_requests
        if max_req <= 0:
            return False
        blocked = False
        while True:
            async with self._lock:
                now = self._now()
                self._evict_expired(now, window)
                if len(self._records) < max_req:
                    self._records.append(now)
                    return blocked
                blocked = True
                # 最旧记录还需多久过期
                wait = self._records[0] + window - now
            # 锁外 sleep，不阻塞其他协程的配额检查
            await asyncio.sleep(max(wait, 0.1))

    def _evict_expired(self, now: float, window: float) -> None:
        """清理窗口外过期的记录（调用方须持有锁）。"""
        while self._records and self._records[0] < now - window:
            self._records.popleft()
