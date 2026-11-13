# tests/adapters/test_qqbot_queue.py
"""QQBot 发送闸门（按会话串行 + 主动消息限流）测试。"""

import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from adapters.qqbot.queue import SendQueue, SendQueueError


class TestSendQueue(unittest.IsolatedAsyncioTestCase):
    async def test_same_key_serialized(self) -> None:
        queue = SendQueue(queue_size=10)
        order: list[str] = []

        async def _send(tag: str) -> None:
            async with queue.slot("u:openid"):
                order.append(f"{tag}:start")
                await asyncio.sleep(0.02)
                order.append(f"{tag}:end")

        await asyncio.gather(_send("a"), _send("b"))
        assert order in (
            ["a:start", "a:end", "b:start", "b:end"],
            ["b:start", "b:end", "a:start", "a:end"],
        )

    async def test_different_keys_not_serialized(self) -> None:
        queue = SendQueue(queue_size=10)
        overlapping = False
        active = 0

        async def _send(key: str) -> None:
            nonlocal overlapping, active
            async with queue.slot(key):
                active += 1
                if active > 1:
                    overlapping = True
                await asyncio.sleep(0.03)
                active -= 1

        await asyncio.gather(_send("u:a"), _send("u:b"))
        assert overlapping is True

    async def test_rate_limit_only_for_active_messages(self) -> None:
        queue = SendQueue(max_per_minute=30)
        with patch.object(
            queue._limiter, "wait_acquire", new=AsyncMock(return_value=False)
        ) as wait:
            async with queue.slot("u:a", rate_limited=False):
                pass
            wait.assert_not_awaited()
            async with queue.slot("u:a", rate_limited=True):
                pass
            wait.assert_awaited_once()

    async def test_queue_full_rejects(self) -> None:
        queue = SendQueue(queue_size=1)
        release = asyncio.Event()

        async def _hold() -> None:
            async with queue.slot("u:a"):
                await release.wait()

        holder = asyncio.create_task(_hold())
        await asyncio.sleep(0.01)
        with self.assertRaises(SendQueueError):
            async with queue.slot("u:a"):
                pass
        release.set()
        await holder
        assert queue.pending("u:a") == 0

    async def test_counter_and_clear(self) -> None:
        queue = SendQueue(queue_size=10)
        async with queue.slot("u:a"):
            pass
        assert queue.total_sent == 1
        queue.clear()
        assert queue.total_sent == 0
        assert queue.pending("u:a") == 0
