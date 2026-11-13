#!/usr/bin/env python3
# tests/base/test_base_interfaces.py
"""
测试 base/ 模块的核心接口和抽象类。

覆盖：
  - interfaces: 各 Protocol 接口定义
  - message: IncomingMessage, IncomingSegment, OutgoingMessage, OutgoingSegment
  - events: MessageEvent, NoticeEvent
  - service_registry: Registry 模式
  - bot_protocol: BotProtocol 抽象接口

无需外部依赖，纯数据类和 Protocol 测试。
"""
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


# =============================================================================
# Message 模块测试
# =============================================================================

class TestIncomingSegment(unittest.TestCase):
    """测试 IncomingSegment"""

    def test_create_text_segment(self):
        from base.message import IncomingSegment
        seg = IncomingSegment(type="text", data={"text": "hello"})
        self.assertEqual(seg.type, "text")
        self.assertEqual(seg.data["text"], "hello")

    def test_create_image_segment(self):
        from base.message import IncomingSegment
        seg = IncomingSegment(type="image", data={"file": "test.jpg"})
        self.assertEqual(seg.type, "image")

    def test_create_at_segment(self):
        from base.message import IncomingSegment
        seg = IncomingSegment(type="at", data={"qq": "123456"})
        self.assertEqual(seg.data["qq"], "123456")

    def test_empty_data(self):
        from base.message import IncomingSegment
        seg = IncomingSegment(type="text", data={})
        self.assertEqual(seg.data, {})


class TestIncomingMessage(unittest.TestCase):
    """测试 IncomingMessage"""

    def test_create_with_segments(self):
        from base.message import IncomingMessage, IncomingSegment
        segs = [
            IncomingSegment(type="text", data={"text": "hello"}),
            IncomingSegment(type="at", data={"qq": "123"}),
        ]
        msg = IncomingMessage(segments=segs)
        self.assertEqual(len(msg.segments), 2)
        self.assertEqual(msg.segments[0].data["text"], "hello")

    def test_empty_segments(self):
        from base.message import IncomingMessage
        msg = IncomingMessage(segments=[])
        self.assertEqual(len(msg.segments), 0)

    def test_get_plaintext(self):
        from base.message import IncomingMessage, IncomingSegment
        msg = IncomingMessage(segments=[
            IncomingSegment(type="text", data={"text": "hello "}),
            IncomingSegment(type="text", data={"text": "world"}),
        ])
        self.assertEqual(msg.get_plaintext(), "hello world")

    def test_get_plaintext_empty(self):
        from base.message import IncomingMessage
        msg = IncomingMessage(segments=[])
        self.assertEqual(msg.get_plaintext(), "")

    def test_get_images(self):
        from base.message import IncomingMessage, IncomingSegment
        segs = [
            IncomingSegment(type="text", data={"text": "hi"}),
            IncomingSegment(type="image", data={"file": "a.jpg"}),
            IncomingSegment(type="image", data={"file": "b.jpg"}),
        ]
        msg = IncomingMessage(segments=segs)
        images = msg.get_images()
        self.assertEqual(len(images), 2)
        for img in images:
            self.assertEqual(img.type, "image")

    def test_get_images_none(self):
        from base.message import IncomingMessage, IncomingSegment
        msg = IncomingMessage(segments=[
            IncomingSegment(type="text", data={"text": "hi"}),
        ])
        images = msg.get_images()
        self.assertEqual(len(images), 0)


class TestOutgoingSegment(unittest.TestCase):
    """测试 OutgoingSegment"""

    def test_create_text(self):
        from base.message import OutgoingSegment
        seg = OutgoingSegment(type="text", data={"text": "hello"})
        self.assertEqual(seg.type, "text")

    def test_create_image(self):
        from base.message import OutgoingSegment
        seg = OutgoingSegment(type="image", data={"file": "test.jpg"})
        self.assertEqual(seg.type, "image")

    def test_default_data_empty(self):
        from base.message import OutgoingSegment
        seg = OutgoingSegment(type="text")
        self.assertEqual(seg.data, {})


class TestOutgoingMessage(unittest.TestCase):
    """测试 OutgoingMessage"""

    def test_create_with_segments(self):
        from base.message import OutgoingMessage, OutgoingSegment
        msg = OutgoingMessage(segments=[
            OutgoingSegment(type="text", data={"text": "hi"}),
        ])
        self.assertEqual(len(msg.segments), 1)

    def test_empty(self):
        from base.message import OutgoingMessage
        msg = OutgoingMessage(segments=[])
        self.assertEqual(len(msg.segments), 0)


# =============================================================================
# Events 模块测试
# =============================================================================

class TestMessageEvent(unittest.TestCase):
    """测试 MessageEvent"""

    def test_create_minimal(self):
        from base.events import MessageEvent
        from base.message import IncomingMessage
        ev = MessageEvent(
            message_id="1001",
            user_id="123456",
            self_id="789012",
            is_group=False,
        )
        self.assertEqual(ev.message_id, "1001")
        self.assertFalse(ev.is_group)
        self.assertIsInstance(ev.message, IncomingMessage)

    def test_create_group_event(self):
        from base.events import MessageEvent
        ev = MessageEvent(
            message_id="1002",
            user_id="111",
            self_id="222",
            is_group=True,
            group_id="88888",
            raw_text="test",
        )
        self.assertTrue(ev.is_group)
        self.assertEqual(ev.group_id, "88888")

    def test_get_plaintext_uses_message(self):
        from base.events import MessageEvent
        from base.message import IncomingMessage, IncomingSegment
        msg = IncomingMessage(segments=[
            IncomingSegment(type="text", data={"text": "hello"}),
        ])
        ev = MessageEvent(
            message_id="1", user_id="1", self_id="2",
            is_group=False, message=msg,
        )
        self.assertEqual(ev.get_plaintext(), "hello")

    def test_get_plaintext_fallback_to_raw(self):
        from base.events import MessageEvent
        ev = MessageEvent(
            message_id="1", user_id="1", self_id="2",
            is_group=False, raw_text="fallback",
        )
        self.assertEqual(ev.get_plaintext(), "fallback")

    def test_is_mentioned_by_at(self):
        from base.events import MessageEvent
        from base.message import IncomingMessage, IncomingSegment
        msg = IncomingMessage(segments=[
            IncomingSegment(type="at", data={"qq": "123"}),
        ])
        ev = MessageEvent(
            message_id="1", user_id="1", self_id="123",
            is_group=False, message=msg,
        )
        self.assertTrue(ev.is_mentioned())

    def test_is_not_mentioned(self):
        from base.events import MessageEvent
        ev = MessageEvent(
            message_id="1", user_id="1", self_id="2",
            is_group=False,
        )
        self.assertFalse(ev.is_mentioned())

    def test_is_mentioned_via_extra_at_self(self):
        """适配器可用 extra["at_self"] 显式标记被 @（官方 QQ Bot 全量模式）。"""
        from base.events import MessageEvent
        ev = MessageEvent(
            message_id="1",
            user_id="1",
            self_id="qqbot:bot",
            is_group=True,
            extra={"at_self": True},
        )
        self.assertTrue(ev.is_mentioned())


class TestNoticeEvent(unittest.TestCase):
    """测试 NoticeEvent 数据类"""

    def test_create_notice(self):
        from base.events import NoticeEvent
        ev = NoticeEvent(
            notice_type="poke",
            user_id="123",
            self_id="456",
        )
        self.assertEqual(ev.notice_type, "poke")
        self.assertEqual(ev.user_id, "123")

    def test_group_notice(self):
        from base.events import NoticeEvent
        ev = NoticeEvent(
            notice_type="poke",
            user_id="123",
            self_id="456",
            group_id="88888",
            target_id="456",
        )
        self.assertEqual(ev.group_id, "88888")


# =============================================================================
# Interfaces 模块测试
# =============================================================================

class TestLLMService(unittest.TestCase):
    """测试 LLMService 协议"""

    def test_protocol_methods_exist(self):
        from base.interfaces import LLMService
        self.assertTrue(hasattr(LLMService, "call"))
        self.assertTrue(hasattr(LLMService, "adaptive_router"))


class TestMemoryService(unittest.TestCase):
    """测试 MemoryService 协议"""

    def test_protocol_methods_exist(self):
        from base.interfaces import MemoryService
        self.assertTrue(hasattr(MemoryService, "add"))
        self.assertTrue(hasattr(MemoryService, "search"))
        self.assertTrue(hasattr(MemoryService, "search_adaptive"))


class TestMemoryAdminService(unittest.TestCase):
    """测试 MemoryAdminService 协议"""

    def test_protocol_methods_exist(self):
        from base.interfaces import MemoryAdminService
        self.assertTrue(hasattr(MemoryAdminService, "get_conversation_ids"))
        self.assertTrue(hasattr(MemoryAdminService, "list_memories"))
        self.assertTrue(hasattr(MemoryAdminService, "delete_memory"))

    def test_concrete_implementation(self):
        from base.interfaces import MemoryAdminService
        class MockAdmin:
            async def get_conversation_ids(self): return []
            async def list_memories(self, **kw): return {}
            async def delete_memory(self, mid): return True
            async def update_memory(self, mid, c): return True

        admin = MockAdmin()
        self.assertIsInstance(admin, MemoryAdminService)


class TestServiceRegistry(unittest.TestCase):
    """测试 ServiceRegistry"""

    def setUp(self):
        from base.service_registry import registry
        self.registry = registry
        self._saved = dict(self.registry._services)
        self.registry._services.clear()

    def tearDown(self):
        self.registry._services.clear()
        self.registry._services.update(self._saved)

    def test_register_and_typed_get(self):
        self.registry.register("test_svc", "value")
        self.assertEqual(self.registry.typed_get("test_svc", str), "value")

    def test_typed_get_or_none_exists(self):
        self.registry.register("test_svc", "value")
        self.assertEqual(self.registry.typed_get_or_none("test_svc", str), "value")

    def test_typed_get_or_none_str_missing(self):
        self.assertIsNone(self.registry.typed_get_or_none("nonexistent", object))

    def test_has_returns_true(self):
        self.registry.register("test_svc", object())
        self.assertTrue(self.registry.has("test_svc"))

    def test_has_returns_false(self):
        self.assertFalse(self.registry.has("nonexistent"))

    def test_register_twice_overwrites(self):
        self.registry.register("svc", "old")
        self.registry.register("svc", "new")
        self.assertEqual(self.registry.typed_get("svc", str), "new")

    def test_services_constants(self):
        from base.service_registry import Services
        self.assertEqual(Services.LLM, "llm_service")
        self.assertEqual(Services.MEME, "meme_service")
        self.assertEqual(Services.MEMORY, "memory_service")

    def test_typed_get(self):
        self.registry.register("int_svc", 42)
        result = self.registry.typed_get("int_svc", int)
        self.assertEqual(result, 42)
        self.assertIsInstance(result, int)

    def test_typed_get_raises_on_missing(self):
        from utils.infra.errors import ServiceNotFoundError
        with self.assertRaises(ServiceNotFoundError):
            self.registry.typed_get("missing", int)

    def test_typed_get_or_none(self):
        self.registry.register("int_svc", 42)
        result = self.registry.typed_get_or_none("int_svc", int)
        self.assertEqual(result, 42)

    def test_typed_get_or_none_int_missing(self):
        result = self.registry.typed_get_or_none("missing", int)
        self.assertIsNone(result)

    def test_isolate_restores_state(self):
        self.registry.register("svc", "original")
        with self.registry.isolate():
            self.registry.register("svc", "isolated")
            self.registry.register("new_svc", "temp")
            self.assertEqual(self.registry.typed_get("svc", str), "isolated")
            self.assertTrue(self.registry.has("new_svc"))
        self.assertEqual(self.registry.typed_get("svc", str), "original")
        self.assertFalse(self.registry.has("new_svc"))

    def test_isolate_restores_on_exception(self):
        self.registry.register("svc", "original")
        try:
            with self.registry.isolate():
                self.registry.register("svc", "changed")
                raise ValueError("test error")
        except ValueError:
            pass
        self.assertEqual(self.registry.typed_get("svc", str), "original")

    def test_all_services_snapshot(self):
        self.registry.register("a", 1)
        self.registry.register("b", 2)
        snapshot = self.registry.all_services
        self.assertEqual(snapshot, {"a": 1, "b": 2})
        # 快照不应受后续修改影响
        self.registry.register("c", 3)
        self.assertNotIn("c", snapshot)


class TestServicesTypedAccessors(unittest.TestCase):
    """测试 Services 类型化访问器"""

    def setUp(self):
        from base.service_registry import registry
        self.registry = registry
        self._saved = dict(self.registry._services)
        self.registry._services.clear()

    def tearDown(self):
        self.registry._services.clear()
        self.registry._services.update(self._saved)

    def test_llm_accessor_returns_none_when_not_registered(self):
        from base.service_registry import Services
        self.assertIsNone(Services.llm())

    def test_llm_accessor_returns_service_when_registered(self):
        from base.service_registry import Services
        mock = object()
        self.registry.register(Services.LLM, mock)
        self.assertIs(Services.llm(), mock)

    def test_require_llm_raises_when_not_registered(self):
        from base.service_registry import Services
        from utils.infra.errors import ServiceNotFoundError
        with self.assertRaises(ServiceNotFoundError):
            Services.require_llm()

    def test_require_llm_returns_when_registered(self):
        from base.service_registry import Services
        mock = object()
        self.registry.register(Services.LLM, mock)
        self.assertIs(Services.require_llm(), mock)

    def test_memory_accessor(self):
        from base.service_registry import Services
        self.assertIsNone(Services.memory())
        mock = object()
        self.registry.register(Services.MEMORY, mock)
        self.assertIs(Services.memory(), mock)

    def test_ocr_accessor(self):
        from base.service_registry import Services
        self.assertIsNone(Services.ocr())
        mock = object()
        self.registry.register(Services.OCR, mock)
        self.assertIs(Services.ocr(), mock)

    def test_audit_accessor(self):
        from base.service_registry import Services
        self.assertIsNone(Services.audit())
        mock = object()
        self.registry.register(Services.AUDIT, mock)
        self.assertIs(Services.audit(), mock)

    def test_meme_accessor(self):
        from base.service_registry import Services
        self.assertIsNone(Services.meme())
        mock = object()
        self.registry.register(Services.MEME, mock)
        self.assertIs(Services.meme(), mock)

    def test_image_caption_accessor(self):
        from base.service_registry import Services
        self.assertIsNone(Services.image_caption())
        mock = object()
        self.registry.register(Services.IMAGE_CAPTION, mock)
        self.assertIs(Services.image_caption(), mock)


# =============================================================================
# Bot Protocol 测试
# =============================================================================

class TestBotProtocol(unittest.TestCase):
    """测试 BotProtocol"""

    def test_protocol_methods_exist(self):
        from base.bot_protocol import BotProtocol
        self.assertTrue(hasattr(BotProtocol, "send_message"))
        self.assertTrue(hasattr(BotProtocol, "send_poke"))
        self.assertTrue(hasattr(BotProtocol, "call_api"))
        self.assertTrue(hasattr(BotProtocol, "get_self_info"))

    def test_isinstance_check(self):
        from base.bot_protocol import BotProtocol
        class TestBot:
            @property
            def self_id(self): return "123"
            async def get_self_info(self): return None
            async def send_message(self, target, message, **kw): return None
            async def send_forward(self, target, nodes, **kw): return None
            async def get_message(self, message_id): return None
            async def get_forward_message(self, message_id): return None
            async def send_poke(self, target, user_id, **kw): return True
            async def call_api(self, action, **params): return None

        bot = TestBot()
        self.assertIsInstance(bot, BotProtocol)

    def test_bot_self_dataclass(self):
        from base.bot_protocol import BotSelf
        bs = BotSelf(user_id="123", nickname="测试")
        self.assertEqual(bs.user_id, "123")
        self.assertEqual(bs.nickname, "测试")

    def test_forward_node_dataclass(self):
        from base.bot_protocol import ForwardNode
        from base.message import OutgoingMessage
        node = ForwardNode(name="user", uin="123", content=OutgoingMessage(segments=[]))
        self.assertEqual(node.name, "user")
        self.assertEqual(node.uin, "123")


if __name__ == "__main__":
    unittest.main()
