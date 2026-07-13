#!/usr/bin/env python3
# tests/integration/test_e2e.py
"""
端到端集成测试

覆盖：
  - 适配器往返：OneBot 原始消息段 ↔ IncomingMessage ↔ 适配器转换 ↔ OutgoingMessage
  - MessageContext.from_base() 协议前置通路完整生命周期
  - commands/actions_base.py 协议无关的业务逻辑
  - adapter message.py 双向转换的等价性

跨平台兼容：
  - Windows 开发端：所有测试依赖均通过 unittest.mock 模拟，无需真实 OneBot/LLM
  - Ubuntu 部署端：同样无需外部服务，全量自动执行
"""

import sys
import json
import unittest
from unittest.mock import AsyncMock, MagicMock, patch, create_autospec
from pathlib import Path
from dataclasses import dataclass

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# ---------- 检测 nonebot-adapters-onebot 是否可用 ----------
# 先清理可能残留的 mock（来自 test_message_sender.py 的模块级注入）
import types as _t
for _k in list(sys.modules.keys()):
    if _k.startswith("nonebot"):
        _v = sys.modules[_k]
        if not isinstance(_v, _t.ModuleType):
            del sys.modules[_k]

_HAS_NONEBOT_FULL = False
try:
    # 方式 1: find_spec
    import importlib.util as _util
    _spec = _util.find_spec("nonebot.adapters.onebot.v11")
    if _spec is not None:
        _HAS_NONEBOT_FULL = True
    else:
        # 方式 2: 尝试直接导入（当 find_spec 被 mock 污染时兜底）
        try:
            import nonebot.adapters.onebot.v11 as _v11  # noqa: F811
            _HAS_NONEBOT_FULL = True
        except (ImportError, AttributeError):
            pass
except Exception:
    pass

# =============================================================================
# 适配器消息双向转换测试（需要完整 nonebot 环境）
# =============================================================================

@unittest.skipUnless(_HAS_NONEBOT_FULL, "需要 nonebot-adapters-onebot 包")
class TestAdapterMessageRoundtrip(unittest.TestCase):
    """测试 OneBot 消息段 ↔ 协议抽象层 ↔ OneBot 消息段 的双向等价性"""

    def setUp(self):
        # 运行时检测——如果 nonebot 被其他测试 mock 污染，跳过
        import types as _t
        _nb = sys.modules.get("nonebot")
        if _nb is not None and not isinstance(_nb, _t.ModuleType):
            self.skipTest("nonebot 被其他测试 mock 污染")
        from adapters.onebot_v11.message import (
            segment_from_onebot,
            segment_to_onebot,
            incoming_from_onebot,
            outgoing_to_onebot,
        )

        self.segment_from_onebot = segment_from_onebot
        self.segment_to_onebot = segment_to_onebot
        self.incoming_from_onebot = incoming_from_onebot
        self.outgoing_to_onebot = outgoing_to_onebot
        from nonebot.adapters.onebot.v11 import MessageSegment, Message
        self.MessageSegment = MessageSegment
        self.Message = Message

    def test_text_segment_roundtrip(self):
        original = self.MessageSegment.text("Hello, world!")
        incoming = self.segment_from_onebot(original)
        self.assertEqual(incoming.type, "text")
        self.assertEqual(incoming.data.get("text"), "Hello, world!")

        outgoing = self.segment_to_onebot(incoming)  # type: ignore[arg-type]
        self.assertEqual(outgoing.type, "text")
        self.assertEqual(outgoing.data["text"], "Hello, world!")

    def test_image_segment_roundtrip(self):
        original = self.MessageSegment.image("file:///path/to/img.jpg")
        incoming = self.segment_from_onebot(original)
        self.assertEqual(incoming.type, "image")
        self.assertIn("file", incoming.data)

        outgoing = self.segment_to_onebot(incoming)  # type: ignore[arg-type]
        self.assertEqual(outgoing.type, "image")

    def test_at_segment_roundtrip(self):
        original = self.MessageSegment.at("123456")
        incoming = self.segment_from_onebot(original)
        self.assertEqual(incoming.type, "at")
        self.assertEqual(incoming.data.get("qq"), "123456")

        outgoing = self.segment_to_onebot(incoming)  # type: ignore[arg-type]
        self.assertEqual(outgoing.data["qq"], "123456")

    def test_multi_segment_message(self):
        msg = self.Message(
            self.MessageSegment.text("Hello ")
            + self.MessageSegment.at("123456")
            + self.MessageSegment.text(" world")
        )
        incoming = self.incoming_from_onebot(msg)
        self.assertEqual(len(incoming.segments), 3)
        self.assertEqual(incoming.segments[1].type, "at")

        outgoing = self.outgoing_to_onebot(incoming)  # type: ignore[arg-type]
        self.assertEqual(len(outgoing), 3)
        self.assertEqual(outgoing[0].type, "text")

    def test_incoming_get_plaintext(self):
        from nonebot.adapters.onebot.v11 import Message, MessageSegment
        msg = Message(
            MessageSegment.text("Test ")
            + MessageSegment.image("file.jpg")
            + MessageSegment.text(" message")
        )
        incoming = self.incoming_from_onebot(msg)
        self.assertEqual(incoming.get_plaintext(), "Test  message")

    def test_incoming_get_images(self):
        from nonebot.adapters.onebot.v11 import Message, MessageSegment
        msg = Message(
            MessageSegment.text("t")
            + MessageSegment.image("a.jpg")
            + MessageSegment.image("b.jpg")
        )
        incoming = self.incoming_from_onebot(msg)
        images = incoming.get_images()
        self.assertEqual(len(images), 2)
        self.assertEqual(images[0].type, "image")
        self.assertEqual(images[1].type, "image")

    def test_incoming_get_at_targets(self):
        from nonebot.adapters.onebot.v11 import Message, MessageSegment
        msg = Message(
            MessageSegment.at("111")
            + MessageSegment.at("222")
        )
        incoming = self.incoming_from_onebot(msg)
        targets = incoming.get_at_targets()
        self.assertEqual(targets, ["111", "222"])

    def test_forward_nodes_conversion(self):
        from base.bot_protocol import ForwardNode
        from base.message import OutgoingMessage, OutgoingSegment
        from adapters.onebot_v11.message import forward_nodes_to_onebot

        nodes = [
            ForwardNode(name="User1", uin="111", content=OutgoingMessage.text("Hi")),
            ForwardNode(name="User2", uin="222", content=OutgoingMessage.text("Hello")),
        ]
        result = forward_nodes_to_onebot(nodes)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["type"], "node")
        self.assertEqual(result[0]["data"]["nickname"], "User1")
        self.assertEqual(result[0]["data"]["user_id"], "111")
        self.assertEqual(len(result[0]["data"]["content"]), 1)


# =============================================================================
# BotProtocol 协议测试
# =============================================================================

@unittest.skipUnless(_HAS_NONEBOT_FULL, "需要 nonebot-adapters-onebot 包")
class TestBotProtocolAdapter(unittest.TestCase):
    """测试 OneBotBotAdapter 实现了 BotProtocol"""

    def setUp(self):
        import types as _t
        _nb = sys.modules.get("nonebot")
        if _nb is not None and not isinstance(_nb, _t.ModuleType):
            self.skipTest("nonebot 被其他测试 mock 污染")

    def test_adapter_is_botprotocol(self):
        from adapters.onebot_v11.bot import OneBotBotAdapter
        adapter = OneBotBotAdapter(MagicMock())
        required = [
            "self_id", "get_self_info", "send_message",
            "send_forward", "get_message", "send_poke", "call_api",
        ]
        for method in required:
            self.assertTrue(
                hasattr(adapter, method),
                f"OneBotBotAdapter missing required: {method}"
            )


# =============================================================================
# MessageContext.from_base() 协议前置通路集成测试
# =============================================================================

class TestMessageContextFromBaseE2E(unittest.TestCase):
    """测试协议前置通路：从 base 事件到完整消息处理流程"""

    def setUp(self):
        from base.service_registry import registry, Services

        self._original_services = dict(registry._services)

        self.service_mocks = {}
        for name in [Services.LLM, Services.MEMORY, Services.AUDIT,
                      Services.OCR, Services.MEME, Services.IMAGE_CAPTION]:
            mock_obj = MagicMock()
            mock_obj.call = AsyncMock(return_value="")
            mock_obj.adaptive_router = AsyncMock(return_value=(0, False))
            self.service_mocks[name] = mock_obj

        registry._services.clear()

    def tearDown(self):
        from base.service_registry import registry
        registry._services.clear()
        registry._services.update(self._original_services)

    def _create_base_event(self, text: str = "Hello", is_group: bool = True):
        from base.events import MessageEvent as BaseMessageEvent
        from base.message import IncomingMessage, IncomingSegment
        return BaseMessageEvent(
            message_id="999",
            user_id="555555",
            self_id="123456",
            is_group=is_group,
            group_id="88888" if is_group else None,
            raw_text=text,
            user_name="TestUser",
            message=IncomingMessage(segments=[
                IncomingSegment(type="text", data={"text": text}),
            ]),
        )

    def _create_mock_bot(self):
        from unittest.mock import MagicMock
        bot = MagicMock()
        bot.self_id = "123456"
        bot.get_self_info = AsyncMock(return_value=MagicMock(
            user_id="123456", nickname="TestBot"
        ))
        bot.send_message = AsyncMock(return_value="1001")
        bot.send_forward = AsyncMock(return_value="1002")
        return bot

    def test_from_base_initialization(self):
        from pipeline.message_context import MessageContext

        event = self._create_base_event("Hello")
        bot = self._create_mock_bot()
        ctx = MessageContext.from_base(event, bot)

        self.assertEqual(ctx.user_id, 555555)
        self.assertTrue(ctx.is_group)
        self.assertEqual(ctx.group_id, 88888)
        self.assertEqual(ctx.conversation_id, "group_88888")

    def test_from_base_permission_check(self):
        from pipeline.message_context import MessageContext
        from core.config_view import MessageContextConfig

        cfg = MessageContextConfig(
            allowed_group_ids={88888},
            allowed_friend_ids=set(),
        )
        event = self._create_base_event("Hello")
        bot = self._create_mock_bot()
        ctx = MessageContext.from_base(event, bot, cfg)

        self.assertIsNotNone(ctx)
        self.assertEqual(ctx.user_id, 555555)

    def test_from_base_private_chat(self):
        from pipeline.message_context import MessageContext

        event = self._create_base_event("Hello", is_group=False)
        bot = self._create_mock_bot()
        ctx = MessageContext.from_base(event, bot)

        self.assertFalse(ctx.is_group)
        self.assertIsNone(ctx.group_id)
        self.assertEqual(ctx.conversation_id, "private_555555")

    def test_base_event_adapter_type(self):
        from adapters.onebot_v11.bot import OneBotBotAdapter

        bot = MagicMock()
        adapter = OneBotBotAdapter(bot)
        self.assertEqual(adapter.self_id, str(bot.self_id))

    def test_bot_protocol_has_required_interface(self):
        from adapters.onebot_v11.bot import OneBotBotAdapter
        from base.message import OutgoingMessage

        mock_onebot = MagicMock()
        mock_onebot.self_id = "123456"
        adapter = OneBotBotAdapter(mock_onebot)

        self.assertEqual(adapter.self_id, "123456")
        self.assertTrue(hasattr(adapter, "send_message"))
        self.assertTrue(hasattr(adapter, "send_forward"))
        self.assertTrue(hasattr(adapter, "send_poke"))
        self.assertTrue(hasattr(adapter, "get_self_info"))
        self.assertTrue(hasattr(adapter, "call_api"))


# =============================================================================
# commands/actions_base.py 业务逻辑测试（完全协议无关）
# =============================================================================

class TestParsePokeTargets(unittest.TestCase):
    """测试 /戳 命令的目标解析逻辑"""

    def setUp(self):
        from commands.actions_base import parse_poke_targets
        self.parse_poke_targets = parse_poke_targets

    def test_no_args_pokes_self(self):
        targets, msg = self.parse_poke_targets(
            plain_text="/戳",
            at_targets=[],
            self_id=100,
            sender_id=200,
            command_starts=("/",),
        )
        self.assertEqual(targets, [200])
        self.assertEqual(msg, "")

    def test_at_target_only(self):
        targets, msg = self.parse_poke_targets(
            plain_text="/戳",
            at_targets=[300],
            self_id=100,
            sender_id=200,
            command_starts=("/",),
        )
        self.assertEqual(targets, [300])

    def test_at_target_self_is_excluded(self):
        targets, msg = self.parse_poke_targets(
            plain_text="/戳",
            at_targets=[100, 300],
            self_id=100,
            sender_id=200,
            command_starts=("/",),
        )
        self.assertNotIn(100, targets)
        self.assertEqual(targets, [300])

    def test_numeric_target(self):
        targets, msg = self.parse_poke_targets(
            plain_text="/戳 400",
            at_targets=[],
            self_id=100,
            sender_id=200,
            command_starts=("/",),
        )
        self.assertEqual(targets, [400])

    def test_mixed_at_and_numeric(self):
        targets, msg = self.parse_poke_targets(
            plain_text="/戳 400",
            at_targets=[300],
            self_id=100,
            sender_id=200,
            command_starts=("/",),
        )
        self.assertEqual(sorted(targets), [300, 400])

    def test_self_in_at_returns_message(self):
        targets, msg = self.parse_poke_targets(
            plain_text="/戳",
            at_targets=[100],
            self_id=100,
            sender_id=200,
            command_starts=("/",),
        )
        self.assertIn("不能戳自己哦", msg)
        self.assertEqual(targets, [])

    def test_invalid_token_returns_error(self):
        targets, msg = self.parse_poke_targets(
            plain_text="/戳 abc",
            at_targets=[],
            self_id=100,
            sender_id=200,
            command_starts=("/",),
        )
        self.assertEqual(targets, [])
        self.assertIn("QQ号必须为数字", msg)

    def test_duplicate_ids_deduplicated(self):
        targets, msg = self.parse_poke_targets(
            plain_text="/戳 300 300",
            at_targets=[300],
            self_id=100,
            sender_id=200,
            command_starts=("/",),
        )
        self.assertEqual(targets, [300])

    def test_no_prefix(self):
        targets, msg = self.parse_poke_targets(
            plain_text="戳",
            at_targets=[],
            self_id=100,
            sender_id=200,
            command_starts=("/",),
        )
        self.assertEqual(targets, [200])


# =============================================================================
# IncomingMessage / OutgoingMessage 实体方法测试
# =============================================================================

class TestIncomingMessageMethods(unittest.TestCase):
    """测试 IncomingMessage 的辅助方法"""

    def test_get_plaintext_empty(self):
        from base.message import IncomingMessage
        self.assertEqual(IncomingMessage().get_plaintext(), "")

    def test_get_images_none(self):
        from base.message import IncomingMessage
        self.assertEqual(IncomingMessage().get_images(), [])

    def test_outgoing_is_empty_true(self):
        from base.message import OutgoingMessage
        self.assertTrue(OutgoingMessage().is_empty())

    def test_outgoing_is_empty_false(self):
        from base.message import OutgoingMessage
        self.assertFalse(OutgoingMessage.text("Hi").is_empty())

    def test_outgoing_total_text_length(self):
        from base.message import OutgoingMessage, OutgoingSegment
        msg = OutgoingMessage(segments=[
            OutgoingSegment.text("Hello"),
            OutgoingSegment.image("/img.jpg"),
            OutgoingSegment.text(" World"),
        ])
        self.assertEqual(msg.total_text_length(), 11)


# =============================================================================
# 服务注册表基本功能测试（完整的生命周期）
# =============================================================================

class TestServiceRegistryE2E(unittest.TestCase):
    """测试 ServiceRegistry 的完整生命周期"""

    def setUp(self):
        from base.service_registry import registry
        self._original = dict(registry._services)
        registry._services.clear()

    def tearDown(self):
        from base.service_registry import registry
        registry._services.clear()
        registry._services.update(self._original)

    def test_register_and_typed_get(self):
        from base.service_registry import registry
        svc = MagicMock()
        registry.register("test_svc", svc)
        self.assertIs(registry.typed_get("test_svc", MagicMock), svc)

    def test_typed_get_not_found_raises(self):
        from base.service_registry import registry
        from utils.infra.errors import ServiceNotFoundError
        with self.assertRaises(ServiceNotFoundError):
            registry.typed_get("nonexistent", object)

    def test_typed_get_or_none(self):
        from base.service_registry import registry
        self.assertIsNone(registry.typed_get_or_none("nonexistent", object))

    def test_has_service(self):
        from base.service_registry import registry
        registry.register("x", object())
        self.assertTrue(registry.has("x"))
        self.assertFalse(registry.has("y"))

    def test_services_constants(self):
        from base.service_registry import Services
        self.assertEqual(Services.LLM, "llm_service")
        self.assertEqual(Services.MEMORY, "memory_service")
        self.assertEqual(Services.AGENT, "agent_service")


if __name__ == "__main__":
    unittest.main()
