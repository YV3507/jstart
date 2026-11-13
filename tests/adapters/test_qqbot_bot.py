# tests/adapters/test_qqbot_bot.py
"""QQBotAdapter 网关事件循环与桥接装配测试（无网络）。"""

import asyncio
import base64
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import handlers.qqbot_bridge as qqbot_bridge
from adapters.qqbot.bot import QQBotAdapter
from adapters.qqbot.event import convert_message_event
from base.message import OutgoingMessage, OutgoingSegment

USER_OPENID = "TEST_USER_OPENID_0000000000000000000001"
GROUP_OPENID = "TEST_GROUP_OPENID_00000000000000000001"


class FakeSendAPI:
    """假 OpenAPI：记录发送/上传载荷。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.uploads: list[tuple[str, str, int]] = []
        self.upload_bodies: list[dict[str, Any]] = []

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

    async def upload_c2c_media(
        self,
        openid: str,
        url: str = "",
        *,
        file_type: int = 1,
        file_data: str = "",
    ) -> dict[str, Any]:
        self.uploads.append((openid, url, file_type))
        self.upload_bodies.append(
            {
                "openid": openid,
                "url": url,
                "file_type": file_type,
                "file_data": file_data,
            }
        )
        return {"file_info": "FILE_INFO"}

    async def upload_group_media(
        self,
        group_openid: str,
        url: str = "",
        *,
        file_type: int = 1,
        file_data: str = "",
    ) -> dict[str, Any]:
        self.uploads.append((group_openid, url, file_type))
        self.upload_bodies.append(
            {
                "openid": group_openid,
                "url": url,
                "file_type": file_type,
                "file_data": file_data,
            }
        )
        return {"file_info": "FILE_INFO"}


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
            "message_scene": {
                "source": "",
                "ext": ["msg_idx=REFIDX_USER1", "auth_token=tok"],
            },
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

    async def test_inbound_message_logged_with_nickname_and_short_id(self) -> None:
        with self.assertLogs("jstart", level="INFO") as captured:
            await self.adapter._on_gateway_event(_c2c_payload())
        joined = "\n".join(captured.output)
        assert "QQBot | [private.message]" in joined
        assert "qqbot:u:" in joined
        assert "hi" in joined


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
        assert "message_reference" not in payload

    async def test_first_segment_quotes_user_message(self) -> None:
        await self.adapter.send_message(
            f"qqbot:u:{USER_OPENID}", "带引用", is_group=False
        )
        _, payload = self.api.calls[-1]
        assert payload["message_reference"] == {"message_id": "REFIDX_USER1"}

    async def test_followup_segment_has_no_reference(self) -> None:
        await self.adapter.send_message(f"qqbot:u:{USER_OPENID}", "一", is_group=False)
        await self.adapter.send_message(f"qqbot:u:{USER_OPENID}", "二", is_group=False)
        _, second = self.api.calls[-1]
        assert second["msg_seq"] == 2
        assert "message_reference" not in second

    async def test_quote_disabled_by_config(self) -> None:
        api = FakeSendAPI()
        adapter = _adapter(api, qqbot_quote_reply=False)
        await adapter._on_gateway_event(_c2c_payload())
        await adapter.send_message(f"qqbot:u:{USER_OPENID}", "无引用", is_group=False)
        _, payload = api.calls[-1]
        assert "message_reference" not in payload


class TestMediaSending(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.api = FakeSendAPI()
        self.adapter = _adapter(self.api, qqbot_media_enable=True)
        await self.adapter._on_gateway_event(_c2c_payload())

    async def test_image_uploads_with_file_type(self) -> None:
        message = OutgoingMessage(
            segments=[
                OutgoingSegment(type="image", data={"url": "https://x/a.png"})
            ]
        )
        await self.adapter.send_message(
            f"qqbot:u:{USER_OPENID}", message, is_group=False
        )
        assert self.api.uploads == [(USER_OPENID, "https://x/a.png", 1)]
        _, payload = self.api.calls[-1]
        assert payload["msg_type"] == 7
        assert payload["media"] == {"file_info": "FILE_INFO"}

    async def test_local_image_uploads_as_base64_file_data(self) -> None:
        raw = b"\x89PNG\r\n\x1a\n" + b"0" * 32
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as fh:
            fh.write(raw)
            path = Path(fh.name)
        expected = base64.b64encode(raw).decode("ascii")
        try:
            message = OutgoingMessage(
                segments=[
                    OutgoingSegment(
                        type="image", data={"file": str(path)}
                    )
                ]
            )
            await self.adapter.send_message(
                f"qqbot:u:{USER_OPENID}", message, is_group=False
            )
        finally:
            path.unlink(missing_ok=True)
        assert self.api.uploads == [(USER_OPENID, "", 1)]
        assert self.api.upload_bodies[-1]["file_data"] == expected
        _, payload = self.api.calls[-1]
        assert payload["msg_type"] == 7

    async def test_missing_local_image_is_skipped_silently(self) -> None:
        message = OutgoingMessage(
            segments=[
                OutgoingSegment(
                    type="image", data={"file": "/nonexistent/x.png"}
                )
            ]
        )
        result = await self.adapter.send_message(
            f"qqbot:u:{USER_OPENID}", message, is_group=False
        )
        # 富媒体不可读 → 静默跳过（不发 “[图片]” 占位文本）；整条为空则不调用 API。
        # 返回空串（而非 None）以免发送层把它当成限流失败而重试。
        assert result == ""
        assert self.api.uploads == []
        assert self.api.calls == []

    async def test_host_path_preferred_over_container_path(self) -> None:
        raw = b"\x89PNG\r\n\x1a\n" + b"1" * 16
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as fh:
            fh.write(raw)
            path = Path(fh.name)
        expected = base64.b64encode(raw).decode("ascii")
        try:
            message = OutgoingMessage(
                segments=[
                    OutgoingSegment(
                        type="image",
                        data={
                            "file": "/host/jstart/data/memes/x.png",
                            "host_path": str(path),
                        },
                    )
                ]
            )
            await self.adapter.send_message(
                f"qqbot:u:{USER_OPENID}", message, is_group=False
            )
        finally:
            path.unlink(missing_ok=True)
        assert self.api.upload_bodies[-1]["file_data"] == expected
        _, payload = self.api.calls[-1]
        assert payload["msg_type"] == 7

    async def test_media_payload_carries_reference(self) -> None:
        message = OutgoingMessage(
            segments=[
                OutgoingSegment(type="image", data={"url": "https://x/a.png"})
            ]
        )
        await self.adapter.send_message(
            f"qqbot:u:{USER_OPENID}", message, is_group=False
        )
        _, payload = self.api.calls[-1]
        assert payload["message_reference"] == {"message_id": "REFIDX_USER1"}


class TestEventMetadata(unittest.IsolatedAsyncioTestCase):
    async def test_attachment_metadata_preserved(self) -> None:
        payload = _c2c_payload()
        payload["d"]["attachments"] = [
            {
                "content_type": "image/png",
                "url": "https://x/a.png",
                "filename": "a.png",
                "size": 1234,
                "width": 100,
                "height": 50,
            }
        ]
        event = convert_message_event(payload, "qqbot:bot")
        images = [seg for seg in event.message.segments if seg.type == "image"]
        assert len(images) == 1
        assert images[0].data["filename"] == "a.png"
        assert images[0].data["size"] == 1234
        assert images[0].data["width"] == 100
        assert images[0].data["content_type"] == "image/png"


class TestWebhookMode(unittest.IsolatedAsyncioTestCase):
    async def test_start_is_noop_in_webhook_mode(self) -> None:
        api = FakeSendAPI()
        adapter = _adapter(api, qqbot_receive_mode="webhook")
        # 不配置 token manager 也能启动（Webhook 模式无需网关）
        await adapter.start()  # 不应抛异常
        assert adapter._gateway is None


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


class TestLocalMediaPathResolution(unittest.TestCase):
    """表情包/图片指令传的是容器映射路径（/host/...），需反解回宿主机路径。"""

    def test_resolves_container_mapped_path(self) -> None:
        from adapters.qqbot import bot as qqbot_bot

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "jstart/data/memes/x.jpg"
            target.parent.mkdir(parents=True)
            target.write_bytes(b"IMG")
            cfg = SimpleNamespace(container_host_home_map="/host")
            with (
                patch(
                    "core.config_view.NetworkConfig.from_global",
                    return_value=cfg,
                ),
                patch.object(Path, "home", return_value=root),
            ):
                data = qqbot_bot._read_local_media_b64(
                    "/host/jstart/data/memes/x.jpg"
                )
        self.assertEqual(base64.b64decode(data), b"IMG")
