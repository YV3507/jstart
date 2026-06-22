#!/usr/bin/env python3
# tests/pipeline/test_message_context.py
"""
测试消息处理上下文 (utils/context/message_context.py) 的关键方法。

配置依赖：
  MessageContext.__init__ 接受可选的 MessageContextConfig 参数，
  测试中直接构造 mock 配置实例注入。
"""
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from nonebot.adapters.onebot.v11 import Bot
from core.config_view import MessageContextConfig

_GROUP_ALLOWED_CFG = MessageContextConfig(
    allowed_group_ids={123456},
    allowed_friend_ids=set(),
    enable_keyword_trigger=True,
    keyword_list=["小叽"],
    keyword_match_mode="contain",
    keyword_at_priority=False,
)

_GROUP_DENIED_CFG = MessageContextConfig(
    allowed_group_ids={123456},
    allowed_friend_ids=set(),
    enable_keyword_trigger=False,
    keyword_list=[],
    keyword_match_mode="contain",
    keyword_at_priority=False,
)

_PRIVATE_CFG = MessageContextConfig(
    allowed_group_ids=set(),
    allowed_friend_ids={888888},
    enable_keyword_trigger=False,
    keyword_list=[],
    keyword_match_mode="contain",
    keyword_at_priority=False,
)

_PRIVATE_DENIED_CFG = MessageContextConfig(
    allowed_group_ids=set(),
    allowed_friend_ids={111222},
    enable_keyword_trigger=False,
    keyword_list=[],
    keyword_match_mode="contain",
    keyword_at_priority=False,
)


class TestMessageContextPermission(unittest.IsolatedAsyncioTestCase):

    def setUp(self):

        self.group_event = MagicMock()
        self.group_event.user_id = 555555
        self.group_event.group_id = 123456
        self.group_event.message_id = 123
        self.group_event.get_plaintext.return_value = "小叽 你好"
        self.group_event.is_tome.return_value = False
        self.group_event.sender = MagicMock(card="测试用户", nickname="测试")
        self.group_event.message = MagicMock()
        self.group_event.reply = None

        self.private_event = MagicMock()
        self.private_event.user_id = 888888
        self.private_event.message_id = 456
        self.private_event.get_plaintext.return_value = "私聊消息"
        self.private_event.sender = MagicMock(nickname="私聊用户")
        self.private_event.message = MagicMock()

        self.bot = MagicMock(spec=Bot)
        self.bot.self_id = "123456789"
        self.bot.get_login_info = AsyncMock(return_value={"nickname": "测试机器人"})

    async def test_check_permission_denied_not_in_whitelist(self):
        from pipeline.message_context import MessageContext
        self.group_event.group_id = 999999
        ctx = MessageContext(self.group_event, self.bot, cfg=_GROUP_DENIED_CFG)
        result = await ctx.check_permission()
        self.assertFalse(result)

    async def test_check_permission_private_allowed_friend(self):
        from pipeline.message_context import MessageContext
        ctx1 = MessageContext(self.private_event, self.bot, cfg=_PRIVATE_DENIED_CFG)
        self.assertFalse(await ctx1.check_permission())

        ctx2 = MessageContext(self.private_event, self.bot, cfg=_PRIVATE_CFG)
        self.assertTrue(await ctx2.check_permission())

    async def test_initialize_gets_bot_nickname(self):
        from pipeline.message_context import MessageContext
        ctx = MessageContext(self.group_event, self.bot, cfg=_GROUP_ALLOWED_CFG)
        await ctx.initialize()
        self.assertEqual(ctx.bot_nickname, "测试机器人")

    async def test_check_permission_group_keyword_trigger(self):
        from pipeline.steps.permission import _check_group_permission

        cfg = _GROUP_ALLOWED_CFG

        ctx = MagicMock()
        ctx._cfg = cfg
        ctx.group_id = 123456
        ctx.user_id = 555555
        ctx.raw_text = "小叽 你好"
        ctx.base_event = None
        ctx.event = MagicMock()
        ctx.event.is_tome.return_value = False
        ctx._is_protocol_mode = False

        result = await _check_group_permission(ctx)
        self.assertTrue(result)

    async def test_keyword_not_matched_returns_false(self):
        from pipeline.steps.permission import _check_group_permission

        cfg = _GROUP_ALLOWED_CFG

        ctx = MagicMock()
        ctx._cfg = cfg
        ctx.group_id = 123456
        ctx.user_id = 555555
        ctx.raw_text = "今天天气真好"
        ctx.base_event = None
        ctx.event = MagicMock()
        ctx.event.is_tome.return_value = False
        ctx._is_protocol_mode = False

        result = await _check_group_permission(ctx)
        self.assertFalse(result)

    async def test_keyword_contain_match(self):
        from pipeline.steps.permission import _check_group_permission

        cfg = MessageContextConfig(
            allowed_group_ids={123456},
            allowed_friend_ids=set(),
            enable_keyword_trigger=True,
            keyword_list=["Jia", "小叽"],
            keyword_match_mode="contain",
            keyword_at_priority=False,
        )

        ctx = MagicMock()
        ctx._cfg = cfg
        ctx.group_id = 123456
        ctx.user_id = 555555
        ctx.raw_text = "Jia 来看看这个"
        ctx.base_event = None
        ctx.event = MagicMock()
        ctx.event.is_tome.return_value = False
        ctx._is_protocol_mode = False

        result = await _check_group_permission(ctx)
        self.assertTrue(result)

    async def test_regex_keyword_match(self):
        from pipeline.steps.permission import _check_group_permission

        cfg = MessageContextConfig(
            allowed_group_ids={123456},
            allowed_friend_ids=set(),
            enable_keyword_trigger=True,
            keyword_list=[r"问.*题"],
            keyword_match_mode="regex",
            keyword_at_priority=False,
        )

        ctx = MagicMock()
        ctx._cfg = cfg
        ctx.group_id = 123456
        ctx.user_id = 555555
        ctx.raw_text = "问个问题"
        ctx.base_event = None
        ctx.event = MagicMock()
        ctx.event.is_tome.return_value = False
        ctx._is_protocol_mode = False

        result = await _check_group_permission(ctx)
        self.assertTrue(result)

    async def test_at_only_with_keyword_at_priority(self):
        from pipeline.steps.permission import _check_group_permission

        cfg = MessageContextConfig(
            allowed_group_ids={123456},
            allowed_friend_ids=set(),
            enable_keyword_trigger=True,
            keyword_at_priority=True,
            keyword_list=["Jia", "小叽"],
            keyword_match_mode="contain",
        )
        ctx = MagicMock()
        ctx._cfg = cfg
        ctx.group_id = 123456
        ctx.user_id = 555555
        ctx.raw_text = "hello"
        ctx.base_event = None
        ctx.event = MagicMock()
        ctx.event.is_tome.return_value = True
        ctx._is_protocol_mode = False

        result = await _check_group_permission(ctx)
        self.assertTrue(result)

    async def test_at_only_without_keyword_at_priority(self):
        from pipeline.steps.permission import _check_group_permission

        cfg = MessageContextConfig(
            allowed_group_ids={123456},
            allowed_friend_ids=set(),
            enable_keyword_trigger=True,
            keyword_at_priority=False,
            keyword_list=["Jia", "小叽"],
            keyword_match_mode="contain",
        )
        ctx = MagicMock()
        ctx._cfg = cfg
        ctx.group_id = 123456
        ctx.user_id = 555555
        ctx.raw_text = "hello"
        ctx.base_event = None
        ctx.event = MagicMock()
        ctx.event.is_tome.return_value = True
        ctx._is_protocol_mode = False

        result = await _check_group_permission(ctx)
        self.assertTrue(result)

    async def test_at_and_keyword_match_with_priority(self):
        from pipeline.steps.permission import _check_group_permission

        cfg = MessageContextConfig(
            allowed_group_ids={123456},
            allowed_friend_ids=set(),
            enable_keyword_trigger=True,
            keyword_at_priority=True,
            keyword_list=["Jia", "小叽"],
            keyword_match_mode="contain",
        )
        ctx = MagicMock()
        ctx._cfg = cfg
        ctx.group_id = 123456
        ctx.user_id = 555555
        ctx.raw_text = "小叽你好"
        ctx.base_event = None
        ctx.event = MagicMock()
        ctx.event.is_tome.return_value = True
        ctx._is_protocol_mode = False

        result = await _check_group_permission(ctx)
        self.assertTrue(result)

    async def test_protocol_mode_at_only_uses_is_mentioned(self):
        from pipeline.steps.permission import _check_group_permission
        from base.events import MessageEvent
        from base.message import IncomingMessage, IncomingSegment

        cfg = MessageContextConfig(
            allowed_group_ids={123456},
            allowed_friend_ids=set(),
            enable_keyword_trigger=True,
            keyword_at_priority=True,
            keyword_list=["Jia", "小叽"],
            keyword_match_mode="contain",
        )

        base_ev = MessageEvent(
            message_id="1001",
            user_id="555555",
            self_id="123456",
            is_group=True,
            group_id="88888",
            raw_text="hello",
            message=IncomingMessage(segments=[
                IncomingSegment(type="at", data={"qq": "123456"}),
                IncomingSegment(type="text", data={"text": "hello"}),
            ]),
        )

        ctx = MagicMock()
        ctx._cfg = cfg
        ctx.group_id = 123456
        ctx.user_id = 555555
        ctx.raw_text = "hello"
        ctx._is_protocol_mode = True
        ctx.base_event = base_ev
        ctx.event = MagicMock()
        ctx.event.is_tome.return_value = True

        result = await _check_group_permission(ctx)
        self.assertTrue(result)


if __name__ == "__main__":
    unittest.main()
