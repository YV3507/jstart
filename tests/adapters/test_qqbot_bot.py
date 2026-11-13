# tests/adapters/test_qqbot_bot.py
"""QQBotAdapter 网关事件循环与桥接装配测试（无网络）。"""

import asyncio
import unittest
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import handlers.qqbot_bridge as qqbot_bridge
from adapters.qqbot.bot import QQBotAdapter

USER_OPENID = "TEST_USER_OPENID_0000000000000000000001"
GROUP_OPENID = "TEST_GROUP_OPENID_00000000000000000001"


class FakeSendAPI:
    """假 OpenAPI：记录发送载荷。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def send_c2c_message(
        self, openid: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        self.calls.append((openid, payload))
        return {"id": f"M{len(self.calls)}"}

    async def send_group_message(
        self, group_openid: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        self.calls.append((group_openid, payload))
        return {"id": f"M{len(self.calls)}"}


def _adapter(api: FakeSendAPI, **cfg: Any) -> QQBotAdapter:
    defaults = {
        "qqbot_media_enable": False,
        "qqbot_active_messages": False,
        "qqbot_passive_reply_max": 5,
    }
    defaults.update(cfg)
    return QQBotAdapter(SimpleNamespace(**defaults), api=api)  # type: ignore[arg-type]


def _c2c_payload(event_id: str = "EV1", content: str = "hi") -> dict[str, Any]:
    return {
        "op": 0,
        "s": 1,
        "t": "C2C_MESSAGE_CREATE",
        "d": {
            "id": event_id,
            "content": content,
            "message_type": 0,
            "author": {"user_openid": USER_OPENID, "username": "tester"},
        },
    }


def _group_payload(event_id: str = "GEV1") -> dict[str, Any]:
    return {
        "op": 0,
        "s": 2,
        "t": "GROUP_AT_MESSAGE_CREATE",
        "d": {
            "id": event_id,
            "content": " 测试",
            "message_type": 0,
            "group_openid": GROUP_OPENID,
            "author": {"member_openid": USER_OPENID, "username": "星"},
        },
    }


class TestGatewayDispatch(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.api = FakeSendAPI()
        self.adapter = _adapter(self.api)
        self.events: list[Any] = []

        async def _callback(event: Any, _adapter: Any) -> None:
            self.events.append(event)

        self.adapter.on_message_callback = _callback

    async def test_c2c_event_converted_and_forwarded(self) -> None:
        await self.adapter._on_gateway_event(_c2c_payload())
        assert len(self.events) == 1
        event = self.events[0]
        assert event.user_id == f"qqbot:u:{USER_OPENID}"
        assert event.is_group is False
        assert event.message_id == "EV1"
        assert event.self_id == "qqbot:bot"
        assert event.raw_text == "hi"

    async def test_duplicate_event_ignored(self) -> None:
        await self.adapter._on_gateway_event(_c2c_payload())
        await self.adapter._on_gateway_event(_c2c_payload())
        assert len(self.events) == 1

    async def test_group_event_converted(self) -> None:
        await self.adapter._on_gateway_event(_group_payload())
        assert len(self.events) == 1
        event = self.events[0]
        assert event.is_group is True
        assert event.group_id == f"qqbot:g:{GROUP_OPENID}"
        assert event.user_id == f"qqbot:u:{USER_OPENID}"

    async def test_non_message_event_ignored(self) -> None:
        await self.adapter._on_gateway_event(
            {"op": 0, "s": 3, "t": "GROUP_ADD_ROBOT", "d": {"id": "X"}}
        )
        assert self.events == []


class TestPassiveReply(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.api = FakeSendAPI()
        self.adapter = _adapter(self.api)
        await self.adapter._on_gateway_event(_c2c_payload())

    async def test_first_segment_uses_event_id_and_seq(self) -> None:
        await self.adapter.send_message(
            f"qqbot:u:{USER_OPENID}", "回复一", is_group=False
        )
        _, payload = self.api.calls[-1]
        assert payload["msg_id"] == "EV1"
        assert payload["msg_seq"] == 1
        assert payload["content"] == "回复一"

    async def test_followup_segments_increment_seq(self) -> None:
        for index in range(3):
            await self.adapter.send_message(
                f"qqbot:u:{USER_OPENID}", f"分段{index}", is_group=False
            )
        seqs = [payload["msg_seq"] for _, payload in self.api.calls]
        assert seqs == [1, 2, 3]

    async def test_passive_limit_raises_when_active_disabled(self) -> None:
        from adapters.qqbot.api import QQBotAPIError

        for index in range(5):
            await self.adapter.send_message(
                f"qqbot:u:{USER_OPENID}", f"分段{index}", is_group=False
            )
        with self.assertRaises(QQBotAPIError):
            await self.adapter.send_message(
                f"qqbot:u:{USER_OPENID}", "第六段", is_group=False
            )

    async def test_explicit_reply_to_wins(self) -> None:
        await self.adapter.send_message(
            f"qqbot:u:{USER_OPENID}", "指定回复", is_group=False, reply_to="EV9"
        )
        _, payload = self.api.calls[-1]
        assert payload["msg_id"] == "EV9"
        assert payload["msg_seq"] == 1


class _FakeAdapter:
    def __init__(self) -> None:
        self.on_message_callback = None
        self.started = 0

    async def start(self) -> None:
        self.started += 1


class TestQQBotBridge(unittest.TestCase):
    def test_setup_registers_callback_and_startup(self) -> None:
        fake_adapter = _FakeAdapter()

        class _FakeServices:
            @staticmethod
            def qqbot():
                return fake_adapter

        with patch.object(qqbot_bridge, "Services", _FakeServices):
            coros = qqbot_bridge.setup_qqbot_bridge()

        assert len(coros) == 1
        assert fake_adapter.on_message_callback is not None

        async def _run() -> None:
            await coros[0]()
            await asyncio.sleep(0.05)
            assert fake_adapter.started == 1

        asyncio.run(_run())

    def test_setup_without_adapter_returns_empty(self) -> None:
        class _FakeServices:
            @staticmethod
            def qqbot():
                return None

        with patch.object(qqbot_bridge, "Services", _FakeServices):
            assert qqbot_bridge.setup_qqbot_bridge() == []
