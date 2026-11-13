# tests/adapters/test_qqbot_webhook.py
"""QQBot Webhook 接入测试：ed25519 验签、回调验证与事件派发。"""

import json
import unittest

from fastapi.testclient import TestClient

from adapters.qqbot.webhook import (
    QQBotWebhookHandler,
    build_webhook_app,
    seed_bytes,
    sign_text,
    split_mount_path,
    validation_response,
    verify_signature,
)

SECRET = "DG5g3B4j9X2KOErG"
PLAIN_TOKEN = "Arq0D5A61EgUu4OxUvOp"
EVENT_TS = "1725442341"
EXPECTED_SIGNATURE = (
    "87befc99c42c651b3aac0278e71ada338433ae26fcb24307bdc5ad38c1adc2d0"
    "1bcfcadc0842edac85e85205028a1132afe09280305f13aa6909ffc2d652c706"
)


class FakeAdapter:
    def __init__(self) -> None:
        self.payloads: list[dict] = []

    async def dispatch_payload(self, payload: dict) -> None:
        self.payloads.append(payload)


def _signed_headers(secret: str, body: bytes, timestamp: str = "1700000000") -> dict:
    return {
        "X-Signature-Ed25519": sign_text(secret, f"{timestamp}" + body.decode("utf-8")),
        "X-Signature-Timestamp": timestamp,
    }


class TestEd25519(unittest.TestCase):
    def test_seed_derivation_matches_doc(self) -> None:
        # AppSecret 反复拼接至 32 字节
        assert len(seed_bytes(SECRET)) == 32
        assert seed_bytes(SECRET).startswith(SECRET.encode())

    def test_validation_signature_matches_official_example(self) -> None:
        response = validation_response(SECRET, PLAIN_TOKEN, EVENT_TS)
        assert response["plain_token"] == PLAIN_TOKEN
        assert response["signature"] == EXPECTED_SIGNATURE

    def test_verify_signature_roundtrip(self) -> None:
        body = b'{"op":0,"t":"C2C_MESSAGE_CREATE","d":{}}'
        headers = _signed_headers(SECRET, body)
        assert (
            verify_signature(
                SECRET,
                headers["X-Signature-Timestamp"],
                body,
                headers["X-Signature-Ed25519"],
            )
            is True
        )
        assert (
            verify_signature(
                SECRET,
                headers["X-Signature-Timestamp"],
                body + b" ",
                headers["X-Signature-Ed25519"],
            )
            is False
        )

    def test_verify_rejects_bad_hex(self) -> None:
        assert verify_signature(SECRET, "1700000000", b"{}", "zz") is False
        assert verify_signature(SECRET, "", b"{}", "00" * 64) is False


class TestWebhookHandler(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.adapter = FakeAdapter()
        self.handler = QQBotWebhookHandler(self.adapter, SECRET)

    async def test_validation_request(self) -> None:
        body = json.dumps(
            {"d": {"plain_token": PLAIN_TOKEN, "event_ts": EVENT_TS}, "op": 13}
        ).encode()
        response = await self.handler.handle(body, {})
        assert response.status_code == 200
        payload = json.loads(response.body)
        assert payload["signature"] == EXPECTED_SIGNATURE

    async def test_signed_event_dispatched(self) -> None:
        body = json.dumps(
            {
                "op": 0,
                "t": "C2C_MESSAGE_CREATE",
                "d": {"id": "EV1", "content": "hi"},
            }
        ).encode()
        headers = _signed_headers(SECRET, body)
        response = await self.handler.handle(body, headers)
        assert response.status_code == 200
        assert json.loads(response.body) == {"op": 12}
        assert len(self.adapter.payloads) == 1
        assert self.adapter.payloads[0]["t"] == "C2C_MESSAGE_CREATE"

    async def test_bad_signature_rejected(self) -> None:
        body = b'{"op":0,"t":"C2C_MESSAGE_CREATE","d":{"id":"EV1"}}'
        response = await self.handler.handle(body, {})
        assert response.status_code == 401
        assert self.adapter.payloads == []

    async def test_invalid_json_rejected(self) -> None:
        response = await self.handler.handle(b"not-json", {})
        assert response.status_code == 400

    async def test_dispatch_error_still_acked(self) -> None:
        class BrokenAdapter:
            async def dispatch_payload(self, payload: dict) -> None:
                raise RuntimeError("boom")

        handler = QQBotWebhookHandler(BrokenAdapter(), SECRET)
        body = json.dumps({"op": 0, "t": "C2C_MESSAGE_CREATE", "d": {"id": "E"}}).encode()
        response = await handler.handle(body, _signed_headers(SECRET, body))
        assert response.status_code == 200


class TestWebhookApp(unittest.TestCase):
    def test_split_mount_path(self) -> None:
        assert split_mount_path("/qqbot/webhook") == ("/qqbot", "/webhook")
        assert split_mount_path("/webhook") == ("", "/webhook")

    def test_validation_endpoint(self) -> None:
        handler = QQBotWebhookHandler(FakeAdapter(), SECRET)
        app, prefix, route = build_webhook_app(handler, "/qqbot/webhook")
        assert (prefix, route) == ("/qqbot", "/webhook")
        with TestClient(app) as client:
            response = client.post(
                route,
                json={"d": {"plain_token": PLAIN_TOKEN, "event_ts": EVENT_TS}, "op": 13},
            )
        assert response.status_code == 200
        assert response.json()["signature"] == EXPECTED_SIGNATURE
