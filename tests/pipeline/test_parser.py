#!/usr/bin/env python3
# tests/pipeline/test_parser.py
"""
测试消息解析模块（pipeline/parser.py）。

覆盖范围：
  - 纯函数：_dedup_and_truncate / _normalize_segments
  - 顶层入口：extract_full_message_context（引用/转发/缓存/超时降级）
  - 增强入口：get_enhanced_user_message（开关/增强）
  - 递归获取：_get_message_text_recursive（深度限制/缓存）
  - 并发控制：_fetch_msg_with_semaphore（请求合并/超时熔断）
  - 转发解析：_extract_text_from_message（成功/失败降级/深度省略）

测试策略：
  bot_adapter 全部通过 MagicMock + AsyncMock 提供，不依赖真实平台 API。
  通过 patch pipeline.parser._get_cfg 注入测试配置。
"""
import asyncio
import importlib
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _make_cfg(**overrides):
    """构造 parser 测试配置（覆盖 _get_cfg 的返回值）。"""
    defaults = {
        "max_context_length": 2000,
        "reply_max_depth": 3,
        "parse_cache_size": 100,
        "parse_cache_ttl": 300,
        "enable_reply_context": True,
        "enable_forward_context": True,
    }
    defaults.update(overrides)
    return MagicMock(**defaults)


def _make_adapter(**kwargs):
    """构造 bot_adapter mock：call_api 为 AsyncMock（兼容任意位置/关键字参数）。"""
    adapter = MagicMock()
    adapter.call_api = AsyncMock(**kwargs)
    return adapter


def _text_event(text: str, message_id: int = 100, reply=None):
    """构造纯文本事件（SimpleNamespace，避免 MagicMock 自动属性干扰）。"""
    return SimpleNamespace(
        message=[{"type": "text", "data": {"text": text}}],
        message_id=message_id,
        user_id=123,
        group_id=None,
        reply=reply,
    )


class TestParserSetup(unittest.IsolatedAsyncioTestCase):
    """公共 setUp：重置模块级状态 + 注入配置。"""

    def setUp(self):
        # conftest 的 autouse fixture 会驱逐 sys.modules 中的 pipeline.parser，
        # 但 pipeline 包属性仍缓存着旧模块引用；`from pipeline import parser`
        # 会命中该缓存返回旧模块，与 patch("pipeline.parser.xxx") 字符串路径
        # 解析得到的新模块不一致，导致 patch 不生效。
        # 改用 importlib.import_module 走完整导入流程（并刷新父包属性），
        # 保证 self._parser 与 patch 目标是同一个模块实例。
        self._parser = importlib.import_module("pipeline.parser")
        # 重置模块级单例的可变状态，避免跨测试残留
        self._parser._state.consecutive_timeouts = 0
        self._parser._state.breaker_closed_at = None
        self._parser._state.pending_get_msg.clear()
        self._parser._state.parsed_cache = None

        self._cfg = _make_cfg()
        patcher = patch("pipeline.parser._get_cfg", return_value=self._cfg)
        patcher.start()
        self.addCleanup(patcher.stop)


class TestPureFunctions(TestParserSetup):
    """纯函数：无需 bot_adapter。"""

    def test_dedup_and_truncate_keeps_order(self):
        parts = ["a", "b", "a", "c"]
        result = self._parser._dedup_and_truncate(parts)
        self.assertEqual(result, "a b c")

    def test_dedup_and_truncate_empty(self):
        self.assertEqual(self._parser._dedup_and_truncate([]), "")

    def test_dedup_and_truncate_clips_long(self):
        self._cfg.max_context_length = 5
        result = self._parser._dedup_and_truncate(["hello world"])
        self.assertTrue(result.startswith("hello"))
        self.assertIn("已截断", result)

    def test_normalize_segments_mixed(self):
        class FakeSeg:
            type = "image"
            data = {"url": "x"}

        segs = [
            {"type": "text", "data": {"text": "hi"}},
            FakeSeg(),
        ]
        result = self._parser._normalize_segments(segs)
        self.assertEqual(result[0], {"type": "text", "data": {"text": "hi"}})
        self.assertEqual(result[1], {"type": "image", "data": {"url": "x"}})


class TestExtractFullMessageContext(TestParserSetup):
    """顶层入口 extract_full_message_context。"""

    async def test_plain_text(self):
        event = _text_event("你好")
        adapter = _make_adapter()
        result = await self._parser.extract_full_message_context(event, adapter)
        self.assertEqual(result, "你好")
        adapter.call_api.assert_not_awaited()

    async def test_plain_text_with_reply_ignored(self):
        """事件自身的 reply 段被忽略（只提取引用目标的内容）。"""
        event = SimpleNamespace(
            message=[
                {"type": "reply", "data": {"id": 5}},
                {"type": "text", "data": {"text": "当前消息"}},
            ],
            message_id=100,
            user_id=123,
            group_id=None,
            reply=None,
        )
        adapter = _make_adapter()
        result = await self._parser.extract_full_message_context(event, adapter)
        self.assertEqual(result, "当前消息")

    async def test_inline_reply_content_skips_get_msg(self):
        """reply 段自带内容（官方 QQ Bot 内联引用）时不再调用 get_msg。"""
        event = SimpleNamespace(
            message=[
                {"type": "reply", "data": {"id": 5, "content": "被引用的内容"}},
                {"type": "text", "data": {"text": "当前消息"}},
            ],
            message_id=100,
            user_id=123,
            group_id=None,
            reply=None,
        )
        adapter = _make_adapter()
        result = await self._parser.extract_full_message_context(event, adapter)
        self.assertIn("当前消息", result)
        self.assertIn("（回复的消息：被引用的内容）", result)
        adapter.call_api.assert_not_awaited()

    async def test_incoming_message_object_with_inline_reply(self):
        """base.IncomingMessage 容器（真实平台事件）也能解析内联引用。"""
        from base.message import IncomingMessage, IncomingSegment

        event = SimpleNamespace(
            message=IncomingMessage(
                segments=[
                    IncomingSegment(
                        "reply", {"id": "R1", "content": "引用内容"}
                    ),
                    IncomingSegment("text", {"text": "当前消息"}),
                ]
            ),
            message_id=100,
            user_id=123,
            group_id=None,
            reply=None,
        )
        adapter = _make_adapter()
        result = await self._parser.extract_full_message_context(event, adapter)
        self.assertIn("当前消息", result)
        self.assertIn("（回复的消息：引用内容）", result)
        adapter.call_api.assert_not_awaited()

    async def test_with_reply_recursive(self):
        event = _text_event("正文", reply=SimpleNamespace(message_id=5))
        adapter = _make_adapter(return_value={
            "message": [{"type": "text", "data": {"text": "被引用的内容"}}],
        })
        result = await self._parser.extract_full_message_context(event, adapter, max_depth=3)
        self.assertIn("正文", result)
        self.assertIn("被引用的内容", result)
        adapter.call_api.assert_awaited_once_with("get_msg", message_id=5)

    async def test_cache_hit_skips_api(self):
        event = _text_event("缓存测试")
        adapter = _make_adapter()
        await self._parser.extract_full_message_context(event, adapter, max_depth=3)
        # 第二次调用应命中缓存，不再触发 API
        result = await self._parser.extract_full_message_context(event, adapter, max_depth=3)
        self.assertEqual(result, "缓存测试")
        adapter.call_api.assert_not_awaited()

    async def test_overall_timeout_returns_empty(self):
        """整体解析超时回退空串（而非占位符），由调用方回退原文。"""
        event = _text_event("正文")

        async def slow_impl(*args, **kwargs):
            await asyncio.sleep(30)
            return "x"

        adapter = _make_adapter()
        with patch("pipeline.parser._extract_full_message_context_impl", new=slow_impl), \
             patch("pipeline.parser._OVERALL_TIMEOUT", 0.1):
            self.assertIs(self._parser._extract_full_message_context_impl, slow_impl)
            result = await self._parser.extract_full_message_context(event, adapter, max_depth=3)
        self.assertEqual(result, "")

    async def test_depth_exceeded_returns_empty(self):
        event = _text_event("正文")
        adapter = _make_adapter()
        result = await self._parser.extract_full_message_context(event, adapter, depth=5, max_depth=3)
        self.assertEqual(result, "")


class TestGetEnhancedUserMessage(TestParserSetup):
    """增强入口 get_enhanced_user_message。"""

    async def test_disabled_returns_original(self):
        self._cfg.enable_reply_context = False
        self._cfg.enable_forward_context = False
        event = _text_event("原文")
        adapter = _make_adapter()
        result = await self._parser.get_enhanced_user_message(event, adapter, "原文")
        self.assertEqual(result, "原文")

    async def test_enabled_returns_enhanced(self):
        event = _text_event("原文", reply=SimpleNamespace(message_id=5))
        adapter = _make_adapter(return_value={
            "message": [{"type": "text", "data": {"text": "引用内容"}}],
        })
        result = await self._parser.get_enhanced_user_message(event, adapter, "原文")
        self.assertIn("原文", result)
        self.assertIn("引用内容", result)

    async def test_parse_failure_keeps_original_with_placeholder(self):
        """引用获取失败时保留原文 + 错误占位符（告知 LLM 引用存在但不可得）。"""
        event = _text_event("原文", reply=SimpleNamespace(message_id=5))

        async def fail(*args, **kwargs):
            raise RuntimeError("get_msg failed")

        adapter = MagicMock()
        adapter.call_api = fail
        result = await self._parser.get_enhanced_user_message(event, adapter, "原文")
        self.assertIn("原文", result)
        self.assertIn("出错", result)


class TestForwardParsing(TestParserSetup):
    """转发消息解析 _extract_text_from_message。"""

    async def test_forward_nodes_parsed(self):
        event = SimpleNamespace(
            message=[{"type": "forward", "data": {"id": "99"}}],
            message_id=100,
            user_id=123,
            group_id=None,
            reply=None,
        )
        adapter = _make_adapter(return_value={
            "message": [
                # OneBot v11 转发节点：content 为纯文本（str）
                {"data": {"content": "转发内容A"}},
                {"data": {"content": "纯文本节点"}},
            ],
        })
        result = await self._parser.extract_full_message_context(event, adapter, max_depth=3)
        self.assertIn("转发内容A", result)
        self.assertIn("纯文本节点", result)
        adapter.call_api.assert_awaited_once_with("get_forward_msg", id="99")

    async def test_forward_failure_degrades(self):
        event = SimpleNamespace(
            message=[{"type": "forward", "data": {"id": "99"}}],
            message_id=100,
            user_id=123,
            group_id=None,
            reply=None,
        )
        adapter = _make_adapter(side_effect=RuntimeError("boom"))
        result = await self._parser.extract_full_message_context(event, adapter, max_depth=3)
        self.assertIn("获取转发消息内容失败", result)

    async def test_forward_depth_limit(self):
        """嵌套转发超过 max_depth 时返回省略占位符。"""
        seg_list = [
            {"type": "forward", "data": {"id": "1"}},
        ]
        nested = [
            {"type": "forward", "data": {"id": "2"}},
        ]
        adapter = MagicMock()

        async def get_forward_msg(*args, **kwargs):
            if kwargs.get("id") == "1":
                return {"message": [{"data": {"content": nested}}]}
            return {"message": [{"data": {"content": "深层"}}]}

        adapter.call_api = get_forward_msg
        result = await self._parser._extract_text_from_message(seg_list, adapter, depth=3, max_depth=3)
        # depth=3 >= max_depth=3 → 第二层返回省略占位符
        self.assertIn("转发消息层数过深，已省略", result)


class TestRecursiveFetch(TestParserSetup):
    """递归获取 _get_message_text_recursive。"""

    async def test_depth_limit_placeholder(self):
        adapter = _make_adapter()
        result = await self._parser._get_message_text_recursive(
            adapter, 1, depth=4, max_depth=3
        )
        self.assertEqual(result, "（消息引用层数过深，已省略）")
        adapter.call_api.assert_not_awaited()

    async def test_processed_id_dedup(self):
        adapter = _make_adapter()
        result = await self._parser._get_message_text_recursive(
            adapter, 7, depth=0, max_depth=3, processed_ids={7}
        )
        self.assertEqual(result, "")
        adapter.call_api.assert_not_awaited()

    async def test_api_failure_returns_error_placeholder(self):
        adapter = _make_adapter(side_effect=RuntimeError("network down"))
        result = await self._parser._get_message_text_recursive(adapter, 1, depth=0, max_depth=3)
        self.assertEqual(result, "（获取消息内容时出错）")


class TestFetchMsgSemaphore(TestParserSetup):
    """并发控制 _fetch_msg_with_semaphore。"""

    async def test_request_merging(self):
        """相同 message_id 的并发请求只触发一次实际 API 调用。"""
        adapter = MagicMock()
        calls = 0

        async def slow_get_msg(*args, **kwargs):
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.05)
            return {"message": [{"type": "text", "data": {"text": "hello"}}]}

        adapter.call_api = slow_get_msg
        r1 = asyncio.create_task(self._parser._fetch_msg_with_semaphore(adapter, 42))
        r2 = asyncio.create_task(self._parser._fetch_msg_with_semaphore(adapter, 42))
        res = await asyncio.gather(r1, r2)
        self.assertEqual(calls, 1)
        self.assertEqual(res[0], res[1])

    async def test_circuit_breaker_after_consecutive_timeouts(self):
        """连续超时达到阈值后触发熔断，跳过后续 API 调用。"""
        adapter = MagicMock()

        async def timeout_call(*args, **kwargs):
            raise asyncio.TimeoutError()

        adapter.call_api = timeout_call
        # 前 3 次超时
        for _ in range(3):
            with self.assertRaises(asyncio.TimeoutError):
                await self._parser._fetch_msg_with_semaphore(adapter, 1)
        # 第 4 次应触发熔断（不再调用 API）
        with self.assertRaises(asyncio.TimeoutError):
            await self._parser._fetch_msg_with_semaphore(adapter, 2)
        self.assertEqual(self._parser._state.consecutive_timeouts, 3)
        self.assertIsNotNone(self._parser._state.breaker_closed_at)

    async def test_success_resets_timeout_count(self):
        adapter = MagicMock()
        calls = {"n": 0}

        async def flaky(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] <= 2:
                raise asyncio.TimeoutError()
            return {"message": [{"type": "text", "data": {"text": "ok"}}]}

        adapter.call_api = flaky
        for _ in range(2):
            with self.assertRaises(asyncio.TimeoutError):
                await self._parser._fetch_msg_with_semaphore(adapter, 1)
        self.assertEqual(self._parser._state.consecutive_timeouts, 2)
        result = await self._parser._fetch_msg_with_semaphore(adapter, 1)
        self.assertEqual(result["message"][0]["data"]["text"], "ok")
        # 成功后计数归零，熔断状态复位
        self.assertEqual(self._parser._state.consecutive_timeouts, 0)
        self.assertIsNone(self._parser._state.breaker_closed_at)


if __name__ == "__main__":
    unittest.main()
