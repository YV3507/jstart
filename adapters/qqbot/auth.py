# adapters/qqbot/auth.py
"""
官方 QQ Bot 凭证管理：AppID/AppSecret → access_token。

OpenAPI 调用使用 ``Authorization: QQBot <access_token>``；token 有效期
默认 7200s，有效期内重复获取返回同一值。本模块提供：

1. ``fetch_access_token()``：调用 /app/getAppAccessToken 换取 token；
2. ``TokenManager``：缓存 + 单飞（并发只发一次请求）+ 提前刷新，
   默认在过期前 60s 刷新，避免边界时刻鉴权失败。
"""

from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING

from ._http import make_client

if TYPE_CHECKING:
    from collections.abc import Callable

    import httpx

TOKEN_PATH = "/app/getAppAccessToken"
DEFAULT_EXPIRES_IN = 7200
DEFAULT_REFRESH_MARGIN = 60


class QQBotAuthError(RuntimeError):
    """access_token 获取/刷新失败。"""


async def fetch_access_token(
    client: httpx.AsyncClient,
    api_base: str,
    app_id: str,
    client_secret: str,
) -> tuple[str, int]:
    """向开放平台换取 access_token，返回 ``(token, expires_in_seconds)``。"""
    url = f"{api_base.rstrip('/')}{TOKEN_PATH}"
    response = await client.post(
        url,
        json={"appId": app_id, "clientSecret": client_secret},
        timeout=10.0,
    )
    response.raise_for_status()
    data = response.json()
    token = str(data.get("access_token") or "")
    if not token:
        raise QQBotAuthError(
            "获取 access_token 失败: "
            f"code={data.get('code')} message={data.get('message')}"
        )
    return token, int(data.get("expires_in") or DEFAULT_EXPIRES_IN)


class TokenManager:
    """access_token 缓存与刷新。

    ``asyncio.Lock`` 保证并发调用只触发一次网络请求（单飞）；
    ``refresh_margin`` 让 token 在真正过期前提前刷新。
    """

    def __init__(
        self,
        app_id: str,
        client_secret: str,
        api_base: str,
        *,
        client: httpx.AsyncClient | None = None,
        refresh_margin: int = DEFAULT_REFRESH_MARGIN,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._app_id = app_id
        self._client_secret = client_secret
        self._api_base = api_base
        self._client = client
        self._refresh_margin = refresh_margin
        self._clock = clock
        self._lock = asyncio.Lock()
        self._token: str | None = None
        self._expires_at: float = 0.0

    @property
    def client(self) -> httpx.AsyncClient:
        """惰性创建 HTTP 客户端（调用方负责在生命周期结束时关闭）。"""
        if self._client is None:
            self._client = make_client()
        return self._client

    async def get_token(self) -> str:
        """返回可用 token；过期或临近过期时自动刷新。"""
        if self._is_fresh():
            return self._token or ""
        async with self._lock:
            if self._is_fresh():
                return self._token or ""
            token, expires_in = await fetch_access_token(
                self.client, self._api_base, self._app_id, self._client_secret
            )
            self._token = token
            self._expires_at = self._clock() + expires_in
            return token

    async def invalidate(self) -> None:
        """作废当前 token（例如 OpenAPI 返回 401 时调用）。"""
        async with self._lock:
            self._token = None
            self._expires_at = 0.0

    def _is_fresh(self) -> bool:
        if not self._token:
            return False
        return self._clock() < self._expires_at - self._refresh_margin


__all__ = [
    "DEFAULT_EXPIRES_IN",
    "DEFAULT_REFRESH_MARGIN",
    "QQBotAuthError",
    "TokenManager",
    "fetch_access_token",
]
