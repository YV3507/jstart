# tests/webui/test_peer_api.py
"""
「最近消息来源」API（webui/api/peers.py）单元测试。

直接 await 端点函数（绕过 FastAPI 依赖注入），monkeypatch 注册表与配置列表，
不触碰真实 settings.json / data 目录。
"""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException

from core.peer_activity import PeerActivityRegistry
from webui.api import peers as peers_api


class _FakeMemoryService:
    def __init__(self, conversation_ids):
        self._ids = conversation_ids

    async def get_conversation_ids(self):
        return list(self._ids)


class _FakeServices:
    memory_service = None

    @classmethod
    def memory(cls):
        return cls.memory_service


class TestPeerApi(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        path = Path(self._tmp.name) / "peer_activity.json"
        self.registry = PeerActivityRegistry(path, persist_interval=0.0)
        self._orig_registry = peers_api.get_peer_activity
        self._orig_lists = peers_api._configured_lists
        self._orig_services = peers_api.Services

        peers_api.get_peer_activity = lambda: self.registry  # type: ignore[assignment]
        peers_api._configured_lists = lambda: {  # type: ignore[assignment]
            "users": {"admin_ids": {"qqbot:u:admin"}, "allowed_friend_ids": set(), "blacklist_user_ids": set()},
            "groups": {"allowed_group_ids": {"qqbot:g:allowed"}},
            "wechat": {"wechat_allow_users": {"wx_123"}},
        }
        peers_api.Services = _FakeServices  # type: ignore[assignment]

    def tearDown(self) -> None:
        peers_api.get_peer_activity = self._orig_registry  # type: ignore[assignment]
        peers_api._configured_lists = self._orig_lists  # type: ignore[assignment]
        peers_api.Services = self._orig_services  # type: ignore[assignment]
        self._tmp.cleanup()

    def _run(self, coro):
        return asyncio.run(coro)

    def test_list_peers_annotates_configured_lists(self) -> None:
        self.registry.record("qqbot:u:admin", kind="user", name="管理员")
        self.registry.record("qqbot:g:allowed", kind="group")
        data = self._run(peers_api.list_peers(platform=None, kind=None, q=None, limit=200, _=None))
        items = {item["id"]: item for item in data["items"]}
        self.assertEqual(items["qqbot:u:admin"]["configured_in"], ["admin_ids"])
        self.assertEqual(items["qqbot:g:allowed"]["configured_in"], ["allowed_group_ids"])
        self.assertEqual(data["stats"]["total"], 2)

    def test_list_peers_filters(self) -> None:
        self.registry.record("qq:u:1", kind="user")
        self.registry.record("wechat:u:wx_123", kind="user")
        data = self._run(peers_api.list_peers(platform="wechat", kind="user", q=None, limit=10, _=None))
        self.assertEqual([item["id"] for item in data["items"]], ["wechat:u:wx_123"])
        data = self._run(peers_api.list_peers(platform=None, kind=None, q="wx_123", limit=10, _=None))
        self.assertEqual(len(data["items"]), 1)

    def test_wechat_configured_in_uses_raw_id(self) -> None:
        self.registry.record("wechat:u:wx_123", kind="user")
        data = self._run(peers_api.list_peers(platform=None, kind=None, q=None, limit=10, _=None))
        self.assertEqual(data["items"][0]["configured_in"], ["wechat_allow_users"])

    def test_alias_update(self) -> None:
        self.registry.record("qq:u:1", kind="user")
        result = self._run(peers_api.rename_alias("qq:u:1", {"alias": "老大"}, _=None))
        self.assertEqual(result["alias"], "老大")
        self.assertEqual(self.registry.find("qq:u:1").alias, "老大")

    def test_alias_missing_peer_404(self) -> None:
        with self.assertRaises(HTTPException) as ctx:
            self._run(peers_api.rename_alias("qq:u:nope", {"alias": "x"}, _=None))
        self.assertEqual(ctx.exception.status_code, 404)

    def test_delete_and_clear(self) -> None:
        self.registry.record("qq:u:1", kind="user")
        self.registry.record("qq:u:2", kind="user")
        self._run(peers_api.delete_peer("qq:u:1", _=None))
        self.assertIsNone(self.registry.find("qq:u:1"))
        with self.assertRaises(HTTPException):
            self._run(peers_api.delete_peer("qq:u:1", _=None))
        result = self._run(peers_api.clear_peers(_=None))
        self.assertEqual(result["removed"], 1)

    def test_import_from_memory(self) -> None:
        _FakeServices.memory_service = _FakeMemoryService(["group_qq:g:1", "private_qq:u:2"])
        result = self._run(peers_api.import_from_memory(_=None))
        self.assertEqual(result["added"], 2)
        self.assertEqual(result["total"], 2)

    def test_import_from_memory_unavailable_503(self) -> None:
        _FakeServices.memory_service = None
        with self.assertRaises(HTTPException) as ctx:
            self._run(peers_api.import_from_memory(_=None))
        self.assertEqual(ctx.exception.status_code, 503)


if __name__ == "__main__":
    unittest.main()
