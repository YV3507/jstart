#!/usr/bin/env python3
# tests/adapters/test_wechat_adapter.py
"""
微信适配器（adapters/wechat/）测试套件

覆盖：
  - adapters/wechat/message.py: wechat_to_text, _parse_message_item,
    _resolve_image_label, onebot_message_to_text
  - adapters/wechat/bot.py: WeChatBotAdapter._degrade_reply（静态方法降级CQ码）
  - adapters/wechat/heartbeat.py: update_last_active, mark_no_reply,
    is_passive, get_expired_users
  - adapters/wechat/event.py: wechat_message_to_base_event, set_bot_fake_qq,
    get_or_create_fake_qq（伪QQ映射）
"""

import sys
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from adapters.wechat import degrade as _wechat_degrade
from adapters.wechat import event as _wechat_event
from adapters.wechat import heartbeat as _wechat_heartbeat
from adapters.wechat import message as _wechat_message
from adapters.wechat.bot import WeChatBotAdapter
from utils.throttle import sliding_window as _wechat_rate_limiter


def _make_msg(text: str = "", msg_type: str = "text",
              user_id: str = "wx_user_abc",
              sender_name: str = "微信用户",
              quoted_text: str = "",
              raw_item_list=None):
    """构造模拟的 WeChatBot SDK 消息对象。"""
    msg = MagicMock()
    msg.text = text
    msg.type = msg_type
    msg.user_id = user_id
    msg.sender_name = sender_name
    msg.raw = None

    if quoted_text:
        quoted = MagicMock()
        quoted.text = quoted_text
        quoted.title = ""
        msg.quoted_message = quoted
    else:
        msg.quoted_message = None

    if raw_item_list is not None:
        msg.raw = {"item_list": raw_item_list}

    return msg


def _make_mock_cfg(overrides=None):
    """构造模拟的 WeChatConfig，用于实例化 WeChatBotAdapter。"""
    cfg = MagicMock()
    cfg.wechat_enable = True
    cfg.wechat_allow_users = ""
    cfg.wechat_rate_limit = 10
    cfg.wechat_fake_qq_base = 800000000
    cfg.wechat_degrade_mode = "normal"
    cfg.wechat_meme_db_path = ""
    cfg.wechat_heartbeat_interval = 79200
    cfg.wechat_heartbeat_message = ".keepalive"
    cfg.wechat_max_no_reply_heartbeats = 3
    if overrides:
        for k, v in overrides.items():
            setattr(cfg, k, v)
    return cfg


# =============================================================================
# 消息转换测试（wechat_to_text / _parse_message_item / onebot_message_to_text）
# =============================================================================


class TestWechatToText(unittest.IsolatedAsyncioTestCase):
    """测试 wechat_to_text：微信 SDK 消息对象 → 纯文本降级。"""

    def test_text_message(self):
        result = _wechat_message.wechat_to_text(_make_msg(text="你好"))
        self.assertEqual(result, "你好")

    def test_image_message(self):
        result = _wechat_message.wechat_to_text(
            _make_msg(text="", msg_type="image"))
        self.assertEqual(result, "[图片]")

    def test_voice_message(self):
        result = _wechat_message.wechat_to_text(
            _make_msg(text="", msg_type="voice"))
        self.assertEqual(result, "[语音]")

    def test_video_message(self):
        result = _wechat_message.wechat_to_text(
            _make_msg(text="", msg_type="video"))
        self.assertEqual(result, "[视频]")

    def test_file_message(self):
        msg = _make_msg(text="", msg_type="file")
        msg.files = [MagicMock(file_name="doc.pdf")]
        result = _wechat_message.wechat_to_text(msg)
        self.assertIn("doc.pdf", result)

    def test_empty_message(self):
        result = _wechat_message.wechat_to_text(
            _make_msg(text="", msg_type="unknown"))
        self.assertEqual(result, "[非文本消息]")

    def test_none_message(self):
        self.assertEqual(_wechat_message.wechat_to_text(None), "[空消息]")

    def test_text_with_quote(self):
        msg = _make_msg(text="回复你", quoted_text="原消息")
        result = _wechat_message.wechat_to_text(msg)
        self.assertIn("原消息", result)
        self.assertIn("回复你", result)

    def test_quote_without_text(self):
        msg = _make_msg(text="", msg_type="image", quoted_text="引用内容")
        result = _wechat_message.wechat_to_text(msg)
        self.assertIn("引用内容", result)
        self.assertIn("[图片]", result)


class TestParseMessageItem(unittest.TestCase):
    """测试 _parse_message_item：iLink 引用消息结构解析。"""

    def test_type_1_text(self):
        result = _wechat_message._parse_message_item({
            "type": 1, "text_item": {"text": "Hello"}
        })
        self.assertIn("Hello", result)

    def test_type_2_image(self):
        result = _wechat_message._parse_message_item({"type": 2})
        self.assertIn("[图片]", result)

    def test_type_3_voice_with_asr(self):
        result = _wechat_message._parse_message_item({
            "type": 3, "voice_item": {"asr_text": "你好"}
        })
        self.assertIn("你好", result)

    def test_type_3_voice_no_asr(self):
        result = _wechat_message._parse_message_item({
            "type": 3, "voice_item": {}
        })
        self.assertIn("[语音]", result)

    def test_type_4_video(self):
        result = _wechat_message._parse_message_item({"type": 4})
        self.assertIn("[视频]", result)

    def test_type_5_file(self):
        result = _wechat_message._parse_message_item({
            "type": 5, "file_item": {"file_name": "test.pdf"}
        })
        self.assertIn("test.pdf", result)

    def test_type_8_unsupported(self):
        result = _wechat_message._parse_message_item({"type": 8})
        self.assertIn("[引用]", result)

    def test_empty_dict(self):
        self.assertEqual(_wechat_message._parse_message_item({}), "")

    def test_none_input(self):
        self.assertEqual(_wechat_message._parse_message_item(None), "")


class TestResolveImageLabel(unittest.TestCase):
    """测试 _resolve_image_label：OneBot image 段 → 微信端文本标签。"""

    def setUp(self):
        self._original = _wechat_message.try_resolve_meme_label

    def tearDown(self):
        _wechat_message.try_resolve_meme_label = self._original

    def test_empty_path(self):
        self.assertEqual(_wechat_message._resolve_image_label(""), "[图片]")

    def test_none_path(self):
        self.assertEqual(_wechat_message._resolve_image_label(None), "[图片]")

    def test_normal_file(self):
        self.assertEqual(
            _wechat_message._resolve_image_label("photo.jpg"), "[图片]")

    def test_64bit_hash(self):
        self.assertEqual(
            _wechat_message._resolve_image_label("a" * 64), "[表情]")

    def test_meme_resolver_called(self):
        mock_resolver = MagicMock(return_value="开心")
        _wechat_message.try_resolve_meme_label = mock_resolver
        result = _wechat_message._resolve_image_label("a" * 64)
        mock_resolver.assert_called_once_with("a" * 64)
        self.assertEqual(result, "[表情：开心]")

    def test_meme_resolver_skipped_in_text_only(self):
        """text_only 模式：不查询 memes.db，直接降为 [图片]。"""
        mock_resolver = MagicMock(return_value="开心")
        _wechat_message.try_resolve_meme_label = mock_resolver
        result = _wechat_message._resolve_image_label("a" * 64, use_meme_label=False)
        mock_resolver.assert_not_called()
        self.assertEqual(result, "[表情]")

    def test_url_cleaned(self):
        result = _wechat_message._resolve_image_label(
            "http://example.com/img.jpg?token=abc#frag"
        )
        self.assertEqual(result, "[图片]")


class TestOnebotMessageToText(unittest.TestCase):
    """测试 onebot_message_to_text：OneBot 消息段数组 → 纯文本。"""

    def test_string_input(self):
        self.assertEqual(
            _wechat_message.onebot_message_to_text("hello"), "hello")

    def test_text_segment(self):
        self.assertEqual(
            _wechat_message.onebot_message_to_text(
                [{"type": "text", "data": {"text": "你好"}}]),
            "你好",
        )

    def test_image_segment(self):
        result = _wechat_message.onebot_message_to_text(
            [{"type": "image", "data": {"file": "abc.jpg"}}]
        )
        self.assertEqual(result, "[图片]")

    def test_face_segment(self):
        result = _wechat_message.onebot_message_to_text(
            [{"type": "face", "data": {"id": "123"}}]
        )
        self.assertEqual(result, "[表情]")

    def test_at_segment(self):
        result = _wechat_message.onebot_message_to_text(
            [{"type": "at", "data": {"qq": "123456"}}]
        )
        self.assertEqual(result, "[@123456]")

    def test_mixed_segments(self):
        result = _wechat_message.onebot_message_to_text([
            {"type": "text", "data": {"text": "看 "}},
            {"type": "image", "data": {"file": "img.jpg"}},
        ])
        self.assertIn("看", result)
        self.assertIn("[图片]", result)

    def test_meme_label_kept_in_normal_mode(self):
        """normal 模式：图片哈希命中 memes.db 时保留 [表情：标签]。"""
        _wechat_message.try_resolve_meme_label = MagicMock(return_value="开心")
        try:
            result = _wechat_message.onebot_message_to_text(
                [{"type": "image", "data": {"file": "a" * 64}}]
            )
            self.assertEqual(result, "[表情：开心]")
        finally:
            _wechat_message.try_resolve_meme_label = None

    def test_meme_label_skipped_in_text_only(self):
        """text_only 模式：图片统一降为 [图片]，不解析 memes.db 标签。"""
        _wechat_message.try_resolve_meme_label = MagicMock(return_value="开心")
        try:
            result = _wechat_message.onebot_message_to_text(
                [{"type": "image", "data": {"file": "a" * 64}}],
                use_meme_label=False,
            )
            self.assertEqual(result, "[表情]")
        finally:
            _wechat_message.try_resolve_meme_label = None

    def test_mface_normal_keeps_key(self):
        """normal 模式：mface 保留 key 标记。"""
        result = _wechat_message.onebot_message_to_text(
            [{"type": "mface", "data": {"key": "doge"}}]
        )
        self.assertEqual(result, "[doge]")

    def test_mface_text_only_generic(self):
        """text_only 模式：mface 降为通用 [表情]。"""
        result = _wechat_message.onebot_message_to_text(
            [{"type": "mface", "data": {"key": "doge"}}],
            use_meme_label=False,
        )
        self.assertEqual(result, "[表情]")


# =============================================================================
# 事件转换测试（wechat_message_to_base_event / 伪QQ映射）
# =============================================================================


class TestWechatEvent(unittest.TestCase):
    """测试 wechat_message_to_base_event：微信消息 → 协议无关 MessageEvent。"""

    def test_basic_conversion(self):
        msg = _make_msg(text="Hello", user_id="wx_001", sender_name="Alice")
        event = _wechat_event.wechat_message_to_base_event(
            msg, fake_qq=800001234,
            bot_fake_qq=800000000,
        )
        self.assertEqual(event.user_id, "800001234")
        self.assertEqual(event.self_id, "800000000")
        self.assertEqual(event.raw_text, "Hello")
        self.assertEqual(event.user_name, "Alice")
        self.assertFalse(event.is_group)
        self.assertIsNone(event.group_id)
        self.assertIn("wechat", event.extra.get("platform", ""))
        self.assertEqual(event.extra.get("original_wx_user_id"), "wx_001")

    def test_get_or_create_fake_qq_deterministic(self):
        qq1 = _wechat_event.get_or_create_fake_qq("wx_abc", 800000000)
        qq2 = _wechat_event.get_or_create_fake_qq("wx_abc", 800000000)
        self.assertEqual(qq1, qq2)
        self.assertGreaterEqual(qq1, 800000000)
        self.assertLess(qq1, 800100000)

    def test_get_or_create_fake_qq_different_users(self):
        qq1 = _wechat_event.get_or_create_fake_qq("wx_001", 800000000)
        qq2 = _wechat_event.get_or_create_fake_qq("wx_002", 800000000)
        self.assertNotEqual(qq1, qq2)

    def test_set_bot_fake_qq_affects_event(self):
        _wechat_event.set_bot_fake_qq(800000001)
        try:
            msg = _make_msg(text="test", user_id="wx_003")
            event = _wechat_event.wechat_message_to_base_event(
                msg, fake_qq=800001234)
            self.assertEqual(event.self_id, "800000001")
        finally:
            _wechat_event.set_bot_fake_qq(800000000)


# =============================================================================
# 降级测试（WeChatBotAdapter._degrade_reply 静态方法）
# =============================================================================


class TestDegradeReply(unittest.TestCase):
    """测试 degrade_reply：CQ 码降级为微信可读文本标签。"""

    def test_normal_text_passthrough(self):
        result = _wechat_degrade.degrade_reply("你好世界")
        self.assertEqual(result, "你好世界")

    def test_cq_image_replaced(self):
        result = _wechat_degrade.degrade_reply("看 [CQ:image,file=a.jpg]")
        self.assertEqual(result, "看 [图片]")

    def test_cq_face_replaced(self):
        result = _wechat_degrade.degrade_reply("[CQ:face,id=123]")
        self.assertEqual(result, "[表情]")

    def test_cq_record_replaced(self):
        result = _wechat_degrade.degrade_reply("[CQ:record,file=voice.amr]")
        self.assertEqual(result, "[语音]")

    def test_cq_video_replaced(self):
        result = _wechat_degrade.degrade_reply("[CQ:video,file=movie.mp4]")
        self.assertEqual(result, "[视频]")

    def test_multiple_cq_replaced(self):
        result = _wechat_degrade.degrade_reply(
            "A [CQ:image,f=1] B [CQ:face,i=2] C"
        )
        self.assertEqual(result, "A [图片] B [表情] C")

    def test_empty_string(self):
        self.assertEqual(_wechat_degrade.degrade_reply(""), "")

    def test_none_input_returns_empty(self):
        self.assertEqual(_wechat_degrade.degrade_reply(None), "")


class TestSlidingWindowRateLimiter(unittest.IsolatedAsyncioTestCase):
    """测试 SlidingWindowRateLimiter：独立限流器。"""

    async def test_no_limit_when_disabled(self):
        limiter = _wechat_rate_limiter.SlidingWindowRateLimiter(0)
        for _ in range(20):
            self.assertTrue(await limiter.acquire())

    async def test_acquire_within_limit(self):
        limiter = _wechat_rate_limiter.SlidingWindowRateLimiter(5)
        for _ in range(5):
            self.assertTrue(await limiter.acquire())

    async def test_rejects_when_exceeded(self):
        limiter = _wechat_rate_limiter.SlidingWindowRateLimiter(3)
        for _ in range(3):
            self.assertTrue(await limiter.acquire())
        self.assertFalse(await limiter.acquire())

    async def test_window_slides_after_60s(self):
        limiter = _wechat_rate_limiter.SlidingWindowRateLimiter(3)
        for _ in range(3):
            self.assertTrue(await limiter.acquire())
        limiter.records[0] = time.time() - 61
        self.assertTrue(await limiter.acquire())

    async def test_independent_instances(self):
        limiter1 = _wechat_rate_limiter.SlidingWindowRateLimiter(2)
        limiter2 = _wechat_rate_limiter.SlidingWindowRateLimiter(2)
        self.assertTrue(await limiter1.acquire())
        self.assertTrue(await limiter1.acquire())
        self.assertFalse(await limiter1.acquire())
        self.assertTrue(await limiter2.acquire())

    async def test_reset_clears_window(self):
        limiter = _wechat_rate_limiter.SlidingWindowRateLimiter(3)
        for _ in range(3):
            self.assertTrue(await limiter.acquire())
        await limiter.reset()
        for _ in range(3):
            self.assertTrue(await limiter.acquire())

    async def test_max_per_minute_setter(self):
        limiter = _wechat_rate_limiter.SlidingWindowRateLimiter(0)
        self.assertTrue(await limiter.acquire())
        limiter.max_per_minute = 1
        self.assertTrue(await limiter.acquire())
        self.assertFalse(await limiter.acquire())


class TestRateLimiter(unittest.IsolatedAsyncioTestCase):
    """测试 WeChatBotAdapter._check_rate_limit：通过适配器代理的滑动窗口限流。"""

    async def test_no_limit_when_disabled(self):
        adapter = WeChatBotAdapter(_make_mock_cfg({"wechat_rate_limit": 0}))
        for _ in range(20):
            self.assertTrue(await adapter._check_rate_limit())

    async def test_acquire_within_limit(self):
        adapter = WeChatBotAdapter(_make_mock_cfg({"wechat_rate_limit": 5}))
        for _ in range(5):
            self.assertTrue(await adapter._check_rate_limit())

    async def test_rejects_when_exceeded(self):
        adapter = WeChatBotAdapter(_make_mock_cfg({"wechat_rate_limit": 3}))
        for _ in range(3):
            self.assertTrue(await adapter._check_rate_limit())
        self.assertFalse(await adapter._check_rate_limit())

    async def test_window_slides_after_60s(self):
        adapter = WeChatBotAdapter(_make_mock_cfg({"wechat_rate_limit": 3}))
        for _ in range(3):
            self.assertTrue(await adapter._check_rate_limit())
        adapter._rate_limiter.records[0] = time.time() - 61
        self.assertTrue(await adapter._check_rate_limit())

    async def test_independent_instances(self):
        adapter1 = WeChatBotAdapter(_make_mock_cfg({"wechat_rate_limit": 2}))
        adapter2 = WeChatBotAdapter(_make_mock_cfg({"wechat_rate_limit": 2}))
        self.assertTrue(await adapter1._check_rate_limit())
        self.assertTrue(await adapter1._check_rate_limit())
        self.assertFalse(await adapter1._check_rate_limit())
        self.assertTrue(await adapter2._check_rate_limit())


# =============================================================================
# 心跳保活测试
# =============================================================================


class TestHeartbeat(unittest.IsolatedAsyncioTestCase):
    """测试心跳保活模块。"""

    async def asyncSetUp(self):
        _wechat_heartbeat._last_active.clear()
        _wechat_heartbeat._no_reply_count.clear()
        _wechat_heartbeat._passive_users.clear()

    async def test_update_last_active(self):
        await _wechat_heartbeat.update_last_active("user_1")
        self.assertIn("user_1", _wechat_heartbeat._last_active)
        self.assertAlmostEqual(
            _wechat_heartbeat._last_active["user_1"], time.time(), delta=1)

    async def test_mark_no_reply_reaches_threshold(self):
        await _wechat_heartbeat.update_last_active("user_2")
        for _ in range(3):
            await _wechat_heartbeat.mark_no_reply("user_2", max_no_reply=3)
        self.assertTrue(_wechat_heartbeat.is_passive("user_2"))

    async def test_mark_no_reply_below_threshold(self):
        await _wechat_heartbeat.mark_no_reply("user_3", max_no_reply=3)
        self.assertFalse(_wechat_heartbeat.is_passive("user_3"))

    async def test_update_after_no_reply_resets_counter(self):
        await _wechat_heartbeat.mark_no_reply("user_4", max_no_reply=3)
        await _wechat_heartbeat.update_last_active("user_4")
        self.assertEqual(_wechat_heartbeat._no_reply_count.get("user_4", 0), 0)

    async def test_get_expired_users_recent(self):
        await _wechat_heartbeat.update_last_active("user_5")
        result = await _wechat_heartbeat.get_expired_users(
            max_no_reply=3, heartbeat_interval=3600,
        )
        self.assertEqual(result, [])

    async def test_get_expired_users_pure_query(self):
        """get_expired_users 是纯查询：不累加无回复计数，不改变被动状态。"""
        await _wechat_heartbeat.update_last_active("user_timeout")
        import time as _time
        _wechat_heartbeat._last_active["user_timeout"] = _time.time() - 7200
        result = await _wechat_heartbeat.get_expired_users(
            max_no_reply=3, heartbeat_interval=3600,
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0][0], "user_timeout")
        # 纯查询不应修改计数
        self.assertEqual(
            _wechat_heartbeat._no_reply_count.get("user_timeout", 0), 0)
        self.assertFalse(_wechat_heartbeat.is_passive("user_timeout"))

    async def test_get_expired_users_skips_passive(self):
        """被动模式用户不再被返回，等待 mark_no_reply/update_last_active 恢复。"""
        await _wechat_heartbeat.update_last_active("user_passive")
        import time as _time
        _wechat_heartbeat._last_active["user_passive"] = _time.time() - 7200
        for _ in range(3):
            await _wechat_heartbeat.mark_no_reply("user_passive", max_no_reply=3)
        self.assertTrue(_wechat_heartbeat.is_passive("user_passive"))
        result = await _wechat_heartbeat.get_expired_users(
            max_no_reply=3, heartbeat_interval=3600,
        )
        self.assertNotIn("user_passive", [uid for uid, _ in result])

    async def test_active_recovers_from_passive(self):
        """用户恢复活跃后应移出被动模式集合，重新获得保活。"""
        import time as _time
        await _wechat_heartbeat.update_last_active("user_recover")
        _wechat_heartbeat._last_active["user_recover"] = _time.time() - 7200
        for _ in range(3):
            await _wechat_heartbeat.mark_no_reply("user_recover", max_no_reply=3)
        self.assertTrue(_wechat_heartbeat.is_passive("user_recover"))
        await _wechat_heartbeat.update_last_active("user_recover")
        self.assertFalse(_wechat_heartbeat.is_passive("user_recover"))

    def test_is_passive_initially_false(self):
        self.assertFalse(_wechat_heartbeat.is_passive("nonexistent"))


# =============================================================================
# 模块完整性测试
# =============================================================================


class TestWechatModuleAvailability(unittest.TestCase):
    """验证适配器模块包含预期接口。"""

    def test_message_has_key_functions(self):
        for name in ("wechat_to_text", "_resolve_image_label",
                     "onebot_message_to_text"):
            self.assertTrue(
                hasattr(_wechat_message, name),
                f"message 模块缺少函数: {name}")

    def test_event_has_key_functions(self):
        for name in ("wechat_message_to_base_event", "set_bot_fake_qq",
                     "get_or_create_fake_qq", "get_wx_user_id"):
            self.assertTrue(
                hasattr(_wechat_event, name),
                f"event 模块缺少函数: {name}")

    def test_heartbeat_has_key_functions(self):
        for name in ("update_last_active", "mark_no_reply",
                     "is_passive", "get_expired_users"):
            self.assertTrue(
                hasattr(_wechat_heartbeat, name),
                f"heartbeat 模块缺少函数: {name}")


if __name__ == "__main__":
    unittest.main()
