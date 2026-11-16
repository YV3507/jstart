# tests/webui/test_status_api.py
"""WebUI 仪表盘状态 API 的多协议在线状态测试。"""

from __future__ import annotations

import unittest
from unittest.mock import patch

import webui.api.status as status_mod


class _FakeWechat:
    def __init__(self, *, logged_in: bool = True):
        self._logged_in = logged_in

    def status(self) -> dict:
        return {
            "enabled": True,
            "logged_in": self._logged_in,
            "bot_online": self._logged_in,
            "heartbeat_task_running": self._logged_in,
            "self_id": "wechat:bot",
        }


class _FakeQQBot:
    def __init__(self, *, ready: bool = True):
        self._ready = ready

    def status(self) -> dict:
        return {
            "enabled": True,
            "mode": "websocket",
            "online": self._ready,
            "connected": self._ready,
            "ready": self._ready,
            "self_id": "qqbot:bot",
        }


class _FakeBot:
    self_id = "123456"


_CPU = {
    "model": "test-cpu",
    "cores": 4,
    "physical_cores": 2,
    "max_freq_mhz": 3000,
    "current_freq_mhz": 2000,
}
_MEM = {"total": 8, "available": 4, "percent": 50.0, "used": 4}


def _patch_common():
    return [
        patch.object(status_mod, "get_cpu_info", return_value=_CPU),
        patch.object(status_mod, "get_memory_info", return_value=_MEM),
        patch.object(status_mod.psutil, "cpu_percent", return_value=12.5),
        patch.object(status_mod, "get_log_lines", return_value=[]),
        patch.object(status_mod, "get_start_time", return_value=0.0),
    ]


class TestProtocolStatuses(unittest.IsolatedAsyncioTestCase):
    async def test_aggregates_three_protocols(self) -> None:
        patches = _patch_common()
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        with (
            patch.object(status_mod.Services, "wechat", staticmethod(lambda: _FakeWechat())),
            patch.object(status_mod.Services, "qqbot", staticmethod(lambda: _FakeQQBot())),
            patch("nonebot.get_bots", return_value={}),
        ):
            data = await status_mod.get_status(logs_limit=1)

        protocols = {item["key"]: item for item in data["protocols"]}
        self.assertEqual(set(protocols), {"onebot_v11", "wechat", "qqbot"})
        self.assertFalse(protocols["onebot_v11"]["online"])
        self.assertTrue(protocols["wechat"]["online"])
        self.assertEqual(protocols["wechat"]["self_id"], "wechat:bot")
        self.assertTrue(protocols["qqbot"]["online"])
        self.assertTrue(protocols["qqbot"]["detail"]["ready"])
        self.assertTrue(data["bot_online"])
        # 优先取第一个在线协议的 self_id
        self.assertEqual(data["self_id"], "wechat:bot")

    async def test_all_offline_keeps_compat_fields(self) -> None:
        patches = _patch_common()
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        with (
            patch.object(status_mod.Services, "wechat", staticmethod(lambda: None)),
            patch.object(status_mod.Services, "qqbot", staticmethod(lambda: None)),
            patch("nonebot.get_bots", return_value={}),
        ):
            data = await status_mod.get_status(logs_limit=1)

        self.assertFalse(data["bot_online"])
        self.assertIsNone(data["self_id"])
        protocols = {item["key"]: item for item in data["protocols"]}
        self.assertFalse(protocols["wechat"]["enabled"])
        self.assertFalse(protocols["qqbot"]["enabled"])

    async def test_onebot_online_when_bot_connected(self) -> None:
        patches = _patch_common()
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        with (
            patch.object(status_mod.Services, "wechat", staticmethod(lambda: None)),
            patch.object(status_mod.Services, "qqbot", staticmethod(lambda: None)),
            patch("nonebot.get_bots", return_value={"bot": _FakeBot()}),
        ):
            data = await status_mod.get_status(logs_limit=1)

        onebot = next(
            item for item in data["protocols"] if item["key"] == "onebot_v11"
        )
        self.assertTrue(onebot["online"])
        self.assertEqual(onebot["detail"]["bots"], 1)
        # 纯数字平台号按 mask_qq 脱敏
        self.assertEqual(onebot["self_id"], "*" * len("123456"))
        self.assertTrue(data["bot_online"])

    async def test_nonebot_unavailable_does_not_crash(self) -> None:
        patches = _patch_common()
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        with (
            patch.object(status_mod.Services, "wechat", staticmethod(lambda: None)),
            patch.object(status_mod.Services, "qqbot", staticmethod(lambda: None)),
            patch("nonebot.get_bots", side_effect=ImportError("no nonebot")),
        ):
            data = await status_mod.get_status(logs_limit=1)

        onebot = next(
            item for item in data["protocols"] if item["key"] == "onebot_v11"
        )
        self.assertFalse(onebot["online"])
        self.assertIn("error", onebot["detail"])


class TestProtocolsEndpoint(unittest.IsolatedAsyncioTestCase):
    """协议监测页轻量轮询端点（/status/protocols）。"""

    async def test_protocols_snapshot_returns_three_protocols(self) -> None:
        with (
            patch.object(status_mod.Services, "wechat", staticmethod(lambda: _FakeWechat())),
            patch.object(status_mod.Services, "qqbot", staticmethod(lambda: _FakeQQBot())),
            patch("nonebot.get_bots", return_value={}),
        ):
            data = await status_mod.get_protocols()

        protocols = {item["key"]: item for item in data["protocols"]}
        self.assertEqual(set(protocols), {"onebot_v11", "wechat", "qqbot"})
        self.assertFalse(protocols["onebot_v11"]["online"])
        self.assertTrue(protocols["wechat"]["online"])
        self.assertTrue(protocols["qqbot"]["online"])
        self.assertTrue(data["generated_at"])


if __name__ == "__main__":
    unittest.main()
