#!/usr/bin/env python3
# tests/pipeline/test_pipeline_rollback.py
"""
测试 Pipeline 事务性回滚机制。

覆盖：
  - track_resource() / rollback() 基本功能
  - 逆序清理
  - 幂等性
  - 单任务失败不阻断其他任务
"""

import unittest
from unittest.mock import AsyncMock, MagicMock


class TestMessageContextRollback(unittest.TestCase):
    """测试 MessageContext 的资源跟踪与回滚机制。"""

    def _make_context(self, **overrides):
        """创建一个轻量 MessageContext 实例用于测试。"""
        from pipeline.message_context import MessageContext
        from pipeline.message_context_data import MessageContextData

        ctx = object.__new__(MessageContext)
        ctx.data = MagicMock(spec=MessageContextData)
        ctx._cfg = MagicMock()
        ctx._cleanup_tasks = []
        ctx._llm_service = None
        ctx._memory_service = None
        ctx._ocr_service = None
        ctx._audit_service = None
        ctx._meme_service = None
        ctx._image_caption_service = None
        ctx._is_rate_limited = False
        return ctx

    def test_track_resource_adds_cleanup_task(self):
        ctx = self._make_context()
        cleanup = AsyncMock()
        ctx.track_resource(cleanup)
        self.assertEqual(len(ctx._cleanup_tasks), 1)
        self.assertIs(ctx._cleanup_tasks[0], cleanup)

    def test_rollback_executes_all_cleanups(self):
        ctx = self._make_context()
        cleanup1 = AsyncMock()
        cleanup2 = AsyncMock()
        ctx.track_resource(cleanup1)
        ctx.track_resource(cleanup2)

        import asyncio
        asyncio.run(ctx.rollback())

        cleanup1.assert_awaited_once()
        cleanup2.assert_awaited_once()

    def test_rollback_reverse_order(self):
        """验证清理任务按逆序执行（后注册的先清理）。"""
        ctx = self._make_context()
        order = []

        async def cleanup_a():
            order.append("a")

        async def cleanup_b():
            order.append("b")

        async def cleanup_c():
            order.append("c")

        ctx.track_resource(cleanup_a)
        ctx.track_resource(cleanup_b)
        ctx.track_resource(cleanup_c)

        import asyncio
        asyncio.run(ctx.rollback())

        self.assertEqual(order, ["c", "b", "a"])

    def test_rollback_stops_after_first_call(self):
        """验证 rollback 是幂等的——多次调用仅首次生效。"""
        ctx = self._make_context()
        call_count = 0

        async def cleanup():
            nonlocal call_count
            call_count += 1

        ctx.track_resource(cleanup)

        import asyncio
        asyncio.run(ctx.rollback())
        asyncio.run(ctx.rollback())

        self.assertEqual(call_count, 1)

    def test_rollback_resets_rate_limit_flag(self):
        ctx = self._make_context()
        ctx._is_rate_limited = True

        import asyncio
        asyncio.run(ctx.rollback())

        self.assertFalse(ctx._is_rate_limited)

    def test_single_cleanup_failure_does_not_block_others(self):
        """验证单个清理失败不阻断后续清理。"""
        ctx = self._make_context()
        order = []

        async def cleanup_fail():
            order.append("fail")
            raise RuntimeError("cleanup error")

        async def cleanup_ok():
            order.append("ok")

        ctx.track_resource(cleanup_ok)
        ctx.track_resource(cleanup_fail)
        ctx.track_resource(cleanup_ok)

        import asyncio
        asyncio.run(ctx.rollback())

        # 逆序：ok → fail → ok
        self.assertEqual(order, ["ok", "fail", "ok"])

    def test_rollback_after_no_tasks(self):
        """无清理任务时 rollback 不报错。"""
        ctx = self._make_context()

        import asyncio
        asyncio.run(ctx.rollback())
        # 应静默通过


if __name__ == "__main__":
    unittest.main()
