"""
滑动窗口限流器 — 独立于具体适配器的频率限制。

职责：
  为 WeChatBotAdapter 提供独立的消息频率限制能力。
  使用滑动窗口算法，在 60 秒窗口内限制最大请求数。

设计：
  - 纯数据结构，不依赖外部配置或全局状态
  - 每个实例维护自己的窗口，适合 per-adapter 限流
  - 限流上限为 0 或负数时表示不限制

使用方式：
    limiter = SlidingWindowRateLimiter(max_per_minute=10)
    if await limiter.acquire():
        # 处理消息
    else:
        # 限流触发
"""

import asyncio


class SlidingWindowRateLimiter:
    """
    滑动窗口限流器。

    在固定 60 秒时间窗口内，限制调用 acquire() 的成功次数不超过上限。
    线程/协程安全（使用 asyncio.Lock）。
    """

    def __init__(self, max_per_minute: int = 0):
        """
        Args:
            max_per_minute: 每分钟最大请求数。<=0 表示不限制。
        """
        self._max_per_minute = max_per_minute
        self._window: list[float] = []
        self._lock = asyncio.Lock()

    @property
    def max_per_minute(self) -> int:
        """获取当前限流上限。"""
        return self._max_per_minute

    @max_per_minute.setter
    def max_per_minute(self, value: int) -> None:
        """动态调整限流上限。"""
        self._max_per_minute = value

    async def acquire(self) -> bool:
        """
        尝试获取一个请求配额。

        在窗口内未超限时返回 True 并记录时间戳；
        超限时返回 False，不记录。

        Returns:
            True=允许通过，False=触发限流
        """
        if self._max_per_minute <= 0:
            return True
        async with self._lock:
            now = asyncio.get_event_loop().time()
            # 清理窗口外过期的记录
            while self._window and self._window[0] < now - 60:
                self._window.pop(0)
            if len(self._window) >= self._max_per_minute:
                return False
            self._window.append(now)
            return True

    async def wait_acquire(self) -> bool:
        """
        阻塞等待直到获取到配额（不拒绝）。

        与 acquire() 不同，此方法在配额不足时会 async sleep 等待，
        直到窗口内释放出配额，然后记录并返回。
        用于替代"超出限额直接丢弃"的硬拒绝行为。

        Returns:
            True=曾因配额不足阻塞等待后才获得配额（发生过限流），
            False=未阻塞直接通过
        """
        if self._max_per_minute <= 0:
            return False
        blocked = False
        while True:
            async with self._lock:
                now = asyncio.get_event_loop().time()
                while self._window and self._window[0] < now - 60:
                    self._window.pop(0)
                if len(self._window) < self._max_per_minute:
                    self._window.append(now)
                    return blocked
                # 计算最旧的记录还需多久过期
                blocked = True
                wait = self._window[0] + 60 - now
            # 在锁外 sleep，不阻塞其他协程
            await asyncio.sleep(max(wait, 0.1))

    async def reset(self) -> None:
        """清空窗口（重置限流状态）。"""
        async with self._lock:
            self._window.clear()
