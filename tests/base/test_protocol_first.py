#!/usr/bin/env python3
# tests/base/test_protocol_first.py
"""
协议前置（Protocol-First）集成测试

验证协议无关的抽象层（base/）和 OneBot 适配器（adapters/onebot_v11/）
以及 MessageContext.from_base() 协议前置通路的正确性。
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, create_autospec, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestIncomingMessage(unittest.IsolatedAsyncioTestCase):
    """测试协议无关的入站消息模型"""

    def setUp(self):
        from base.message import IncomingMessage, IncomingSegment
        self.msg = IncomingMessage(segments=[
            IncomingSegment(type="text", data={"text": "Hello"}),
            IncomingSegment(type="image", data={"url": "http://example.com/img.png", "file": "abc.jpg"}),
            IncomingSegment(type="at", data={"qq": "123456"}),
            IncomingSegment(type="text", data={"text": " World"}),
        ])

    def test_get_plaintext(self):
        plain = self.msg.get_plaintext()
        self.assertEqual(plain, "Hello World")

    def test_get_images(self):
        images = self.msg.get_images()
        self.assertEqual(len(images), 1)
        self.assertEqual(images[0].type, "image")
        self.assertEqual(images[0].data["url"], "http://example.com/img.png")

    def test_get_at_targets(self):
        targets = self.msg.get_at_targets()
        self.assertEqual(targets, ["123456"])

    def test_empty_message(self):
        from base.message import IncomingMessage
        empty = IncomingMessage()
        self.assertEqual(empty.get_plaintext(), "")
        self.assertEqual(empty.get_images(), [])
        self.assertEqual(empty.get_at_targets(), [])


class TestOutgoingMessage(unittest.IsolatedAsyncioTestCase):
    """测试协议无关的出站消息模型"""

    def test_text_constructor(self):
        from base.message import OutgoingMessage
        msg = OutgoingMessage.text("Hello")
        self.assertEqual(len(msg.segments), 1)
        self.assertEqual(msg.segments[0].type, "text")
        self.assertEqual(msg.segments[0].data["text"], "Hello")

    def test_image_constructor(self):
        from base.message import OutgoingMessage
        msg = OutgoingMessage.image("/path/to/img.jpg")
        self.assertEqual(len(msg.segments), 1)
        self.assertEqual(msg.segments[0].type, "image")
        self.assertEqual(msg.segments[0].data["file"], "/path/to/img.jpg")

    def test_is_empty(self):
        from base.message import OutgoingMessage
        self.assertTrue(OutgoingMessage().is_empty())
        self.assertFalse(OutgoingMessage.text("Hi").is_empty())

    def test_total_text_length(self):
        from base.message import OutgoingMessage, OutgoingSegment
        msg = OutgoingMessage(segments=[
            OutgoingSegment.text("Hello"),
            OutgoingSegment.image("/img.jpg"),
            OutgoingSegment.text(" World"),
        ])
        self.assertEqual(msg.total_text_length(), 11)


class TestBaseMessageEvent(unittest.IsolatedAsyncioTestCase):
    """测试协议无关的事件模型"""

    def setUp(self):
        from base.events import MessageEvent
        from base.message import IncomingMessage, IncomingSegment
        self.event = MessageEvent(
            message_id="1001",
            user_id="555555",
            self_id="123456",
            is_group=True,
            group_id="99999",
            raw_text="@bot hello",
            user_name="TestUser",
            message=IncomingMessage(segments=[
                IncomingSegment(type="at", data={"qq": "123456"}),
                IncomingSegment(type="text", data={"text": " hello"}),
            ]),
        )

    def test_get_plaintext(self):
        self.assertEqual(self.event.get_plaintext(), "hello")

    def test_is_mentioned_at_self(self):
        self.assertTrue(self.event.is_mentioned())

    def test_is_mentioned_not_target(self):
        from base.events import MessageEvent
        from base.message import IncomingMessage, IncomingSegment
        ev = MessageEvent(
            message_id="1002",
            user_id="555555",
            self_id="123456",
            is_group=True,
            group_id="99999",
            raw_text="hello",
            message=IncomingMessage(segments=[
                IncomingSegment(type="text", data={"text": "hello"}),
            ]),
        )
        self.assertFalse(ev.is_mentioned())

    def test_private_event(self):
        from base.events import MessageEvent
        ev = MessageEvent(
            message_id="1003",
            user_id="777777",
            self_id="123456",
            is_group=False,
            message=MagicMock(),
        )
        self.assertFalse(ev.is_group)
        self.assertIsNone(ev.group_id)


class TestMessageContextDataFromBase(unittest.IsolatedAsyncioTestCase):
    """测试 MessageContextData.from_base() 工厂"""

    def setUp(self):
        from base.events import MessageEvent
        from base.message import IncomingMessage, IncomingSegment
        self.base_event = MessageEvent(
            message_id="2001",
            user_id="555555",
            self_id="123456",
            is_group=True,
            group_id="99999",
            raw_text="小叽 hello",
            user_name="测试用户",
            message=IncomingMessage(segments=[
                IncomingSegment(type="text", data={"text": "小叽 hello"}),
            ]),
        )
        self.mock_bot = MagicMock()
        self.mock_bot.self_id = "123456"

    def test_from_base_creates_correct_fields(self):
        from pipeline.message_context_data import MessageContextData
        data = MessageContextData.from_base(self.base_event, self.mock_bot)
        self.assertEqual(data.user_id, "qq:u:555555")
        self.assertEqual(data.is_group, True)
        self.assertEqual(data.group_id, "qq:g:99999")
        self.assertEqual(data.message_id, "2001")
        self.assertEqual(data.user_name, "测试用户")
        self.assertEqual(data.conversation_id, "group_qq:g:99999")
        self.assertEqual(data.raw_text, "小叽 hello")
        self.assertEqual(data.base_event, self.base_event)
        self.assertEqual(data.bot_adapter, self.mock_bot)

    def test_from_base_private(self):
        from base.events import MessageEvent
        from base.message import IncomingMessage
        from pipeline.message_context_data import MessageContextData
        private_event = MessageEvent(
            message_id="2002",
            user_id="777777",
            self_id="123456",
            is_group=False,
            raw_text="private msg",
            message=IncomingMessage(),
        )
        data = MessageContextData.from_base(private_event, self.mock_bot)
        self.assertEqual(data.is_group, False)
        self.assertIsNone(data.group_id)
        self.assertEqual(data.conversation_id, "private_qq:u:777777")

    def test_from_base_handles_string_user_id(self):
        from base.events import MessageEvent
        from base.message import IncomingMessage
        from pipeline.message_context_data import MessageContextData
        ev = MessageEvent(
            message_id="abc",
            user_id="user_abc",
            self_id="123456",
            is_group=False,
            message=IncomingMessage(),
        )
        data = MessageContextData.from_base(ev, self.mock_bot)
        self.assertEqual(data.user_id, "qq:u:user_abc")
        self.assertEqual(data.user_name, "qq:u:user_abc")


class TestOneBotAdapterMessageConversion(unittest.IsolatedAsyncioTestCase):
    """测试 OneBot 消息适配器的信号转换"""

    def setUp(self):
        import types as _t
        for _k in list(sys.modules.keys()):
            if _k.startswith("nonebot") and not isinstance(sys.modules[_k], _t.ModuleType):
                del sys.modules[_k]
        import importlib.util as _util
        self.has_nonebot = _util.find_spec("nonebot.adapters.onebot.v11") is not None

    def test_incoming_from_onebot(self):
        if not self.has_nonebot:
            self.skipTest("nonebot not available")
        from nonebot.adapters.onebot.v11 import Message as OBMessage
        from nonebot.adapters.onebot.v11 import MessageSegment as OBSegment

        from adapters.onebot_v11.message import incoming_from_onebot

        ob_msg = OBMessage([
            OBSegment.text("Hello"),
            OBSegment.image("http://img.url"),
            OBSegment.at(123456),
        ])
        result = incoming_from_onebot(ob_msg)

        self.assertEqual(len(result.segments), 3)
        self.assertEqual(result.segments[0].type, "text")
        self.assertEqual(result.segments[0].data["text"], "Hello")
        self.assertEqual(result.segments[1].type, "image")
        self.assertEqual(result.segments[2].type, "at")
        self.assertEqual(result.get_plaintext(), "Hello")

    def test_outgoing_to_onebot(self):
        if not self.has_nonebot:
            self.skipTest("nonebot not available")
        from adapters.onebot_v11.message import outgoing_to_onebot
        from base.message import OutgoingMessage, OutgoingSegment

        msg = OutgoingMessage(segments=[
            OutgoingSegment.text("Hi"),
            OutgoingSegment.image("/img.jpg"),
        ])
        result = outgoing_to_onebot(msg)

        self.assertIsInstance(result, (list, bytes))
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0].type, "text")
        self.assertEqual(result[0].data["text"], "Hi")
        self.assertEqual(result[1].type, "image")
        self.assertEqual(result[1].data["file"], "/img.jpg")


class TestOneBotAdapterEventConversion(unittest.IsolatedAsyncioTestCase):
    """测试 OneBot 事件适配器"""

    def setUp(self):
        import types as _t
        for _k in list(sys.modules.keys()):
            if _k.startswith("nonebot") and not isinstance(sys.modules[_k], _t.ModuleType):
                del sys.modules[_k]
        import importlib.util as _util
        self.has_nonebot = _util.find_spec("nonebot.adapters.onebot.v11") is not None

    def test_message_event_conversion_fails_without_nonebot_model(self):
        if not self.has_nonebot:
            self.skipTest("nonebot not available")
        from nonebot.adapters.onebot.v11 import (
            GroupMessageEvent,
            Message,
        )

        from adapters.onebot_v11.event import message_event_from_onebot

        mock_event = create_autospec(GroupMessageEvent, instance=True)
        mock_event.user_id = 555555
        mock_event.group_id = 99999
        mock_event.message_id = 3001
        mock_event.get_plaintext.return_value = "test"
        mock_event.sender = MagicMock(card="用户A", nickname="用户A")
        mock_event.message = MagicMock()
        mock_event.get_message.return_value = Message("test")

        result = message_event_from_onebot(mock_event, "123456")

        self.assertEqual(result.user_id, "qq:u:555555")
        self.assertEqual(result.self_id, "qq:u:123456")
        self.assertEqual(result.raw_text, "test")
        self.assertEqual(result.user_name, "用户A")


class TestMessageContextFromBase(unittest.IsolatedAsyncioTestCase):
    """测试 MessageContext.from_base() 协议前置通路"""

    def setUp(self):
        from base.events import MessageEvent
        from base.message import IncomingMessage, IncomingSegment
        from core.config_view import MessageContextConfig

        self.base_event = MessageEvent(
            message_id="4001",
            user_id="555555",
            self_id="123456",
            is_group=True,
            group_id="99999",
            raw_text="@bot hello",
            user_name="TestUser",
            message=IncomingMessage(segments=[
                IncomingSegment(type="at", data={"qq": "123456"}),
                IncomingSegment(type="text", data={"text": " hello"}),
            ]),
        )

        self.mock_bot = MagicMock()
        self.mock_bot.self_id = "123456"
        self.mock_bot.get_self_info = AsyncMock(return_value=MagicMock(
            user_id="123456", nickname="测试机器人"
        ))

        self.cfg = MessageContextConfig(
            allowed_group_ids={99999},
            allowed_friend_ids=set(),
            enable_keyword_trigger=False,
            keyword_list=[],
            keyword_match_mode="contain",
            keyword_at_priority=False,
            enable_long_term_memory=False,
            enable_reply_context=False,
            enable_forward_context=False,
        )

    def test_from_base_creates_context(self):
        from pipeline.message_context import MessageContext
        ctx = MessageContext.from_base(self.base_event, self.mock_bot, cfg=self.cfg)
        self.assertIsNotNone(ctx)
        self.assertEqual(ctx.user_id, "qq:u:555555")
        self.assertEqual(ctx.is_group, True)
        self.assertEqual(ctx.group_id, "qq:g:99999")
        self.assertEqual(ctx.base_bot, self.mock_bot)
        self.assertEqual(ctx.base_event, self.base_event)

    async def test_initialize_protocol_mode(self):
        from pipeline.message_context import MessageContext
        ctx = MessageContext.from_base(self.base_event, self.mock_bot, cfg=self.cfg)
        result = await ctx.initialize()
        self.assertTrue(result)
        self.assertEqual(ctx.bot_nickname, "测试机器人")

    async def test_initialize_fallback_nickname(self):
        from pipeline.message_context import MessageContext
        mock_bot = MagicMock()
        mock_bot.self_id = "123456"
        mock_bot.get_self_info = AsyncMock(side_effect=Exception("API error"))

        ctx = MessageContext.from_base(self.base_event, mock_bot, cfg=self.cfg)
        await ctx.initialize()
        self.assertEqual(ctx.bot_nickname, "Bot")

    async def test_check_permission_group_allowed(self):
        from pipeline.message_context import MessageContext
        ctx = MessageContext.from_base(self.base_event, self.mock_bot, cfg=self.cfg)
        await ctx.initialize()
        result = await ctx.check_permission()
        self.assertTrue(result)

    async def test_check_permission_group_denied(self):
        from core.config_view import MessageContextConfig
        from pipeline.message_context import MessageContext
        denied_cfg = MessageContextConfig(
            allowed_group_ids={88888},
            allowed_friend_ids=set(),
            enable_keyword_trigger=False,
            keyword_list=[],
            keyword_match_mode="contain",
            keyword_at_priority=False,
        )
        ctx = MessageContext.from_base(self.base_event, self.mock_bot, cfg=denied_cfg)
        await ctx.initialize()
        result = await ctx.check_permission()
        self.assertFalse(result)

    async def test_check_permission_private(self):
        from base.events import MessageEvent
        from base.message import IncomingMessage
        from core.config_view import MessageContextConfig
        from pipeline.message_context import MessageContext

        private_event = MessageEvent(
            message_id="4002",
            user_id="777777",
            self_id="123456",
            is_group=False,
            raw_text="private msg",
            message=IncomingMessage(),
        )
        allowed_cfg = MessageContextConfig(
            allowed_group_ids=set(),
            allowed_friend_ids={777777},
            enable_keyword_trigger=False,
            keyword_list=[],
            keyword_match_mode="contain",
            keyword_at_priority=False,
        )
        ctx = MessageContext.from_base(private_event, self.mock_bot, cfg=allowed_cfg)
        await ctx.initialize()
        result = await ctx.check_permission()
        self.assertTrue(result)

    async def test_check_permission_private_denied(self):
        from base.events import MessageEvent
        from base.message import IncomingMessage
        from core.config_view import MessageContextConfig
        from pipeline.message_context import MessageContext

        private_event = MessageEvent(
            message_id="4003",
            user_id="777777",
            self_id="123456",
            is_group=False,
            raw_text="private msg",
            message=IncomingMessage(),
        )
        denied_cfg = MessageContextConfig(
            allowed_group_ids=set(),
            allowed_friend_ids={888888},
            enable_keyword_trigger=False,
            keyword_list=[],
            keyword_match_mode="contain",
            keyword_at_priority=False,
        )
        ctx = MessageContext.from_base(private_event, self.mock_bot, cfg=denied_cfg)
        await ctx.initialize()
        result = await ctx.check_permission()
        self.assertFalse(result)

    async def test_wait_rate_limit_blocks_until_capacity(self):
        from pipeline.message_context import MessageContext

        ctx = MessageContext.from_base(self.base_event, self.mock_bot, cfg=self.cfg)
        await ctx.initialize()
        with patch(
            "pipeline.message_context.wait_for_capacity",
            new=AsyncMock(),
        ) as mock_wait:
            self.assertIsNone(await ctx.wait_rate_limit())
        mock_wait.assert_awaited_once_with("qq:u:555555")

    async def test_extract_images_no_images(self):
        from pipeline.message_context import MessageContext
        ctx = MessageContext.from_base(self.base_event, self.mock_bot, cfg=self.cfg)
        await ctx.initialize()
        await ctx.extract_images()
        self.assertEqual(len(ctx.images_data), 0)

    async def test_build_final_text_group(self):
        from pipeline.message_context import MessageContext
        ctx = MessageContext.from_base(self.base_event, self.mock_bot, cfg=self.cfg)
        await ctx.initialize()
        await ctx.build_final_text()
        self.assertIn("hello", ctx.final_text)
        self.assertIn("TestUser", ctx.final_text)

    async def test_send_reply_protocol_mode(self):
        from pipeline.message_context import MessageContext
        mock_send_func = AsyncMock()
        ctx = MessageContext.from_base(self.base_event, self.mock_bot, cfg=self.cfg)
        await ctx.initialize()
        ctx.bot_nickname = "测试机器人"
        await ctx.send_reply("测试回复", mock_send_func, current_active=1)
        self.mock_bot.send_message.assert_called()

    async def test_full_pipeline_flow(self):

        from base.events import MessageEvent
        from base.message import IncomingMessage, IncomingSegment
        from core.config_view import MessageContextConfig
        from pipeline.message_context import MessageContext
        sent_messages = []

        async def fake_send_text(msg):
            sent_messages.append(msg)

        cfg = MessageContextConfig(
            allowed_group_ids={99999},
            allowed_friend_ids=set(),
            enable_keyword_trigger=False,
            keyword_list=[],
            keyword_match_mode="contain",
            keyword_at_priority=False,
            enable_long_term_memory=False,
            enable_reply_context=False,
            enable_forward_context=False,
            enable_vision=False,
        )

        event = MessageEvent(
            message_id="5001",
            user_id="555555",
            self_id="123456",
            is_group=True,
            group_id="99999",
            raw_text="@小叽 你好",
            user_name="用户A",
            message=IncomingMessage(segments=[
                IncomingSegment(type="at", data={"qq": "123456"}),
                IncomingSegment(type="text", data={"text": " 你好"}),
            ]),
        )

        mock_bot = MagicMock()
        mock_bot.self_id = "123456"
        mock_bot.get_self_info = AsyncMock(return_value=MagicMock(
            user_id="123456", nickname="小叽"
        ))

        ctx = MessageContext.from_base(event, mock_bot, cfg=cfg)
        init_ok = await ctx.initialize()
        self.assertTrue(init_ok)
        self.assertEqual(ctx.bot_nickname, "小叽")

        perm_ok = await ctx.check_permission()
        self.assertTrue(perm_ok)

        with patch("pipeline.message_context.wait_for_capacity", new=AsyncMock()):
            await ctx.wait_rate_limit()

        await ctx.extract_images()
        self.assertEqual(len(ctx.images_data), 0)

        await ctx.process_images()
        self.assertEqual(ctx.ocr_text, "")

        await ctx.build_final_text()
        self.assertIn("你好", ctx.final_text)


class TestMessageContextDataFromBaseWithOriginalEvent(unittest.IsolatedAsyncioTestCase):
    """测试 MessageContextData.from_base() 传递 original_event/original_bot 参数"""

    def setUp(self):
        from base.events import MessageEvent
        from base.message import IncomingMessage, IncomingSegment
        self.base_event = MessageEvent(
            message_id="7001",
            user_id="555555",
            self_id="123456",
            is_group=True,
            group_id="99999",
            raw_text="测试",
            user_name="TestUser",
            message=IncomingMessage(segments=[
                IncomingSegment(type="text", data={"text": "测试"}),
            ]),
        )
        self.mock_bot = MagicMock()
        self.mock_bot.self_id = "123456"

    def test_original_event_and_bot_stored(self):
        """验证 original_event 和 original_bot 被正确存储"""
        from pipeline.message_context_data import MessageContextData

        mock_orig_event = MagicMock()
        mock_orig_bot = MagicMock()

        data = MessageContextData.from_base(
            self.base_event, self.mock_bot,
            original_event=mock_orig_event, original_bot=mock_orig_bot,
        )

        self.assertIs(data.original_event, mock_orig_event)
        self.assertIs(data.original_bot, mock_orig_bot)

    def test_original_event_defaults_to_none(self):
        """验证不传递 original_event/original_bot 时默认值为 None"""
        from pipeline.message_context_data import MessageContextData

        data = MessageContextData.from_base(self.base_event, self.mock_bot)

        self.assertIsNone(data.original_event)
        self.assertIsNone(data.original_bot)

    def test_original_event_none_explicit(self):
        """验证显式传递 None 也能正确存储"""
        from pipeline.message_context_data import MessageContextData

        data = MessageContextData.from_base(
            self.base_event, self.mock_bot,
            original_event=None, original_bot=None,
        )

        self.assertIsNone(data.original_event)
        self.assertIsNone(data.original_bot)


class TestMessageContextProtocolModeReplyParsing(unittest.IsolatedAsyncioTestCase):
    """测试协议模式下 initialize() 使用 original_event/original_bot 解析引用消息"""

    def setUp(self):
        from base.events import MessageEvent as BaseMessageEvent
        from base.message import IncomingMessage, IncomingSegment
        from core.config_view import MessageContextConfig

        # 清理 parser 缓存，防止测试间互相污染
        from pipeline.parser import _get_parsed_cache
        _get_parsed_cache().clear()

        self.base_event = BaseMessageEvent(
            message_id="8001",
            user_id="555555",
            self_id="123456",
            is_group=True,
            group_id="99999",
            raw_text="你好",
            user_name="TestUser",
            message=IncomingMessage(segments=[
                IncomingSegment(type="text", data={"text": "你好"}),
            ]),
        )

        self.mock_protocol_bot = MagicMock()
        self.mock_protocol_bot.self_id = "123456"
        self.mock_protocol_bot.get_self_info = AsyncMock(return_value=MagicMock(
            user_id="123456", nickname="测试机器人"
        ))

        self.cfg = MessageContextConfig(
            allowed_group_ids={99999},
            allowed_friend_ids=set(),
            enable_keyword_trigger=False,
            keyword_list=[],
            keyword_match_mode="contain",
            keyword_at_priority=False,
            enable_long_term_memory=False,
            enable_reply_context=True,
            enable_forward_context=False,
        )

    async def test_initialize_parses_reply_with_original_event(self):
        """验证提供 original_event/original_bot 时正确解析引用消息（实际调用 parser）"""
        from unittest.mock import PropertyMock

        from pipeline.message_context import MessageContext

        mock_onebot_event = MagicMock()
        mock_onebot_event.user_id = 555555
        mock_onebot_event.group_id = 99999
        mock_onebot_event.message_id = 1000
        mock_onebot_event.get_plaintext.return_value = "你好"
        type(mock_onebot_event).reply = PropertyMock(return_value=MagicMock(message_id=2000))
        reply_seg = MagicMock()
        reply_seg.type = "reply"
        reply_seg.data = {"id": "2000"}
        text_seg = MagicMock()
        text_seg.type = "text"
        text_seg.data = {"text": "你好"}
        mock_onebot_event.message = [reply_seg, text_seg]

        # 在 protocol bot 上设置 call_api mock，让 parser 能通过 call_api 调用 get_msg
        self.mock_protocol_bot.call_api = AsyncMock(return_value={
            "message": [],
            "raw_message": "今天天气真好",
        })

        ctx = MessageContext.from_base(
            self.base_event, self.mock_protocol_bot, cfg=self.cfg,
            original_event=mock_onebot_event, original_bot=MagicMock(),
        )

        raw_text_before = ctx.raw_text
        await ctx.initialize()
        # ⚡ 延迟 await 后台引用解析，确保 user_text 已更新
        await ctx.ensure_enhanced_message()

        # user_text 应包含被引用的消息内容
        self.assertNotEqual(ctx.user_text, raw_text_before,
                            "引用解析后 user_text 应与 raw_text 不同")
        self.assertIn("今天天气真好", ctx.user_text,
                      "解析后的 user_text 应包含被引用消息的内容")
        self.assertIn("你好", ctx.user_text,
                      "解析后的 user_text 应包含当前消息的文本")

    async def test_initialize_skips_parsing_without_original_event(self):
        """验证不提供 original_event/original_bot 时跳过引用解析"""
        from pipeline.message_context import MessageContext

        ctx = MessageContext.from_base(
            self.base_event, self.mock_protocol_bot, cfg=self.cfg,
            original_event=None, original_bot=None,
        )

        raw_text_before = ctx.raw_text
        await ctx.initialize()

        # user_text 应保持为 raw_text（未触发引用解析）
        self.assertEqual(ctx.user_text, raw_text_before)

    async def test_initialize_skips_parsing_when_disabled_in_config(self):
        """验证 enable_reply_context=False 时即使提供了 original_event 也不解析"""
        from unittest.mock import PropertyMock

        from core.config_view import MessageContextConfig
        from pipeline.message_context import MessageContext

        cfg_disabled = MessageContextConfig(
            allowed_group_ids={99999},
            allowed_friend_ids=set(),
            enable_keyword_trigger=False,
            keyword_list=[],
            keyword_match_mode="contain",
            keyword_at_priority=False,
            enable_long_term_memory=False,
            enable_reply_context=False,  # <-- 禁用引用解析
            enable_forward_context=False,
        )

        mock_onebot_event = MagicMock()
        mock_onebot_event.user_id = 555555
        mock_onebot_event.group_id = 99999
        mock_onebot_event.message_id = 1000
        type(mock_onebot_event).reply = PropertyMock(return_value=MagicMock(message_id=2000))
        mock_onebot_event.message = []
        mock_onebot_event.get_plaintext.return_value = "你好"

        ctx = MessageContext.from_base(
            self.base_event, self.mock_protocol_bot, cfg=cfg_disabled,
            original_event=mock_onebot_event, original_bot=MagicMock(),
        )

        raw_text_before = ctx.raw_text
        await ctx.initialize()

        # 禁用引用解析后，user_text 应保持为 raw_text
        self.assertEqual(ctx.user_text, raw_text_before)

    async def test_initialize_graceful_degradation_on_parse_error(self):
        """验证引用解析异常时优雅降级，不抛出异常"""
        from unittest.mock import PropertyMock

        from pipeline.message_context import MessageContext

        # protocol bot 的 call_api 抛出异常
        self.mock_protocol_bot.call_api = AsyncMock(side_effect=Exception("API不可用"))

        mock_onebot_event = MagicMock()
        mock_onebot_event.user_id = 555555
        mock_onebot_event.group_id = 99999
        mock_onebot_event.message_id = 1000
        mock_onebot_event.get_plaintext.return_value = "你好"
        type(mock_onebot_event).reply = PropertyMock(return_value=MagicMock(message_id=2000))

        reply_seg = MagicMock()
        reply_seg.type = "reply"
        reply_seg.data = {"id": "2000"}
        text_seg = MagicMock()
        text_seg.type = "text"
        text_seg.data = {"text": "你好"}
        mock_onebot_event.message = [reply_seg, text_seg]

        ctx = MessageContext.from_base(
            self.base_event, self.mock_protocol_bot, cfg=self.cfg,
            original_event=mock_onebot_event, original_bot=MagicMock(),
        )

        # 不应抛出异常，initialize 应始终返回 True
        result = await ctx.initialize()
        self.assertTrue(result)
        # ⚡ 延迟 await 后台引用解析，确保 user_text 已更新
        await ctx.ensure_enhanced_message()
        # 异常时 user_text 包含当前消息 + 引用解析失败的标记（而非抛出异常）
        self.assertIn("你好", ctx.user_text, "当前消息文本应保留")
        self.assertIn("获取消息内容时出错", ctx.user_text, "引用解析失败应有错误提示")

    async def test_initialize_parses_forward_with_original_event(self):
        """验证提供 original_event/original_bot 且启用转发解析时正确解析转发消息（实际调用 parser）"""
        from core.config_view import MessageContextConfig
        from pipeline.message_context import MessageContext

        cfg_forward = MessageContextConfig(
            allowed_group_ids={99999},
            allowed_friend_ids=set(),
            enable_keyword_trigger=False,
            keyword_list=[],
            keyword_match_mode="contain",
            keyword_at_priority=False,
            enable_long_term_memory=False,
            enable_reply_context=False,
            enable_forward_context=True,
        )

        mock_onebot_event = MagicMock()
        mock_onebot_event.user_id = 555555
        mock_onebot_event.group_id = 99999
        mock_onebot_event.message_id = 1001
        mock_onebot_event.get_plaintext.return_value = ""
        mock_onebot_event.reply = None
        forward_seg = MagicMock()
        forward_seg.type = "forward"
        forward_seg.data = {"id": "3000"}
        text_seg = MagicMock()
        text_seg.type = "text"
        text_seg.data = {"text": "看这个"}
        mock_onebot_event.message = [forward_seg, text_seg]

        # 在 protocol bot 上设置 call_api mock，让 parser 能通过 call_api 调用 get_forward_msg
        self.mock_protocol_bot.call_api = AsyncMock(return_value={
            "messages": [
                # content 使用 dict 格式以避免依赖 nonebot Message 类型
                {"content": {"text": "这是转发的消息内容"}},
            ],
        })

        ctx = MessageContext.from_base(
            self.base_event, self.mock_protocol_bot, cfg=cfg_forward,
            original_event=mock_onebot_event, original_bot=MagicMock(),
        )

        raw_text_before = ctx.raw_text
        await ctx.initialize()
        # ⚡ 延迟 await 后台转发解析，确保 user_text 已更新
        await ctx.ensure_enhanced_message()

        # user_text 应包含转发的消息内容
        self.assertNotEqual(ctx.user_text, raw_text_before,
                            "转发解析后 user_text 应与 raw_text 不同")
        self.assertIn("转发", ctx.user_text,
                      "解析后的 user_text 应包含转发消息的标记")
        self.assertIn("这是转发的消息内容", ctx.user_text,
                      "解析后的 user_text 应包含转发内容文本")

    async def test_from_base_passes_original_objects_to_data(self):
        """验证 from_base() 将 original_event/original_bot 传递到 MessageContextData"""
        from pipeline.message_context import MessageContext

        mock_orig_event = MagicMock()
        mock_orig_bot = MagicMock()

        ctx = MessageContext.from_base(
            self.base_event, self.mock_protocol_bot, cfg=self.cfg,
            original_event=mock_orig_event, original_bot=mock_orig_bot,
        )

        self.assertIs(ctx.data.original_event, mock_orig_event)
        self.assertIs(ctx.data.original_bot, mock_orig_bot)


if __name__ == "__main__":
    unittest.main()
