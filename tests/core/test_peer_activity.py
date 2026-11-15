# tests/core/test_peer_activity.py
"""
入站来源注册表（core/peer_activity.py）单元测试。

覆盖：记录/计数/名称截断、群来源、TTL 淘汰、容量淘汰、持久化往返、
别名/删除/清空/统计、从记忆会话导入、禁用开关、record_inbound_peer 容错。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from base.events import MessageEvent
from base.message import IncomingMessage
from core.peer_activity import (
    PeerActivityRegistry,
    get_peer_activity,
    record_inbound_peer,
    reset_peer_activity,
)


class _MutableClock:
    def __init__(self, value: float = 1000.0) -> None:
        self.value = value

    def __call__(self) -> float:
        return self.value


class TestPeerActivityRegistry(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "peer_activity.json"
        self.clock = _MutableClock()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _registry(self, **kwargs) -> PeerActivityRegistry:
        options = {"clock": self.clock, "persist_interval": 0.0}
        options.update(kwargs)
        return PeerActivityRegistry(self.path, **options)

    def test_record_user_and_group(self) -> None:
        registry = self._registry()
        self.assertTrue(registry.record("qqbot:u:abc", kind="user", name="  小 叽  "))
        registry.record("qqbot:u:abc", kind="user", name="小叽")
        registry.record("qqbot:g:g1", kind="group")

        user = registry.find("qqbot:u:abc")
        group = registry.find("qqbot:g:g1")
        assert user is not None and group is not None
        self.assertEqual(user.count, 2)
        self.assertEqual(user.name, "小叽")
        self.assertEqual(user.platform, "qqbot")
        self.assertEqual(group.kind, "group")
        self.assertEqual(registry.stats()["users"], 1)
        self.assertEqual(registry.stats()["groups"], 1)

    def test_record_event_marks_group_membership(self) -> None:
        registry = self._registry()
        event = MessageEvent(
            message_id="1",
            user_id="qqbot:u:member",
            self_id="qqbot:bot",
            is_group=True,
            message=IncomingMessage([]),
            group_id="qqbot:g:g1",
            raw_text="hi",
            user_name="星",
        )
        registry.record_event(event)
        member = registry.find("qqbot:u:member")
        group = registry.find("qqbot:g:g1")
        assert member is not None and group is not None
        self.assertEqual(member.group_id, "qqbot:g:g1")
        self.assertEqual(member.name, "星")
        self.assertEqual(group.kind, "group")

    def test_ttl_prunes_stale_entries(self) -> None:
        registry = self._registry(ttl_days=1)
        registry.record("qq:u:1", kind="user")
        self.clock.value += 2 * 86400
        self.assertEqual(registry.entries(), [])

    def test_max_entries_evicts_oldest(self) -> None:
        registry = self._registry(max_entries=2)
        registry.record("qq:u:1", kind="user")
        self.clock.value += 1
        registry.record("qq:u:2", kind="user")
        self.clock.value += 1
        registry.record("qq:u:3", kind="user")
        ids = {rec.id for rec in registry.entries()}
        self.assertEqual(ids, {"qq:u:2", "qq:u:3"})

    def test_persist_roundtrip_keeps_alias(self) -> None:
        registry = self._registry()
        registry.record("qq:u:1", kind="user", name="甲")
        registry.set_alias("qq:u:1", "老大")
        registry.save(force=True)

        reloaded = self._registry()
        rec = reloaded.find("qq:u:1")
        assert rec is not None
        self.assertEqual(rec.name, "甲")
        self.assertEqual(rec.alias, "老大")
        self.assertEqual(rec.count, 1)

    def test_alias_truncated_to_limit(self) -> None:
        registry = self._registry()
        registry.record("qq:u:1", kind="user")
        registry.set_alias("qq:u:1", "x" * 80)
        assert registry.find("qq:u:1") is not None
        self.assertEqual(len(registry.find("qq:u:1").alias), 32)

    def test_remove_and_clear(self) -> None:
        registry = self._registry()
        registry.record("qq:u:1", kind="user")
        registry.record("qq:u:2", kind="user")
        self.assertTrue(registry.remove("qq:u:1"))
        self.assertFalse(registry.remove("qq:u:1"))
        self.assertEqual(registry.clear(), 1)
        self.assertEqual(len(registry), 0)

    def test_import_from_conversations(self) -> None:
        registry = self._registry()
        added = registry.import_from_conversations(
            ["group_qq:g:1", "private_qq:u:2", "not-a-conversation", "", None]
        )
        self.assertEqual(added, 2)
        self.assertEqual(registry.find("qq:g:1").kind, "group")
        self.assertEqual(registry.find("qq:u:2").kind, "user")
        # 重复导入不增加
        self.assertEqual(registry.import_from_conversations(["group_qq:g:1"]), 0)

    def test_disabled_registry_records_nothing(self) -> None:
        registry = self._registry(enabled=False)
        registry.record("qq:u:1", kind="user")
        self.assertEqual(len(registry), 0)
        self.assertFalse(self.path.exists())

    def test_entries_filter_and_order(self) -> None:
        registry = self._registry()
        registry.record("qq:u:1", kind="user", name="Alice")
        self.clock.value += 1
        registry.record("qqbot:g:g1", kind="group")
        self.assertEqual([r.id for r in registry.entries(platform="qqbot")], ["qqbot:g:g1"])
        self.assertEqual([r.id for r in registry.entries(kind="user")], ["qq:u:1"])
        self.assertEqual([r.id for r in registry.entries(query="ali")], ["qq:u:1"])
        # 最近的在前
        self.assertEqual([r.id for r in registry.entries()], ["qqbot:g:g1", "qq:u:1"])


class TestRecordInboundPeer(unittest.TestCase):
    def tearDown(self) -> None:
        reset_peer_activity()

    def test_record_inbound_peer_never_raises(self) -> None:
        reset_peer_activity()

        class Broken:
            @property
            def user_id(self):
                raise RuntimeError("boom")

        record_inbound_peer(Broken())  # 不应抛出

    def test_record_inbound_peer_uses_singleton(self) -> None:
        reset_peer_activity()
        event = MessageEvent(
            message_id="1",
            user_id="qq:u:1",
            self_id="qq:bot",
            is_group=False,
            message=IncomingMessage([]),
        )
        record_inbound_peer(event)
        self.assertIsNotNone(get_peer_activity().find("qq:u:1"))


if __name__ == "__main__":
    unittest.main()
