# adapters/qqbot/webhook.py
"""
官方 QQ Bot Webhook 接入。

开放平台通过 HTTPS 回调推送事件（WebSocket 的替代方式，二者二选一）：

  - 回调地址验证：平台发送 ``op=13`` 请求，body 含 ``plain_token`` / ``event_ts``，
    服务端用 AppSecret 派生 ed25519 私钥对 ``event_ts + plain_token`` 签名并回包；
  - 事件回调：请求头带 ``X-Signature-Ed25519`` / ``X-Signature-Timestamp``，
    对 ``timestamp + body`` 验签通过后按 WebSocket dispatch 处理，回包 ``{"op": 12}``。

AppSecret → ed25519 seed 的派生与官方示例一致：把 AppSecret 反复拼接至 32 字节。

文档：https://bot.q.qq.com/wiki/develop/api-v2/dev-prepare/event-emit/webhook.html
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from utils.infra.logger import logger

if TYPE_CHECKING:
    from .bot import QQBotAdapter

OP_DISPATCH = 0
OP_HTTP_CALLBACK_ACK = 12
OP_VALIDATION = 13

SIGNATURE_HEADER = "X-Signature-Ed25519"
TIMESTAMP_HEADER = "X-Signature-Timestamp"
ED25519_SEED_SIZE = 32


class WebhookVerificationError(RuntimeError):
    """Webhook 验签失败。"""


def seed_bytes(secret: str) -> bytes:
    """把 AppSecret 反复拼接至 32 字节，作为 ed25519 私钥种子。"""
    if not secret:
        raise ValueError("QQBot Webhook 需要 AppSecret")
    seed = secret
    while len(seed) < ED25519_SEED_SIZE:
        seed = seed * 2
    return seed[:ED25519_SEED_SIZE].encode("utf-8")


def private_key(secret: str) -> Ed25519PrivateKey:
    """由 AppSecret 派生 ed25519 私钥。"""
    return Ed25519PrivateKey.from_private_bytes(seed_bytes(secret))


def public_key(secret: str) -> Ed25519PublicKey:
    """由 AppSecret 派生 ed25519 公钥（供验签）。"""
    return private_key(secret).public_key()


def sign_text(secret: str, message: str) -> str:
    """对字符串签名，返回十六进制签名。"""
    return private_key(secret).sign(message.encode("utf-8")).hex()


def validation_response(secret: str, plain_token: str, event_ts: str) -> dict[str, str]:
    """回调地址验证的响应体：签名内容为 ``event_ts + plain_token``。"""
    if not plain_token or not event_ts:
        raise WebhookVerificationError("回调验证请求缺少 plain_token / event_ts")
    return {
        "plain_token": plain_token,
        "signature": sign_text(secret, f"{event_ts}{plain_token}"),
    }


def verify_signature(
    secret: str, timestamp: str, body: bytes, signature_hex: str
) -> bool:
    """校验事件回调签名：签名内容为 ``timestamp + body``。"""
    if not (timestamp and signature_hex):
        return False
    try:
        signature = bytes.fromhex(signature_hex)
    except ValueError:
        return False
    try:
        public_key(secret).verify(signature, f"{timestamp}".encode() + body)
    except InvalidSignature:
        return False
    return True


class QQBotWebhookHandler:
    """把 Webhook 回调转换为适配器可消费的 dispatch 载荷。"""

    def __init__(
        self,
        adapter: QQBotAdapter,
        secret: str,
        *,
        verify: bool = True,
    ) -> None:
        self._adapter = adapter
        self._secret = secret
        self._verify = verify

    async def handle(
        self, body: bytes, headers: Mapping[str, str]
    ) -> JSONResponse:
        """处理一次回调请求，返回 JSON 响应。"""
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return JSONResponse({"error": "invalid payload"}, status_code=400)
        if not isinstance(payload, Mapping):
            return JSONResponse({"error": "invalid payload"}, status_code=400)

        op = payload.get("op")
        if op == OP_VALIDATION:
            return await self._handle_validation(payload)

        if self._verify:
            timestamp = str(headers.get(TIMESTAMP_HEADER) or "")
            signature = str(headers.get(SIGNATURE_HEADER) or "")
            try:
                valid = verify_signature(self._secret, timestamp, body, signature)
            except ValueError:
                valid = False
            if not valid:
                logger.warning("QQBot Webhook 验签失败（%s）", headers.get(TIMESTAMP_HEADER))
                return JSONResponse({"error": "invalid signature"}, status_code=401)

        event_type = str(payload.get("t") or "")
        if payload.get("op") == OP_DISPATCH and event_type:
            try:
                await self._adapter.dispatch_payload(dict(payload))
            except Exception as exc:
                # 单事件失败不应触发平台重试风暴，记录后仍回 ACK
                logger.error("QQBot Webhook 事件处理失败：%s", exc, exc_info=True)
        return JSONResponse({"op": OP_HTTP_CALLBACK_ACK})

    async def _handle_validation(self, payload: Mapping[str, Any]) -> JSONResponse:
        data = payload.get("d")
        if not isinstance(data, Mapping):
            return JSONResponse({"error": "invalid payload"}, status_code=400)
        if not self._secret:
            logger.error("QQBot Webhook 收到回调验证，但未配置 AppSecret")
            return JSONResponse({"error": "not configured"}, status_code=500)
        try:
            return JSONResponse(
                validation_response(
                    self._secret,
                    str(data.get("plain_token") or ""),
                    str(data.get("event_ts") or ""),
                )
            )
        except WebhookVerificationError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)


def split_mount_path(path: str) -> tuple[str, str]:
    """把 ``/qqbot/webhook`` 拆成 (``/qqbot``, ``/webhook``) 供 ASGI 挂载。"""
    prefix, sep, route = path.rpartition("/")
    if not sep:
        return "", f"/{path.lstrip('/')}"
    return prefix, f"/{route}"


def build_webhook_app(
    handler: QQBotWebhookHandler, path: str = "/qqbot/webhook"
) -> tuple[FastAPI, str, str]:
    """构造只含一个 POST 回调路由的 FastAPI 子应用。

    Returns:
        (app, mount_prefix, route_path)；调用方把 app 挂到 mount_prefix 上。
    """
    mount_prefix, route_path = split_mount_path(path)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.post(route_path)
    async def _qqbot_callback(request: Request) -> JSONResponse:
        body = await request.body()
        return await handler.handle(body, request.headers)

    return app, mount_prefix, route_path


__all__ = [
    "SIGNATURE_HEADER",
    "TIMESTAMP_HEADER",
    "QQBotWebhookHandler",
    "WebhookVerificationError",
    "build_webhook_app",
    "private_key",
    "public_key",
    "seed_bytes",
    "sign_text",
    "split_mount_path",
    "validation_response",
    "verify_signature",
]
