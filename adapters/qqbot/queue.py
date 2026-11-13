# adapters/qqbot/queue.py
"""
官方 QQ Bot 发送闸门：按会话串行 + 主动消息滑动窗口限流。

开放平台对主动消息有频控配额（默认 30 条/分钟），被动回复受 msg_id 维度的
次数限制（见 ``qqbot_passive_reply_max``）。本模块只做本进程侧的排队与限流：

  - 同一会话（单聊 openid / 群 group_openid）的发送串行执行，避免并发乱序；
  - 主动消息（无 ``msg_id``）走滑动窗口限流，超出配额时等待而非丢弃；
  - 每会话待发队列超过上限时直接拒绝，避免内存堆积。
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from utils.throttle.sliding_window import SlidingWindowRateLimiter

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable


class SendQueueError(RuntimeError):
    """发送队列已满，拒绝新的发送请求。"""


class SendQueue:
    """按会话串行 + 可选的主动消息限流。

    Args:
        max_per_minute: 主动消息每分钟配额；<=0 表示不限流。
        queue_size: 单会话待发上限；<=0 表示不限队列长度。
        now_fn: 时钟函数（测试注入）。
    """

    def __init__(
        self,
        *,
        max_per_minute: int = 0,
        queue_size: int = 100,
        now_fn: Callable[[], float] | None = None,
    ) -> None:
        self._limiter = SlidingWindowRateLimiter(
            max_per_minute=max_per_minute, now_fn=now_fn
        )
        self._locks: dict[str, asyncio.Lock] = {}
        self._pending: dict[str, int] = {}
        self._queue_size = queue_size
        self.total_sent = 0
        self.total_blocked = 0

    @property
    def max_per_minute(self) -> int:
        """当前主动消息配额。"""
        return self._limiter.max_per_minute

    @asynccontextmanager
    async def slot(
        self, key: str, *, rate_limited: bool = False
    ) -> AsyncIterator[None]:
        """占用一个发送槽位；进入即串行化该会话的发送。

        Args:
            key: 会话键（``u:<openid>`` / ``g:<group_openid>``）。
            rate_limited: 是否计入主动消息限流配额。
        """
        pending = self._pending.get(key, 0)
        if self._queue_size > 0 and pending >= self._queue_size:
            raise SendQueueError(
                f"QQBot 发送队列已满（会话 {key}，上限 {self._queue_size}）"
            )
        self._pending[key] = pending + 1
        lock = self._locks.setdefault(key, asyncio.Lock())
        try:
            async with lock:
                if rate_limited:
                    await self._limiter.wait_acquire()
                self.total_sent += 1
                yield
        finally:
            remaining = self._pending.get(key, 1) - 1
            if remaining <= 0:
                self._pending.pop(key, None)
                # 会话空闲后回收锁，避免长期运行后字典无限增长
                if not lock.locked():
                    self._locks.pop(key, None)
            else:
                self._pending[key] = remaining

    def pending(self, key: str) -> int:
        """指定会话的进行中发送数（含排队等待）。"""
        return self._pending.get(key, 0)

    def clear(self) -> None:
        """清空限流窗口与队列计数（cache cleaner / 测试）。"""
        self._limiter.clear()
        self._pending.clear()
        self._locks.clear()
        self.total_sent = 0
        self.total_blocked = 0


__all__ = ["SendQueue", "SendQueueError"]
