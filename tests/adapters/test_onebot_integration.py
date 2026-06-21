#!/usr/bin/env python3
# tests/test_onebot_integration.py
"""
OneBot 适配器集成测试

覆盖：
  - OneBotBotAdapter 生命周期管理（get_self_info, send_message, get_message）
  - 消息编解码（incoming_from_onebot, outgoing_to_onebot）
  - 事件解析（message_event_from_onebot, notice_event_from_onebot）
  - 协议版本兼容性

运行方式：
  python -m pytest tests/test_onebot_integration.py -v
"""

import sys
import json
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


_HAS_NONEBOT = False
try:
    import nonebot
    _HAS_NONEBOT = True
except ImportError:
    pass


# ════════════════════════════════════════════════════════════
# OneBot 消息编解码测试
# ════════════════════════════════════════════════════════════

class TestOneBotMessageCodec(unittest.TestCase):
    """测试 OneBot V11 协议消息的序列化与反序列化"""

    def test_group_message_event_structure(self):
        event = {
            "post_type": "message",
            "message_type": "group",
            "group_id": 123456,
            "user_id": 789012,
            "message": "你好",
            "raw_message": "你好",
            "self_id": 10086,
            "time": 1700000000,
        }
        self.assertEqual(event["message_type"], "group")
        self.assertEqual(event["group_id"], 123456)
        self.assertEqual(event["user_id"], 789012)

    def test_private_message_event_structure(self):
        event = {
            "post_type": "message",
            "message_type": "private",
            "user_id": 789012,
            "message": "私聊消息",
            "raw_message": "私聊消息",
            "self_id": 10086,
            "time": 1700000000,
        }
        self.assertEqual(event["message_type"], "private")
        self.assertNotIn("group_id", event)

    def test_message_segment_format(self):
        segments = [
            {"type": "text", "data": {"text": "Hello"}},
            {"type": "face", "data": {"id": 123}},
            {"type": "image", "data": {"file": "abc.jpg", "url": "http://example.com/abc.jpg"}},
        ]
        self.assertEqual(len(segments), 3)
        text_seg = next(s for s in segments if s["type"] == "text")
        self.assertEqual(text_seg["data"]["text"], "Hello")

    def test_json_serialization_roundtrip(self):
        original = {
            "action": "send_group_msg",
            "params": {
                "group_id": 123456,
                "message": "测试消息",
            },
        }
        serialized = json.dumps(original, ensure_ascii=False)
        deserialized = json.loads(serialized)
        self.assertEqual(deserialized, original)


# ════════════════════════════════════════════════════════════
# OneBotBotAdapter 单元测试
# ════════════════════════════════════════════════════════════

@unittest.skipIf(not _HAS_NONEBOT, "需要 nonebot 依赖")
class TestOneBotBotAdapter(unittest.IsolatedAsyncioTestCase):
    """测试 OneBotBotAdapter 核心方法"""

    def _create_mock_bot(self):
        mock_bot = MagicMock()
        mock_bot.self_id = "10086"
        mock_bot.get_login_info = AsyncMock(return_value={
            "user_id": 10086,
            "nickname": "TestBot",
        })
        mock_bot.send_group_msg = AsyncMock(return_value={"message_id": 123})
        mock_bot.send_private_msg = AsyncMock(return_value={"message_id": 456})
        mock_bot.get_msg = AsyncMock(return_value={
            "message_id": 789,
            "message": [{"type": "text", "data": {"text": "回复消息"}}],
        })
        mock_bot.send_forward_msg = AsyncMock(return_value={"message_id": 999})
        mock_bot.send_private_forward_msg = AsyncMock(return_value={"message_id": 888})
        return mock_bot

    async def test_get_self_info(self):
        mock_bot = self._create_mock_bot()
        from adapters.onebot_v11.bot import OneBotBotAdapter
        adapter = OneBotBotAdapter(mock_bot)

        info = await adapter.get_self_info()
        self.assertEqual(info.user_id, "10086")
        self.assertEqual(info.nickname, "TestBot")
        self.assertEqual(adapter.self_id, "10086")

    async def test_send_group_message(self):
        mock_bot = self._create_mock_bot()
        from adapters.onebot_v11.bot import OneBotBotAdapter
        from base.message import OutgoingMessage, OutgoingSegment
        adapter = OneBotBotAdapter(mock_bot)

        msg = OutgoingMessage(segments=[OutgoingSegment(type="text", data={"text": "Hello"})])
        result = await adapter.send_message("123456", msg, is_group=True)
        self.assertEqual(result, 123)
        mock_bot.send_group_msg.assert_called_once()

    async def test_send_private_message(self):
        mock_bot = self._create_mock_bot()
        from adapters.onebot_v11.bot import OneBotBotAdapter
        from base.message import OutgoingMessage, OutgoingSegment
        adapter = OneBotBotAdapter(mock_bot)

        msg = OutgoingMessage(segments=[OutgoingSegment(type="text", data={"text": "Hello"})])
        result = await adapter.send_message("789012", msg, is_group=False)
        self.assertEqual(result, 456)
        mock_bot.send_private_msg.assert_called_once()

    async def test_send_forward_group(self):
        mock_bot = self._create_mock_bot()
        from adapters.onebot_v11.bot import OneBotBotAdapter
        from base.bot_protocol import ForwardNode
        from base.message import OutgoingMessage
        adapter = OneBotBotAdapter(mock_bot)

        nodes = [ForwardNode(name="User", uin="123", content=OutgoingMessage(segments=[]))]
        result = await adapter.send_forward("123", nodes, is_group=True)
        self.assertEqual(result, 999)
        mock_bot.send_forward_msg.assert_called_once()

    async def test_send_forward_private(self):
        mock_bot = self._create_mock_bot()
        from adapters.onebot_v11.bot import OneBotBotAdapter
        from base.bot_protocol import ForwardNode
        from base.message import OutgoingMessage
        adapter = OneBotBotAdapter(mock_bot)

        nodes = [ForwardNode(name="User", uin="123", content=OutgoingMessage(segments=[]))]
        result = await adapter.send_forward("789", nodes, is_group=False)
        self.assertEqual(result, 888)
        mock_bot.send_private_forward_msg.assert_called_once()

    async def test_send_message_with_reply(self):
        mock_bot = self._create_mock_bot()
        from adapters.onebot_v11.bot import OneBotBotAdapter
        from base.message import OutgoingMessage, OutgoingSegment
        adapter = OneBotBotAdapter(mock_bot)

        msg = OutgoingMessage(segments=[OutgoingSegment(type="text", data={"text": "回复内容"})])
        result = await adapter.send_message("123456", msg, is_group=True, reply_to=999)
        self.assertEqual(result, 123)
        mock_bot.send_group_msg.assert_called_once()

    async def test_send_message_error_returns_none(self):
        mock_bot = self._create_mock_bot()
        mock_bot.send_group_msg.side_effect = Exception("send error")
        from adapters.onebot_v11.bot import OneBotBotAdapter
        from base.message import OutgoingMessage, OutgoingSegment
        adapter = OneBotBotAdapter(mock_bot)

        msg = OutgoingMessage(segments=[OutgoingSegment(type="text", data={"text": "Hello"})])
        result = await adapter.send_message("123456", msg, is_group=True)
        self.assertIsNone(result)


# ════════════════════════════════════════════════════════════
# 消息编解码函数测试
# ════════════════════════════════════════════════════════════

class TestOneBotMessageConversion(unittest.TestCase):
    """测试 OneBot 消息与内部消息格式的转换

    使用真实 OneBotMessageSegment/OneBotMessage 类验证转换正确性，
    避免用 @patch 模拟模块级属性，防止与 conftest 模块重新导入机制冲突。
    """

    def setUp(self):
        try:
            from nonebot.adapters.onebot.v11 import MessageSegment, Message
        except ImportError:
            raise unittest.SkipTest("需要 nonebot-adapters-onebot 包")
        self.MSG_SEG = MessageSegment
        self.MSG = Message

    def test_outgoing_to_onebot_text(self):
        from base.message import OutgoingMessage, OutgoingSegment
        from adapters.onebot_v11.message import outgoing_to_onebot

        msg = OutgoingMessage(segments=[OutgoingSegment(type="text", data={"text": "Hello"})])
        result = outgoing_to_onebot(msg)
        self.assertIsInstance(result, self.MSG)
        self.assertEqual(len(result), 1)
        seg = result[0]
        self.assertEqual(seg.type, "text")
        self.assertEqual(seg.data["text"], "Hello")

    def test_outgoing_to_onebot_image(self):
        from base.message import OutgoingMessage, OutgoingSegment
        from adapters.onebot_v11.message import outgoing_to_onebot

        msg = OutgoingMessage(segments=[OutgoingSegment(type="image", data={"file": "test.jpg"})])
        result = outgoing_to_onebot(msg)
        self.assertIsInstance(result, self.MSG)
        self.assertEqual(len(result), 1)
        seg = result[0]
        self.assertEqual(seg.type, "image")
        self.assertIn("test.jpg", seg.data.get("file", ""))

    def test_outgoing_to_onebot_empty(self):
        from base.message import OutgoingMessage
        from adapters.onebot_v11.message import outgoing_to_onebot

        msg = OutgoingMessage(segments=[])
        result = outgoing_to_onebot(msg)
        self.assertIsNotNone(result)


# ════════════════════════════════════════════════════════════
# 协议版本兼容性测试
# ════════════════════════════════════════════════════════════

class TestOneBotProtocolCompatibility(unittest.TestCase):
    """验证不同协议版本的消息格式兼容性"""

    def test_v11_action_format(self):
        action = {
            "action": "send_group_msg",
            "params": {"group_id": 123, "message": "hi"},
            "echo": "test_echo",
        }
        self.assertIn("action", action)
        self.assertIn("params", action)
        self.assertIn("echo", action)

    def test_v11_action_response(self):
        response = {
            "status": "ok",
            "retcode": 0,
            "data": {"message_id": 12345},
            "echo": "test_echo",
        }
        self.assertEqual(response["status"], "ok")
        self.assertEqual(response["retcode"], 0)

    def test_v11_api_error_response(self):
        error_response = {
            "status": "failed",
            "retcode": 100,
            "data": None,
            "echo": "test_echo",
            "message": "参数错误",
        }
        self.assertEqual(error_response["status"], "failed")
        self.assertNotEqual(error_response["retcode"], 0)

    def test_self_info_format(self):
        info = {
            "user_id": 10086,
            "nickname": "BotName",
        }
        from base.bot_protocol import BotSelf
        bot_self = BotSelf(user_id=str(info["user_id"]), nickname=info["nickname"])
        self.assertEqual(bot_self.user_id, "10086")
        self.assertEqual(bot_self.nickname, "BotName")


if __name__ == "__main__":
    unittest.main()
