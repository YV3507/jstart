# adapters/qqbot/api.py
"""
官方 QQ Bot OpenAPI 调用封装（基于 httpx）。

统一处理：
  - ``Authorization: QQBot <access_token>`` 鉴权头；
  - 业务错误（HTTP 200 但 body 含 ``err_code``）转 ``QQBotAPIError``；
  - 401 时作废 token 缓存，下次调用自动刷新；
  - 204 无包体返回空 dict。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ._http import make_client

if TYPE_CHECKING:
    import httpx

    from .auth import TokenManager


class QQBotAPIError(RuntimeError):
    """OpenAPI 调用失败（HTTP 错误或业务错误码）。"""

    def __init__(
        self,
        message: str,
        *,
        status: int = 0,
        err_code: int | None = None,
        trace_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.err_code = err_code
        self.trace_id = trace_id


def _media_upload_body(file_type: int, url: str, file_data: str) -> dict[str, Any]:
    """构造富媒体上传请求体：``url`` 与 ``file_data``（base64）二选一。"""
    body: dict[str, Any] = {"file_type": file_type, "srv_send_msg": False}
    if url:
        body["url"] = url
    elif file_data:
        body["file_data"] = file_data
    else:
        raise ValueError("富媒体上传需要 url 或 file_data")
    return body


class QQBotAPI:
    """OpenAPI 客户端。

    只封装当前阶段需要的最小接口集：机器人自身信息、单聊/群聊消息发送、
    富媒体上传。其余接口可通过 ``request()`` 直接调用。
    """

    def __init__(
        self,
        token_manager: TokenManager,
        *,
        api_base: str,
        client: httpx.AsyncClient | None = None,
        timeout: float = 20.0,
    ) -> None:
        self._token_manager = token_manager
        self._api_base = api_base.rstrip("/")
        self._client = client
        self._timeout = timeout

    @property
    def client(self) -> httpx.AsyncClient:
        """惰性创建 HTTP 客户端（调用方负责关闭）。"""
        if self._client is None:
            self._client = make_client()
        return self._client

    async def request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """发起一次 OpenAPI 请求并返回解析后的 JSON。"""
        token = await self._token_manager.get_token()
        response = await self.client.request(
            method,
            f"{self._api_base}{path}",
            json=json_body,
            headers={
                "Authorization": f"QQBot {token}",
                "Content-Type": "application/json; charset=utf-8",
            },
            timeout=self._timeout,
        )
        if response.status_code == 401:
            await self._token_manager.invalidate()
        if response.status_code == 204:
            return {}
        if response.status_code >= 400:
            raise QQBotAPIError(
                f"HTTP {response.status_code}: {response.text[:200]}",
                status=response.status_code,
            )
        data: dict[str, Any] = response.json() if response.content else {}
        err_code = data.get("err_code")
        if err_code:
            raise QQBotAPIError(
                str(data.get("message") or "OpenAPI 调用失败"),
                status=response.status_code,
                err_code=int(err_code),
                trace_id=str(data.get("trace_id") or ""),
            )
        return data

    async def get_self(self) -> dict[str, Any]:
        """获取机器人自身信息（GET /users/@me）。"""
        return await self.request("GET", "/users/@me")

    async def send_c2c_message(
        self, user_openid: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """发送单聊消息（POST /v2/users/{openid}/messages）。"""
        return await self.request(
            "POST", f"/v2/users/{user_openid}/messages", json_body=payload
        )

    async def send_c2c_input_notify(
        self, user_openid: str, *, seconds: int = 5
    ) -> dict[str, Any]:
        """发送「输入中」状态（仅单聊；msg_type=6 + input_notify）。"""
        return await self.request(
            "POST",
            f"/v2/users/{user_openid}/messages",
            json_body={
                "msg_type": 6,
                "input_notify": {
                    "input_type": 1,
                    "input_second": max(1, int(seconds)),
                },
            },
        )

    async def send_group_message(
        self, group_openid: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """发送群聊消息（POST /v2/groups/{group_openid}/messages）。"""
        return await self.request(
            "POST", f"/v2/groups/{group_openid}/messages", json_body=payload
        )

    async def upload_c2c_media(
        self,
        user_openid: str,
        url: str = "",
        *,
        file_type: int = 1,
        file_data: str = "",
    ) -> dict[str, Any]:
        """上传单聊富媒体，返回含 ``file_info`` 的响应（file_info 有 ttl）。

        ``url``（公网可访问地址）与 ``file_data``（base64，本地文件）二选一。
        """
        return await self.request(
            "POST",
            f"/v2/users/{user_openid}/files",
            json_body=_media_upload_body(file_type, url, file_data),
        )

    async def upload_group_media(
        self,
        group_openid: str,
        url: str = "",
        *,
        file_type: int = 1,
        file_data: str = "",
    ) -> dict[str, Any]:
        """上传群聊富媒体（群与单聊的上传通道互不通用）。"""
        return await self.request(
            "POST",
            f"/v2/groups/{group_openid}/files",
            json_body=_media_upload_body(file_type, url, file_data),
        )


__all__ = ["QQBotAPI", "QQBotAPIError"]
