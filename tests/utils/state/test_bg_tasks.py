#!/usr/bin/env python3
# tests/utils/test_bg_tasks.py
"""
测试后台任务追踪统一设施（utils/state/bg_tasks.py）。
"""

import asyncio
import unittest

from utils.state import bg_tasks


async def _noop() -> None:
    """立即完成的空协程。"""


async def _boom() -> None:
    raise RuntimeError("boom")


async def _sleep_forever() -> None:
    await asyncio.Event().wait()


class TestTrack(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # 清空全局容器，避免跨用例串扰
        self._pending = [t for t in bg_tasks.get_all() if not t.done()]
        for task in self._pending:
            task.cancel()
        bg_tasks.get_all().clear()

    async def asyncTearDown(self):
        for task in list(bg_tasks.get_all()):
            if not task.done():
                task.cancel()
        bg_tasks.get_all().clear()
        if self._pending:
            await asyncio.gather(*self._pending, return_exceptions=True)

    async def test_track_keeps_reference_and_discards_after_done(self):
        task = asyncio.create_task(_noop())
        bg_tasks.track(task)
        self.assertIn(task, bg_tasks.get_all())
        await task
        # 完成回调已从容器移除
        self.assertNotIn(task, bg_tasks.get_all())

    async def test_on_error_called_with_exception(self):
        errors = []
        task = asyncio.create_task(_boom())
        bg_tasks.track(task, on_error=errors.append)
        # gather 吞掉任务异常，由 track 的 on_error 回调消费
        await asyncio.gather(task, return_exceptions=True)
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], RuntimeError)

    async def test_cancelled_task_does_not_trigger_on_error(self):
        errors = []
        task = asyncio.create_task(_sleep_forever())
        bg_tasks.track(task, on_error=errors.append)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        self.assertEqual(errors, [])

    async def test_default_on_error_consumes_exception(self):
        """未提供 on_error 时异常仍被安全消费（debug 日志），不泄漏到事件循环。"""
        task = asyncio.create_task(_boom())
        bg_tasks.track(task)
        await asyncio.gather(task, return_exceptions=True)

    async def test_custom_container(self):
        container: set[asyncio.Task] = set()
        task = asyncio.create_task(_noop())
        bg_tasks.track(task, container=container)
        self.assertIn(task, container)
        self.assertNotIn(task, bg_tasks.get_all())
        await task
        self.assertNotIn(task, container)


class TestCancelAndWait(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        for task in list(bg_tasks.get_all()):
            if not task.done():
                task.cancel()
        bg_tasks.get_all().clear()

    async def asyncTearDown(self):
        for task in list(bg_tasks.get_all()):
            if not task.done():
                task.cancel()
        bg_tasks.get_all().clear()

    async def test_cancel_all_global(self):
        task = asyncio.create_task(_sleep_forever())
        bg_tasks.track(task)
        cancelled = bg_tasks.cancel_all()
        self.assertEqual(cancelled, 1)
        # cancel() 在下一次事件循环轮转时才投递 CancelledError
        await asyncio.gather(task, return_exceptions=True)
        self.assertTrue(task.cancelled())

    async def test_cancel_all_done_tasks_skipped(self):
        task = asyncio.create_task(_noop())
        bg_tasks.track(task)
        await task
        self.assertEqual(bg_tasks.cancel_all(), 0)

    async def test_cancel_and_wait_custom_container(self):
        container: set[asyncio.Task] = set()
        task = asyncio.create_task(_sleep_forever())
        bg_tasks.track(task, container=container)
        await bg_tasks.cancel_and_wait(container)
        self.assertTrue(task.cancelled())
        self.assertTrue(task.done())


if __name__ == "__main__":
    unittest.main()
