# adapters/qqbot/bot.py
"""
官方 QQ Bot 适配器（BotProtocol 实现）。

本文件负责发送/查询能力，并持有 WebSocket 网关长连接与事件分发
（网关协议细节见 ``adapters/qqbot/gateway.py``）：收到消息事件后去重、
转换为 ``MessageEvent`` 并交给 ``on_message_callback``。

身份约定：发送目标为命名空间 ID（``qqbot:u:<openid>`` /
``qqbot:g:<group_openid>``），进入 OpenAPI 前用 raw_id() 还原为裸 openid。
"""

from __future__ import annotations

import base64
import contextlib
from pathlib import Path
from typing import TYPE_CHECKING, Any

from cachetools import TTLCache

from base.bot_protocol import (
    CAP_SEND_MEDIA,
    CAP_SEND_REPLY,
    CAP_SEND_TEXT,
    BotSelf,
)
from base.identity import PLATFORM_QQBOT, make_bot_id, raw_id, short_id
from utils.infra.logger import logger

from ._http import make_client
from .api import QQBotAPI, QQBotAPIError
from .auth import TokenManager
from .event import (
    EVENT_C2C_MESSAGE_CREATE,
    GROUP_MESSAGE_EVENTS,
    QQBotEventError,
    convert_message_event,
    message_scene_ext,
)
from .gateway import GatewayClient
from .message import (
    CQ_NATIVE_PARSERS,
    build_media_payload,
    build_reference,
    build_text_payload,
    first_media_segment,
    outgoing_message_to_text,
)
from .queue import SendQueue

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_MAX_MEDIA_BYTES = 10 * 1024 * 1024


def _resolve_local_media_path(location: str) -> Path | None:
    """把富媒体路径解析为宿主机真实文件路径。

    业务层（表情包/Mermaid）给的是「容器映射路径」（如 ``/host/jstart/...``，
    供 NapCat 容器读取）；官方 QQ Bot 与服务端同机，需要按
    ``container_host_home_map`` 反解回宿主机路径才能读到文件。
    """
    candidates = [Path(location), _PROJECT_ROOT / location]
    try:
        from core.config_view import NetworkConfig

        mapping = str(
            getattr(NetworkConfig.from_global(), "container_host_home_map", "") or ""
        )
    except Exception:
        mapping = ""
    text = str(location)
    if mapping and text.startswith(mapping):
        suffix = text[len(mapping):].lstrip("/")
        if suffix:
            candidates.append(Path.home() / suffix)
    for path in candidates:
        if path.is_file():
            return path
    return None


def _read_local_media_b64(location: str) -> str:
    """读取本地富媒体文件并 base64 编码（官方上传接口的 ``file_data``）。"""
    path = _resolve_local_media_path(location)
    if path is None:
        return ""
    data = path.read_bytes()
    if not data or len(data) > _MAX_MEDIA_BYTES:
        return ""
    return base64.b64encode(data).decode("ascii")


if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    import httpx

    from base.events import MessageEvent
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

    cq_native_parsers = CQ_NATIVE_PARSERS
    """CQ 码解析字典：官方无对应能力的类型返回 None（发送前丢弃）。"""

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
        self.on_message_callback: (
            Callable[[MessageEvent, QQBotAdapter], Awaitable[None]] | None
        ) = None
        self._gateway: GatewayClient | None = None
        # 事件去重（同一 msg_id 可能重复推送）与被动回复上下文（5 分钟窗口）
        self._dedup: TTLCache = TTLCache(maxsize=2000, ttl=600)
        self._recent_reply_ids: TTLCache = TTLCache(maxsize=1024, ttl=300)
        self._recent_msg_idx: TTLCache = TTLCache(maxsize=1024, ttl=300)
        self._seq_counts: TTLCache = TTLCache(maxsize=1024, ttl=300)
        self._passive_limit = max(
            1, int(getattr(cfg, "qqbot_passive_reply_max", 5) or 5)
        )
        self._send_queue = SendQueue(
            max_per_minute=int(getattr(cfg, "qqbot_rate_limit_qpm", 0) or 0),
            queue_size=int(getattr(cfg, "qqbot_send_queue_size", 100) or 100),
        )
        if self._api is None:
            if self._client is None:
                self._client = make_client()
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

        msg_id = str(reply_to) if reply_to not in (None, "", 0) else None
        if msg_id is None:
            msg_id = self._recent_reply_id(openid, is_group)
        msg_seq = self._next_seq(msg_id) if msg_id else 1
        if msg_id is not None and msg_seq is None:
            if not bool(getattr(self._cfg, "qqbot_active_messages", False)):
                raise QQBotAPIError(
                    "QQBot 被动回复次数已达上限，且未开启主动消息"
                )
            msg_id, msg_seq = None, 1
        reference = self._reply_reference(openid, is_group, msg_id, msg_seq)
        queue_key = f"{'g' if is_group else 'u'}:{openid}"
        async with self._send_queue.slot(
            queue_key, rate_limited=msg_id is None
        ):
            payload = await self._build_payload(
                openid, message, is_group, msg_id, msg_seq, reference
            )
            if payload is None:
                # 富媒体不可读且无剩余文本：静默跳过（返回空串视为已处理，
                # 避免发送层把 None 当作限流失败而重试 45 秒）。
                logger.debug(
                    "QQBot 无有效内容可发送，已跳过: %s", short_id(target)
                )
                return ""

            if is_group:
                response = await self._api.send_group_message(openid, payload)
            else:
                response = await self._api.send_c2c_message(openid, payload)
        logger.info(
            "QQBot | [send.%s]: → %s msg_type=%s passive=%s seq=%s id=%s",
            "group" if is_group else "private",
            short_id(target),
            payload.get("msg_type"),
            msg_id is not None,
            msg_seq if msg_id else "-",
            response.get("id") or "",
        )
        return str(response.get("id") or "")

    async def send_typing(self, target: str, *, seconds: float = 5.0) -> bool:
        """发送「输入中」指示（仅官方单聊支持；群聊或失败返回 False）。

        尽力而为：失败只记 debug，不影响随后的正式发送。
        """
        if not target or target.startswith("qqbot:g:"):
            return False
        try:
            await self._api.send_c2c_input_notify(
                raw_id(target), seconds=max(1, round(seconds))
            )
            return True
        except Exception as exc:
            logger.debug("QQBot 输入中指示发送失败（忽略）：%s", exc)
            return False

    def _reply_reference(
        self,
        openid: str,
        is_group: bool,
        msg_id: str | None,
        msg_seq: int,
    ) -> dict[str, str] | None:
        """被动回复第一段附带引用（message_reference 取用户消息的 msg_idx）。"""
        if msg_id is None or msg_seq != 1:
            return None
        if not bool(getattr(self._cfg, "qqbot_quote_reply", True)):
            return None
        key = f"{'g' if is_group else 'u'}:{openid}"
        # 仅当被动回复的就是「最近记录的这条事件」时才引用，避免显式
        # reply_to 指向其它消息时错引当前会话的最新消息。
        if str(self._recent_reply_ids.get(key) or "") != msg_id:
            return None
        msg_idx = str(self._recent_msg_idx.get(key) or "")
        return build_reference(msg_idx) if msg_idx else None

    async def _build_payload(
        self,
        openid: str,
        message: OutgoingMessage | str,
        is_group: bool,
        msg_id: str | None,
        msg_seq: int,
        reference: dict[str, str] | None = None,
    ) -> dict[str, Any] | None:
        """构造发送载荷：优先富媒体，其次纯文本；无内容返回 None。"""
        media_location, file_type = first_media_segment(message)
        if media_location and bool(getattr(self._cfg, "qqbot_media_enable", True)):
            file_info = await self._upload_media(
                openid, is_group, media_location, file_type
            )
            if file_info:
                return build_media_payload(
                    file_info,
                    msg_id=msg_id,
                    msg_seq=msg_seq,
                    reference=reference,
                )
        text = outgoing_message_to_text(message, include_media_placeholders=False)
        if not text:
            return None
        if msg_id is None and not bool(
            getattr(self._cfg, "qqbot_active_messages", False)
        ):
            raise QQBotAPIError(
                "QQBot 主动消息未开启（配置 qqbot_active_messages=true 后可用）"
            )
        return build_text_payload(
            text, msg_id=msg_id, msg_seq=msg_seq, reference=reference
        )

    async def _upload_media(
        self, openid: str, is_group: bool, location: str, file_type: int
    ) -> str:
        """上传富媒体并返回 ``file_info``；失败返回空串（调用方降级文本）。"""
        try:
            if location.startswith(("http://", "https://")):
                upload = (
                    self._api.upload_group_media(
                        openid, location, file_type=file_type
                    )
                    if is_group
                    else self._api.upload_c2c_media(
                        openid, location, file_type=file_type
                    )
                )
            else:
                file_data = _read_local_media_b64(location)
                if not file_data:
                    # 图片可能还在后台渲染（Mermaid）或已被清理：静默跳过，
                    # 由调用方决定是否发送剩余文本，不降级成 “[图片]” 占位。
                    logger.debug(f"QQBot 富媒体本地文件不可读，跳过: {location}")
                    return ""
                upload = (
                    self._api.upload_group_media(
                        openid, file_type=file_type, file_data=file_data
                    )
                    if is_group
                    else self._api.upload_c2c_media(
                        openid, file_type=file_type, file_data=file_data
                    )
                )
            uploaded = await upload
            return str(uploaded.get("file_info") or "")
        except (OSError, ValueError, QQBotAPIError) as exc:
            logger.debug(f"QQBot 富媒体上传失败，跳过: {location}: {exc}")
            return ""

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

    # ── 在线状态 ────────────────────────────────────────────────────

    @property
    def online(self) -> bool:
        """是否已连上网关并完成鉴权（Webhook 模式恒为 False）。"""
        gateway = self._gateway
        return bool(gateway is not None and gateway.ready)

    def status(self) -> dict[str, Any]:
        """返回供 WebUI / 健康检查使用的连接状态快照。"""
        gateway = self._gateway
        return {
            "enabled": True,
            "mode": str(getattr(self._cfg, "qqbot_receive_mode", "websocket") or "websocket"),
            "online": self.online,
            "connected": bool(gateway is not None and gateway.connected),
            "ready": bool(gateway is not None and gateway.ready),
            "self_id": self.self_id,
        }

    # ── 网关生命周期 ────────────────────────────────────────────────

    async def start(self) -> None:
        """启动 WebSocket 网关长连接（阻塞至 stop() 或任务取消）。

        ``qqbot_receive_mode=webhook`` 时不需要长连接，直接返回。
        """
        if str(getattr(self._cfg, "qqbot_receive_mode", "websocket") or "") == "webhook":
            logger.info("QQBot 使用 Webhook 接收事件，跳过 WebSocket 网关")
            return
        if self._gateway is not None:
            raise RuntimeError("QQBot 网关已在运行")
        if self._token_manager is None:
            raise RuntimeError("QQBot 未配置 token manager，无法连接网关")
        intents = int(getattr(self._cfg, "qqbot_intents", 0) or 0)
        shard_count = max(1, int(getattr(self._cfg, "qqbot_shard_count", 1) or 1))
        shard_index = int(getattr(self._cfg, "qqbot_shard_index", 0) or 0)
        self._gateway = GatewayClient(
            self._api,
            token_provider=self._token_manager.get_token,
            intents=intents,
            shard=(shard_index, shard_count),
            on_dispatch=self._on_gateway_event,
        )
        try:
            await self._gateway.run()
        finally:
            self._gateway = None

    async def _on_gateway_event(self, payload: dict[str, Any]) -> None:
        """网关 dispatch 入口（转发到 ``dispatch_payload``）。"""
        await self.dispatch_payload(payload)

    async def dispatch_payload(self, payload: dict[str, Any]) -> None:
        """处理一条 dispatch 载荷（WebSocket 与 Webhook 共用）。"""
        event_type = str(payload.get("t") or "")
        data = payload.get("d")
        if not isinstance(data, dict):
            return
        if (
            event_type not in GROUP_MESSAGE_EVENTS
            and event_type != EVENT_C2C_MESSAGE_CREATE
        ):
            return
        event_id = str(data.get("id") or "")
        if not event_id:
            return
        dedup_key = f"{event_type}:{event_id}"
        if dedup_key in self._dedup:
            logger.debug("QQBot 重复事件已忽略：%s", dedup_key)
            return
        self._dedup[dedup_key] = True
        self._remember_reply_target(event_type, data, event_id)
        try:
            event = convert_message_event(payload, self.self_id)
        except QQBotEventError as exc:
            logger.warning("QQBot 事件转换失败：%s", exc)
            return
        # 接收日志：昵称 + 裁断标识（裁断本身即去敏），与微信桥接同级别。
        scope = "group" if event.is_group else "private"
        who = f"{event.user_name}({short_id(event.user_id)})" if event.user_name else short_id(event.user_id)
        where = f" in {short_id(event.group_id)}" if event.is_group else ""
        text = (event.raw_text or "")[:60]
        quoted = f" '{text}'" if text else ""
        logger.success(f"QQBot | [{scope}.message]: {who}{where}{quoted}")
        callback = self.on_message_callback
        if callback is None:
            logger.debug("QQBot 未注册消息回调，忽略事件 %s", event_type)
            return
        await callback(event, self)

    def _remember_reply_target(
        self, event_type: str, data: dict[str, Any], event_id: str
    ) -> None:
        """记录最近事件 id 与 msg_idx，供同会话后续发送复用被动回复/引用。"""
        scene_ext = message_scene_ext(data)
        if event_type == EVENT_C2C_MESSAGE_CREATE:
            openid = str((data.get("author") or {}).get("user_openid") or "")
            key = f"u:{openid}"
        else:
            openid = str(data.get("group_openid") or "")
            key = f"g:{openid}"
        if openid:
            self._recent_reply_ids[key] = event_id
            msg_idx = scene_ext.get("msg_idx") or ""
            if msg_idx:
                self._recent_msg_idx[key] = msg_idx

    def _recent_reply_id(self, openid: str, is_group: bool) -> str | None:
        key = f"{'g' if is_group else 'u'}:{openid}"
        return str(self._recent_reply_ids.get(key) or "") or None

    def _next_seq(self, msg_id: str) -> int | None:
        """同一 msg_id 最多被动回复 qqbot_passive_reply_max 次。"""
        seq = int(self._seq_counts.get(msg_id, 0)) + 1
        if seq > self._passive_limit:
            return None
        self._seq_counts[msg_id] = seq
        return seq

    async def close(self) -> None:
        """停止网关并关闭本实例持有的 HTTP 客户端。"""
        gateway = self._gateway
        if gateway is not None:
            self._gateway = None
            with contextlib.suppress(Exception):
                await gateway.stop()
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None


__all__ = ["QQBotAdapter"]
