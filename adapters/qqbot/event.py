# adapters/qqbot/event.py
"""
官方 QQ Bot 事件转换：开放平台原始事件 → 协议无关 MessageEvent。

支持的事件：
  - ``C2C_MESSAGE_CREATE``：单聊消息；
  - ``GROUP_AT_MESSAGE_CREATE``：群内 @ 机器人消息（默认模式）；
  - ``GROUP_MESSAGE_CREATE``：群内全量消息（管理端开启「接收所有消息」后）。

身份约定见 base/identity.py：
  用户 ``qqbot:u:<user_openid | member_openid>``；
  群   ``qqbot:g:<group_openid>``；
  机器人 ``qqbot:bot``。

注意：官方没有 get_msg 查询接口，引用/被引用内容已在事件
``msg_elements`` 中内嵌；本模块把 ``msg_idx`` / ``ref_msg_idx`` /
``auth_token`` 保留在 ``extra`` 中，供发送侧构造 message_reference。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from base.events import MessageEvent
from base.identity import (
    PLATFORM_QQBOT,
    make_bot_id,
    make_group_id,
    make_user_id,
)
from base.message import IncomingMessage, IncomingSegment

EVENT_C2C_MESSAGE_CREATE = "C2C_MESSAGE_CREATE"
EVENT_GROUP_AT_MESSAGE_CREATE = "GROUP_AT_MESSAGE_CREATE"
EVENT_GROUP_MESSAGE_CREATE = "GROUP_MESSAGE_CREATE"

GROUP_MESSAGE_EVENTS = frozenset({
    EVENT_GROUP_AT_MESSAGE_CREATE,
    EVENT_GROUP_MESSAGE_CREATE,
})


class QQBotEventError(ValueError):
    """事件缺少必要字段，无法转换为 MessageEvent。"""


def message_scene_ext(event: Mapping[str, Any]) -> dict[str, str]:
    """解析 ``message_scene.ext``（``key=value`` 字符串列表）为字典。"""
    scene = event.get("message_scene") or {}
    result: dict[str, str] = {}
    for item in scene.get("ext") or ():
        key, sep, value = str(item).partition("=")
        if sep:
            result[key] = value
    return result


def _payload_of(event: Mapping[str, Any]) -> Mapping[str, Any]:
    """兼容「WebSocket 下发的 {t,d} 包装」与「直接传 d 载荷」两种入参。"""
    payload = event.get("d")
    if isinstance(payload, Mapping):
        return payload
    return event


def _event_type_of(event: Mapping[str, Any], payload: Mapping[str, Any]) -> str:
    event_type = str(event.get("t") or "")
    if event_type:
        return event_type
    if payload.get("group_openid") or payload.get("group_id"):
        return EVENT_GROUP_AT_MESSAGE_CREATE
    return EVENT_C2C_MESSAGE_CREATE


def _author_openid(author: Mapping[str, Any]) -> str:
    """单聊取 user_openid，群聊取 member_openid；兼容只有 id 的旧载荷。"""
    return str(
        author.get("user_openid")
        or author.get("member_openid")
        or author.get("id")
        or ""
    )


def _attachment_meta(attachment: Mapping[str, Any], content_type: str) -> dict[str, Any]:
    """提取附件通用元数据（文件名/大小/尺寸），供下游落盘或展示。"""
    meta: dict[str, Any] = {"content_type": content_type}
    filename = str(attachment.get("filename") or attachment.get("file_name") or "")
    if filename:
        meta["filename"] = filename
    for key in ("size", "width", "height"):
        value = attachment.get(key)
        if value not in (None, ""):
            meta[key] = value
    return meta


def _attachment_segments(attachments: Any) -> list[IncomingSegment]:
    """把附件列表转换为文本之外的入站段（图片/语音/视频/文件）。"""
    segments: list[IncomingSegment] = []
    for attachment in attachments or ():
        if not isinstance(attachment, Mapping):
            continue
        content_type = str(attachment.get("content_type") or "")
        url = str(attachment.get("url") or "")
        if not url:
            continue
        meta = _attachment_meta(attachment, content_type)
        if content_type.startswith("image/"):
            segments.append(
                IncomingSegment("image", {"file": url, "url": url, **meta})
            )
        elif content_type == "voice":
            voice_url = str(attachment.get("voice_wav_url") or url)
            segment_data = {"file": voice_url, "url": url, **meta}
            asr_text = str(attachment.get("asr_refer_text") or "")
            if asr_text:
                segment_data["asr_text"] = asr_text
            segments.append(IncomingSegment("record", segment_data))
        elif content_type.startswith("video/"):
            segments.append(
                IncomingSegment("video", {"file": url, "url": url, **meta})
            )
        else:
            segments.append(
                IncomingSegment("file", {"file": url, "url": url, **meta})
            )
    return segments


def convert_message_event(
    event: Mapping[str, Any], self_id: str = ""
) -> MessageEvent:
    """把官方消息事件转换为协议无关 ``MessageEvent``。

    Args:
        event: WebSocket 下发的事件（``{t, d, ...}``）或直接的 ``d`` 载荷。
        self_id: 机器人自身命名空间 ID，缺省为 ``qqbot:bot``。

    Raises:
        QQBotEventError: 缺少事件类型/id/openid 等必要字段。
    """
    payload = _payload_of(event)
    event_type = _event_type_of(event, payload)
    author = payload.get("author") or {}
    if not isinstance(author, Mapping):
        author = {}
    openid = _author_openid(author)
    if not openid:
        raise QQBotEventError(f"{event_type}: 事件缺少 author openid")

    message_id = str(payload.get("id") or "")
    if not message_id:
        raise QQBotEventError(f"{event_type}: 事件缺少 id")

    content = str(payload.get("content") or "")
    segments: list[IncomingSegment] = []
    if content:
        segments.append(IncomingSegment("text", {"text": content}))
    segments.extend(_attachment_segments(payload.get("attachments")))

    scene_ext = message_scene_ext(payload)
    extra: dict[str, Any] = {
        "platform": PLATFORM_QQBOT,
        "qqbot_event": event_type,
        "qqbot_openid": openid,
        "msg_idx": scene_ext.get("msg_idx", ""),
        "ref_msg_idx": scene_ext.get("ref_msg_idx", ""),
        "auth_token": scene_ext.get("auth_token", ""),
        "message_scene_ext": scene_ext,
    }
    is_group = event_type in GROUP_MESSAGE_EVENTS
    if is_group:
        group_openid = str(
            payload.get("group_openid") or payload.get("group_id") or ""
        )
        if not group_openid:
            raise QQBotEventError(f"{event_type}: 群事件缺少 group_openid")
        extra["qqbot_group_openid"] = group_openid
        return MessageEvent(
            message_id=message_id,
            user_id=make_user_id(PLATFORM_QQBOT, openid),
            self_id=self_id or make_bot_id(PLATFORM_QQBOT),
            is_group=True,
            message=IncomingMessage(segments),
            group_id=make_group_id(PLATFORM_QQBOT, group_openid),
            raw_text=content,
            user_name=str(author.get("username") or ""),
            extra=extra,
        )

    return MessageEvent(
        message_id=message_id,
        user_id=make_user_id(PLATFORM_QQBOT, openid),
        self_id=self_id or make_bot_id(PLATFORM_QQBOT),
        is_group=False,
        message=IncomingMessage(segments),
        group_id=None,
        raw_text=content,
        user_name=str(author.get("username") or ""),
        extra=extra,
    )


__all__ = [
    "EVENT_C2C_MESSAGE_CREATE",
    "EVENT_GROUP_AT_MESSAGE_CREATE",
    "EVENT_GROUP_MESSAGE_CREATE",
    "GROUP_MESSAGE_EVENTS",
    "QQBotEventError",
    "convert_message_event",
    "message_scene_ext",
]
