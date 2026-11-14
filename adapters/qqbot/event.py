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

import re
from collections.abc import Mapping
from typing import Any

from base.events import MessageEvent
from base.identity import (
    ALL_AT_TARGET,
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

#: 全量模式 content 中的 @ 标记：``<@member_openid>`` 或 ``<@all>``。
_AT_MARKER_RE = re.compile(r"<@([^>\s]+)>")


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


def _element_text(element: Any, *, depth: int = 0) -> str:
    """把 ``msg_elements`` 中一条消息元素（可递归嵌套）还原为可读文本。"""
    if depth > 4 or not isinstance(element, Mapping):
        return ""
    parts: list[str] = []
    content = str(element.get("content") or "").strip()
    if content:
        parts.append(content)
    for child in element.get("msg_elements") or ():
        child_text = _element_text(child, depth=depth + 1)
        if child_text:
            parts.append(child_text)
    return " ".join(parts)


def _quoted_text(payload: Mapping[str, Any]) -> str:
    """提取被引用消息的内嵌文本（官方无 get_msg，引用内容随事件下发）。"""
    elements = payload.get("msg_elements") or ()
    texts = [
        _element_text(element)
        for element in elements
        if isinstance(element, Mapping)
    ]
    return " ".join(text for text in texts if text).strip()


def _first_element_msg_idx(payload: Mapping[str, Any]) -> str:
    """取 ``msg_elements`` 中第一条元素的 ``msg_idx``（发送引用时的索引）。"""
    for element in payload.get("msg_elements") or ():
        if isinstance(element, Mapping):
            idx = str(element.get("msg_idx") or "")
            if idx:
                return idx
    return ""


def _parse_message_type(payload: Mapping[str, Any]) -> int:
    try:
        return int(payload.get("message_type") or 0)
    except (TypeError, ValueError):
        return 0


def _quoted_reply_segment(
    payload: Mapping[str, Any], scene_ext: Mapping[str, Any], message_type: int
) -> IncomingSegment | None:
    """引用消息：官方事件把被引用内容内嵌在 msg_elements（message_type=103），
    转成 reply 段并带上内联文本，管线据此拼「（回复的消息：...）」，
    无需 get_msg（官方无此接口）。
    """
    if message_type != 103 and not scene_ext.get("ref_msg_idx"):
        return None
    quoted_text = _quoted_text(payload)
    if not quoted_text:
        return None
    reply_id = scene_ext.get("ref_msg_idx") or _first_element_msg_idx(payload)
    return IncomingSegment(
        "reply",
        {"id": reply_id, "content": quoted_text, "text": quoted_text},
    )


def _mention_segments(content: str) -> list[IncomingSegment]:
    """把 content 中的 at 标记还原成 at 段（含 @全体）。"""
    segments: list[IncomingSegment] = []
    for marker in _AT_MARKER_RE.findall(content):
        if marker == "all":
            segments.append(IncomingSegment("at", {"qq": ALL_AT_TARGET}))
        else:
            segments.append(
                IncomingSegment("at", {"qq": make_user_id(PLATFORM_QQBOT, marker)})
            )
    return segments


def _detect_at_self(
    event_type: str, payload: Mapping[str, Any], content: str
) -> bool:
    """判断这条消息是否 @ 了机器人。

    全量模式：mentions 是被 @ 的用户列表（含机器人自身时其 bot=True）。
    默认模式：GROUP_AT_MESSAGE_CREATE 本身就代表「@ 了机器人」，
    且 content 已被去除 @ 前缀、mentions 不含机器人自身。
    """
    if event_type == EVENT_GROUP_AT_MESSAGE_CREATE:
        return True
    for mention in payload.get("mentions") or ():
        if isinstance(mention, Mapping) and mention.get("bot"):
            return True
    return "<@all>" in content


def _build_segments(
    payload: Mapping[str, Any],
    message_type: int,
    content: str,
    quoted: IncomingSegment | None,
) -> list[IncomingSegment]:
    segments: list[IncomingSegment] = []
    if quoted is not None:
        segments.append(quoted)
    if content:
        segments.append(IncomingSegment("text", {"text": content}))
    segments.extend(_mention_segments(content))
    segments.extend(_attachment_segments(payload.get("attachments")))
    return segments


def _build_extra(
    event_type: str,
    openid: str,
    scene_ext: Mapping[str, Any],
    at_self: bool,
) -> dict[str, Any]:
    return {
        "platform": PLATFORM_QQBOT,
        "qqbot_event": event_type,
        "qqbot_openid": openid,
        "msg_idx": scene_ext.get("msg_idx", ""),
        "ref_msg_idx": scene_ext.get("ref_msg_idx", ""),
        "auth_token": scene_ext.get("auth_token", ""),
        "message_scene_ext": scene_ext,
        "at_self": at_self,
    }


def convert_message_event(
    event: Mapping[str, Any], self_id: str = ""
) -> MessageEvent:
    """把官方消息事件转换为协议无关 MessageEvent。

    Args:
        event: WebSocket 下发的事件（形如 {t, d, ...}）或直接的 d 载荷。
        self_id: 机器人自身命名空间 ID，缺省为 qqbot:bot。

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
    scene_ext = message_scene_ext(payload)
    message_type = _parse_message_type(payload)

    segments = _build_segments(
        payload,
        message_type,
        content,
        _quoted_reply_segment(payload, scene_ext, message_type),
    )
    extra = _build_extra(
        event_type,
        openid,
        scene_ext,
        _detect_at_self(event_type, payload, content),
    )

    is_group = event_type in GROUP_MESSAGE_EVENTS
    group_id = None
    if is_group:
        group_openid = str(
            payload.get("group_openid") or payload.get("group_id") or ""
        )
        if not group_openid:
            raise QQBotEventError(f"{event_type}: 群事件缺少 group_openid")
        extra["qqbot_group_openid"] = group_openid
        group_id = make_group_id(PLATFORM_QQBOT, group_openid)

    return MessageEvent(
        message_id=message_id,
        user_id=make_user_id(PLATFORM_QQBOT, openid),
        self_id=self_id or make_bot_id(PLATFORM_QQBOT),
        is_group=is_group,
        message=IncomingMessage(segments),
        group_id=group_id,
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
