#!/usr/bin/env python3
"""
测试消息语义聚集管理器 (pipeline/message_aggregator.py)。

测试覆盖：
  1. 超时触发聚集（host handler 调用 wait_for_aggregation）
  2. 最大片段数触发聚集
  3. 跨会话隔离（不同 conversation_id 不互相影响）
  4. flush() 的正确性
  5. cancel() 的正确性
  6. 空片段、None 等边界情况
  7. 无效构造参数验证
"""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import asyncio
import unittest

from pipeline.message_aggregator import MessageAggregator


class TestMessageAggregator(unittest.TestCase):
    """同步测试：构造参数验证、属性读写。"""

    def test_default_construction(self):
        agg = MessageAggregator()
        self.assertEqual(agg.timeout, 3.0)
        self.assertEqual(agg.max_segments, 10)
        self.assertEqual(agg.separator, "\n")
        self.assertEqual(agg.buffer_count, 0)

    def test_custom_construction(self):
        agg = MessageAggregator(timeout=1.5, max_segments=5, separator=" ")
        self.assertEqual(agg.timeout, 1.5)
        self.assertEqual(agg.max_segments, 5)
        self.assertEqual(agg.separator, " ")

    def test_invalid_timeout(self):
        with self.assertRaises(ValueError):
            MessageAggregator(timeout=0)
        with self.assertRaises(ValueError):
            MessageAggregator(timeout=-1)

    def test_invalid_max_segments(self):
        with self.assertRaises(ValueError):
            MessageAggregator(max_segments=0)
        with self.assertRaises(ValueError):
            MessageAggregator(max_segments=-5)

    def test_property_setters(self):
        agg = MessageAggregator()
        agg.timeout = 5.0
        self.assertEqual(agg.timeout, 5.0)
        agg.max_segments = 20
        self.assertEqual(agg.max_segments, 20)
        agg.separator = " | "
        self.assertEqual(agg.separator, " | ")

    def test_invalid_property_setters(self):
        agg = MessageAggregator()
        with self.assertRaises(ValueError):
            agg.timeout = 0
        with self.assertRaises(ValueError):
            agg.max_segments = 0


class TestMessageAggregatorAsync(unittest.IsolatedAsyncioTestCase):
    """异步测试：核心方法测试。"""

    async def test_first_push_returns_is_host_true(self):
        """第一条消息 push 后返回 (None, True)，当前 handler 成为 host。"""
        agg = MessageAggregator(timeout=1.0)
        text, is_host = await agg.push("user1", "conv1", "你好")
        self.assertIsNone(text)
        self.assertTrue(is_host)

    async def test_second_push_returns_is_host_false(self):
        """第二条消息 push 返回 (None, False)，有 host 在等待。"""
        agg = MessageAggregator(timeout=1.0)
        await agg.push("user1", "conv1", "第一句")
        text, is_host = await agg.push("user1", "conv1", "第二句")
        self.assertIsNone(text)
        self.assertFalse(is_host)

    async def test_max_segments_triggers_flush(self):
        """达到 max_segments 后立即 flush 并返回聚合文本。"""
        agg = MessageAggregator(timeout=10.0, max_segments=3, separator="\n")
        _, h1 = await agg.push("user1", "conv1", "片段1")
        self.assertTrue(h1)
        _, h2 = await agg.push("user1", "conv1", "片段2")
        self.assertFalse(h2)
        text, h3 = await agg.push("user1", "conv1", "片段3")
        self.assertEqual(text, "片段1\n片段2\n片段3")
        self.assertFalse(h3)

    async def test_max_segments_custom_separator(self):
        """使用自定义分隔符的聚集结果。"""
        agg = MessageAggregator(timeout=10.0, max_segments=2, separator=" ")
        _, _ = await agg.push("user1", "conv1", "a")
        text, _ = await agg.push("user1", "conv1", "b")
        self.assertEqual(text, "a b")

    async def test_max_segments_one_flushes_fresh_buffer(self):
        """max_segments=1 时，新建缓冲区首条消息即立即 flush（而非等超时）。"""
        agg = MessageAggregator(timeout=10.0, max_segments=1)
        text, is_host = await agg.push("user1", "conv1", "solo")
        self.assertEqual(text, "solo")
        self.assertFalse(is_host)
        self.assertEqual(agg.buffer_count, 0)

    async def test_expired_host_cannot_steal_next_round(self):
        """过期 host 调用 wait_for_aggregation 不会误抢新一轮缓冲区。"""
        agg = MessageAggregator(timeout=10.0, max_segments=2)
        _, h1 = await agg.push("user1", "conv1", "round1_a")
        self.assertTrue(h1)

        # 第 2 条触发 max_segments flush，round1 缓冲区被移除
        text, h2 = await agg.push("user1", "conv1", "round1_b")
        self.assertEqual(text, "round1_a\nround1_b")

        # 新一轮：在独立 task 中 push，成为新一轮 host
        async def _round2_host():
            _, h3 = await agg.push("user1", "conv1", "round2_a")
            self.assertTrue(h3)
        task = asyncio.create_task(_round2_host())
        await task
        self.assertEqual(agg.buffer_count, 1)

        # 过期 host（h1 的 handler）延迟调用 wait：应返回 None，不误删新一轮缓冲
        result = await agg.wait_for_aggregation("user1", "conv1")
        self.assertIsNone(result)
        self.assertEqual(agg.buffer_count, 1)

        # 新一轮缓冲仍可正常 flush
        r = await agg.flush("user1", "conv1")
        self.assertEqual(r, "round2_a")

    async def test_wait_returns_none_when_buffer_replaced(self):
        """等待期间缓冲被 flush 并重建后，过期 host 不误删新一轮缓冲。"""
        agg = MessageAggregator(timeout=30.0, max_segments=3)
        results = {}

        async def _host():
            _, h = await agg.push("user1", "conv1", "a")
            results["h"] = h
            results["wait_result"] = await agg.wait_for_aggregation("user1", "conv1")

        host_task = asyncio.create_task(_host())
        await asyncio.sleep(0)  # 让 host 完成 push 并进入等待循环

        # 主 task 追加到 max_segments → flush round1（移除缓冲区）
        _, _ = await agg.push("user1", "conv1", "b")
        text, _ = await agg.push("user1", "conv1", "c")
        self.assertEqual(text, "a\nb\nc")

        # 新一轮在独立 task 建立
        async def _new_host():
            _, h = await agg.push("user1", "conv1", "x")
            results["new_h"] = h
        new_task = asyncio.create_task(_new_host())
        await new_task

        # host 的 wait 应返回 None（其缓冲已被 flush，且新缓冲归属他人）
        await host_task
        self.assertIsNone(results.get("wait_result"))
        self.assertEqual(agg.buffer_count, 1)

        # 新一轮缓冲可正常 flush
        r = await agg.flush("user1", "conv1")
        self.assertEqual(r, "x")

    async def test_timeout_triggers_flush_via_wait(self):
        """host handler 调用 wait_for_aggregation，超时后返回聚合文本。"""
        agg = MessageAggregator(timeout=0.05, max_segments=10)
        _, is_host = await agg.push("user1", "conv1", "第一句")
        self.assertTrue(is_host)
        _, is_host = await agg.push("user1", "conv1", "第二句")
        self.assertFalse(is_host)

        # host handler 等待超时
        result = await agg.wait_for_aggregation("user1", "conv1")
        self.assertEqual(result, "第一句\n第二句")

    async def test_cross_conversation_isolation(self):
        """不同 conversation_id 的缓冲区互相隔离。"""
        agg = MessageAggregator(timeout=10.0, max_segments=3)
        # 会话 A
        _, h1 = await agg.push("user1", "conv_a", "A1")
        self.assertTrue(h1)
        _, h2 = await agg.push("user1", "conv_a", "A2")
        self.assertFalse(h2)
        # 会话 B
        text_b1, h3 = await agg.push("user1", "conv_b", "B1")
        self.assertIsNone(text_b1)
        self.assertTrue(h3)  # 不同会话，成为新 host
        # 会话 A 第三条触发 flush
        text_a3, h4 = await agg.push("user1", "conv_a", "A3")
        self.assertEqual(text_a3, "A1\nA2\nA3")
        self.assertFalse(h4)
        # 会话 B 第二条（未达到 max_segments，有 host）
        text_b2, h5 = await agg.push("user1", "conv_b", "B2")
        self.assertIsNone(text_b2)
        self.assertFalse(h5)

    async def test_cross_user_isolation(self):
        """不同 user_id 的缓冲区互相隔离。"""
        agg = MessageAggregator(timeout=10.0, max_segments=2)
        # 用户 X
        _, h1 = await agg.push("user_x", "conv1", "X1")
        self.assertTrue(h1)
        text_x, h2 = await agg.push("user_x", "conv1", "X2")
        self.assertEqual(text_x, "X1\nX2")
        self.assertFalse(h2)
        # 用户 Y
        _, h3 = await agg.push("user_y", "conv1", "Y1")
        self.assertTrue(h3)
        text_y, h4 = await agg.push("user_y", "conv1", "Y2")
        self.assertEqual(text_y, "Y1\nY2")
        self.assertFalse(h4)

    async def test_flush_returns_aggregated_text(self):
        """flush() 强制返回聚合文本并清除缓冲区。"""
        agg = MessageAggregator(timeout=10.0)
        await agg.push("user1", "conv1", "第一行")
        await agg.push("user1", "conv1", "第二行")
        result = await agg.flush("user1", "conv1")
        self.assertEqual(result, "第一行\n第二行")
        self.assertEqual(agg.buffer_count, 0)

    async def test_flush_empty_buffer(self):
        """不存在的缓冲区 flush 返回空字符串。"""
        agg = MessageAggregator()
        result = await agg.flush("nonexistent", "nope")
        self.assertEqual(result, "")

    async def test_cancel_removes_buffer(self):
        """cancel() 取消待处理聚集，移除缓冲区。"""
        agg = MessageAggregator(timeout=10.0)
        await agg.push("user1", "conv1", "待取消的消息")
        self.assertEqual(agg.buffer_count, 1)
        agg.cancel("user1", "conv1")
        self.assertEqual(agg.buffer_count, 0)
        # 取消后 push 应该是全新的缓冲区（重新成为 host）
        text, is_host = await agg.push("user1", "conv1", "新消息")
        self.assertIsNone(text)
        self.assertTrue(is_host)

    async def test_cancel_nonexistent(self):
        """取消不存在的缓冲区不报错。"""
        agg = MessageAggregator()
        agg.cancel("nobody", "nothing")

    async def test_flush_timed_out_buffer(self):
        """flush() 在超时后仍能正确返回聚合文本。"""
        agg = MessageAggregator(timeout=0.05, max_segments=10)
        _, h1 = await agg.push("user1", "conv1", "超时测试1")
        self.assertTrue(h1)
        _, h2 = await agg.push("user1", "conv1", "超时测试2")
        self.assertFalse(h2)
        # 不需要 wait_for_aggregation，直接 flush
        await asyncio.sleep(0.08)
        result = await agg.flush("user1", "conv1")
        self.assertEqual(result, "超时测试1\n超时测试2")
        self.assertEqual(agg.buffer_count, 0)

    async def test_empty_segments_filtered(self):
        """空片段在聚合时被过滤。"""
        agg = MessageAggregator(timeout=10.0, max_segments=3)
        await agg.push("user1", "conv1", "")
        await agg.push("user1", "conv1", "中间")
        text, _ = await agg.push("user1", "conv1", "")
        self.assertEqual(text, "中间")

    async def test_multiple_bursts(self):
        """多次聚集突发：wait_for_aggregation → 新消息建立新缓冲区。"""
        agg = MessageAggregator(timeout=0.05, max_segments=5)
        # 第一批：2 条消息
        _, h1 = await agg.push("user1", "conv1", "batch1_a")
        self.assertTrue(h1)
        _, h2 = await agg.push("user1", "conv1", "batch1_b")
        self.assertFalse(h2)
        # host handler 等待超时
        result = await agg.wait_for_aggregation("user1", "conv1")
        self.assertEqual(result, "batch1_a\nbatch1_b")
        # 第二批：新消息，新 host
        _, h3 = await agg.push("user1", "conv1", "batch2_a")
        self.assertTrue(h3)
        _, h4 = await agg.push("user1", "conv1", "batch2_b")
        self.assertFalse(h4)
        # 强制 flush 第二批
        r3 = await agg.flush("user1", "conv1")
        self.assertEqual(r3, "batch2_a\nbatch2_b")

    async def test_separator_none_segments(self):
        """过滤 None 片段。"""
        agg = MessageAggregator(max_segments=3)
        result = agg._join_segments(["a", "", None, "b"])
        self.assertEqual(result, "a\nb")

    async def test_buffer_count_tracking(self):
        """buffer_count 正确反映活跃缓冲区数量。"""
        agg = MessageAggregator(timeout=10.0, max_segments=5)
        self.assertEqual(agg.buffer_count, 0)
        await agg.push("u1", "c1", "msg1")
        self.assertEqual(agg.buffer_count, 1)
        await agg.push("u1", "c2", "msg1")
        self.assertEqual(agg.buffer_count, 2)
        await agg.flush("u1", "c1")
        self.assertEqual(agg.buffer_count, 1)
        await agg.flush("u1", "c2")
        self.assertEqual(agg.buffer_count, 0)


if __name__ == "__main__":
    unittest.main()
