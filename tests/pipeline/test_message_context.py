#!/usr/bin/env python3
# tests/pipeline/test_message_context.py
"""
测试消息处理上下文 (utils/context/message_context.py) 的关键方法。

配置依赖：
  MessageContext.from_base 接受可选的 MessageContextConfig 参数，
  测试中直接构造 mock 配置实例注入。
"""
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock
from pathlib import Path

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

    async def test_check_permission_group_keyword_trigger(self):
        from pipeline.steps.permission import _check_group_permission

        cfg = _GROUP_ALLOWED_CFG

        ctx = MagicMock()
        ctx._cfg = cfg
        ctx.group_id = 123456
        ctx.user_id = 555555
        ctx.raw_text = "小叽 你好"
        ctx.base_event = MagicMock()
        ctx.base_event.is_mentioned.return_value = False
        ctx.base_event.extra = {}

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
        ctx.base_event = MagicMock()
        ctx.base_event.is_mentioned.return_value = False
        ctx.base_event.extra = {}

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
        ctx.base_event = MagicMock()
        ctx.base_event.is_mentioned.return_value = False
        ctx.base_event.extra = {}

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
        ctx.base_event = MagicMock()
        ctx.base_event.is_mentioned.return_value = False
        ctx.base_event.extra = {}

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
        ctx.base_event = MagicMock()
        ctx.base_event.is_mentioned.return_value = True
        ctx.base_event.extra = {}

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
        ctx.base_event = MagicMock()
        ctx.base_event.is_mentioned.return_value = True
        ctx.base_event.extra = {}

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
        ctx.base_event = MagicMock()
        ctx.base_event.is_mentioned.return_value = True
        ctx.base_event.extra = {}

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
        ctx.base_event = base_ev

        result = await _check_group_permission(ctx)
        self.assertTrue(result)


if __name__ == "__main__":
    unittest.main()
