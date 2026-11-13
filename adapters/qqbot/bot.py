# adapters/qqbot/bot.py
"""
官方 QQ Bot 适配器（BotProtocol 实现，HTTP 发送侧）。

本文件只负责「事件循环之外的发送/查询能力」，不持有 WebSocket 连接；
网关连接与事件分发在后续阶段实现（adapters/qqbot/gateway.py）。

身份约定：发送目标为命名空间 ID（``qqbot:u:<openid>`` /
``qqbot:g:<group_openid>``），进入 OpenAPI 前用 raw_id() 还原为裸 openid。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import httpx

from base.bot_protocol import (
    CAP_SEND_MEDIA,
    CAP_SEND_REPLY,
    CAP_SEND_TEXT,
    BotSelf,
)
from base.identity import PLATFORM_QQBOT, make_bot_id, raw_id

from .api import QQBotAPI, QQBotAPIError
from .auth import TokenManager
from .message import (
    build_media_payload,
    build_text_payload,
    first_media_url,
    outgoing_message_to_text,
)

if TYPE_CHECKING:
    from base.message import IncomingMessage, OutgoingMessage


class QQBotAdapter:
    """官方 QQ Bot 的 BotProtocol 实现（HTTP 侧）。

    Args:
        cfg: ``QQBotConfig`` 视图（读取 qqbot_* 字段）。
        api: 可注入的 ``QQBotAPI``（测试用；注入后不再创建 token/HTTP 客户端）。
        token_manager: 可注入的 ``TokenManager``。
        client: 复用的 ``httpx.AsyncClient``；为空时由本实例创建并在 close() 关闭。
    """

    platform = PLATFORM_QQBOT

    def __init__(
        self,
        cfg: Any,
        *,
        api: QQBotAPI | None = None,
        token_manager: TokenManager | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._cfg = cfg
        self._api = api
        self._token_manager = token_manager
        self._client = client
        self._owns_client = False
        if self._api is None:
            if self._client is None:
                self._client = httpx.AsyncClient()
                self._owns_client = True
            if self._token_manager is None:
                self._token_manager = TokenManager(
                    str(getattr(cfg, "qqbot_app_id", "") or ""),
                    str(getattr(cfg, "qqbot_app_secret", "") or ""),
                    str(getattr(cfg, "qqbot_api_base", "") or ""),
                    client=self._client,
                )
            self._api = QQBotAPI(
                self._token_manager,
                api_base=str(getattr(cfg, "qqbot_api_base", "") or ""),
                client=self._client,
            )
        capabilities = {CAP_SEND_TEXT, CAP_SEND_REPLY}
        if bool(getattr(cfg, "qqbot_media_enable", True)):
            capabilities.add(CAP_SEND_MEDIA)
        self.capabilities = frozenset(capabilities)

    # ── 身份 ────────────────────────────────────────────────────────

    @property
    def self_id(self) -> str:
        """机器人自身命名空间 ID（``qqbot:bot``）。"""
        return make_bot_id(PLATFORM_QQBOT)

    async def get_self_info(self) -> BotSelf:
        """返回机器人自身信息（不发起网络请求，避免启动期依赖平台）。"""
        return BotSelf(user_id=self.self_id, nickname="官方QQBot")

    # ── 发送 ────────────────────────────────────────────────────────

    async def send_message(
        self,
        target: str,
        message: OutgoingMessage | str,
        is_group: bool = False,
        reply_to: str | int | None = None,
    ) -> str | None:
        """发送单聊/群聊消息，返回平台消息 id。

        Args:
            target: 命名空间目标 ID（qqbot:u:<openid> / qqbot:g:<group_openid>）。
            message: 出站消息；富媒体优先，纯文本降级。
            is_group: 是否为群聊。
            reply_to: 被动回复使用的原始 msg_id（事件 id）；为空则为主动消息。
        """
        openid = raw_id(target) if target else ""
        if not openid:
            raise ValueError("QQBot 发送目标为空")

        msg_id = str(reply_to) if reply_to else None
        payload = await self._build_payload(openid, message, is_group, msg_id)
        if payload is None:
            return None

        if is_group:
            response = await self._api.send_group_message(openid, payload)
        else:
            response = await self._api.send_c2c_message(openid, payload)
        return str(response.get("id") or "")

    async def _build_payload(
        self,
        openid: str,
        message: OutgoingMessage | str,
        is_group: bool,
        msg_id: str | None,
    ) -> dict[str, Any] | None:
        """构造发送载荷：优先富媒体，其次纯文本；无内容返回 None。"""
        media_url = first_media_url(message)
        if media_url and bool(getattr(self._cfg, "qqbot_media_enable", True)):
            upload = (
                self._api.upload_group_media(openid, media_url)
                if is_group
                else self._api.upload_c2c_media(openid, media_url)
            )
            uploaded = await upload
            file_info = str(uploaded.get("file_info") or "")
            if file_info:
                return build_media_payload(file_info, msg_id=msg_id)
        text = outgoing_message_to_text(message)
        if not text:
            return None
        if msg_id is None and not bool(
            getattr(self._cfg, "qqbot_active_messages", False)
        ):
            raise QQBotAPIError(
                "QQBot 主动消息未开启（配置 qqbot_active_messages=true 后可用）"
            )
        return build_text_payload(text, msg_id=msg_id)

    # ── 不支持的能力（官方无对应 OpenAPI） ──────────────────────────

    async def send_forward(self, target: str, nodes: Any, is_group: bool = False):
        """官方不支持合并转发，返回 None。"""

    async def get_message(self, message_id: str) -> IncomingMessage | None:
        """官方没有 get_msg 查询接口，引用内容已在事件内嵌。"""
        return None

    async def get_forward_message(self, message_id: str) -> list[Any] | None:
        """官方没有合并转发查询接口。"""
        return None

    async def send_poke(self, target: str, user_id: str, is_group: bool = False) -> bool:
        """官方不支持戳一戳。"""
        return False

    async def call_api(self, action: str, **params: Any) -> Any:
        """兼容旧调用面的逃生口；仅支持少量查询动作。"""
        if action in ("get_login_info", "get_self_info"):
            info = await self.get_self_info()
            return {"user_id": info.user_id, "nickname": info.nickname}
        return {"error": f"unsupported action: {action}"}

    # ── 生命周期 ────────────────────────────────────────────────────

    async def close(self) -> None:
        """关闭本实例持有的 HTTP 客户端。"""
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None


__all__ = ["QQBotAdapter"]
