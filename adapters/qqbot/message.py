# adapters/qqbot/message.py
"""
官方 QQ Bot 出站消息构造。

开放平台限制：
  - ``msg_type``：0 文本、2 Markdown、7 富媒体（本阶段只用 0/7）；
  - 被动回复用事件 id 作 ``msg_id``（5 分钟内有效，同一 msg_id 最多 5 次）；
  - 引用用 ``message_reference.message_id``，取 ``msg_idx``
    （用户消息）或发送响应里的 ``ext_info.ref_idx``（机器人自己的消息）；
  - 发送接口没有 mentions 字段，出站 @ 不支持。
"""

from __future__ import annotations

from typing import Any

from base.message import OutgoingMessage, OutgoingSegment, expand_cq_segments

CQ_NATIVE_PARSERS: dict[str, Any] = {
    # 官方 QQ Bot 发送接口没有 @ / 表情段 / 消息段形式的引用 / 戳一戳，
    # 四类 CQ 码均映射为 None → 发送前丢弃（引用由 message_reference 承担，
    # 出站 @ 在官方协议中无 mentions 字段）。返回 None 不影响其他适配器。
    "at": lambda _data: None,
    "face": lambda _data: None,
    "reply": lambda _data: None,
    "poke": lambda _data: None,
}
"""QQBot 的「CQ 码 → 平台原生」解析字典（无对应能力的类型返回 None）。"""


def outgoing_message_to_text(
    message: OutgoingMessage | str, *, include_media_placeholders: bool = True
) -> str:
    """把协议无关出站消息降级为纯文本（官方纯文本通道用）。

    ``include_media_placeholders`` 为 False 时，图片/表情/语音等无法随
    文本发送的富媒体段会被直接丢弃（静默），只保留文本段。QQBot 在
    富媒体上传失败时用它做兜底，避免把 “[图片]”“[表情]” 当正文发出。
    """
    if isinstance(message, str):
        return message.strip()
    parts: list[str] = []
    segments = expand_cq_segments(
        list(getattr(message, "segments", None) or []), CQ_NATIVE_PARSERS
    )
    for seg in segments:
        if not isinstance(seg, OutgoingSegment):
            continue
        if seg.type == "text":
            parts.append(str(seg.data.get("text") or ""))
        elif seg.type == "image":
            if include_media_placeholders:
                parts.append("[图片]")
        elif seg.type in ("face", "mface"):
            if include_media_placeholders:
                # 官方发送接口没有表情段；mface 自带 summary（如「[开心]」），
                # 用它作为可读文本，避免统一降级成「[表情]」。
                summary = str(seg.data.get("summary") or "").strip()
                parts.append(summary or "[表情]")
        elif seg.type == "record":
            if include_media_placeholders:
                parts.append("[语音]")
        elif seg.type == "video":
            if include_media_placeholders:
                parts.append("[视频]")
        elif seg.type == "file":
            if include_media_placeholders:
                parts.append("[文件]")
        elif seg.type == "at":
            # 官方发送接口无 mentions 字段，出站 @ 直接丢弃
            continue
        else:
            if include_media_placeholders:
                parts.append(f"[{seg.type}]")
    return "".join(parts).strip()


def first_media_url(message: OutgoingMessage | str) -> str:
    """取消息中第一个可上传的富媒体 URL（http/https）；没有则返回空串。"""
    return first_media_segment(message)[0]


_MEDIA_FILE_TYPES = {
    "image": 1,
    "video": 2,
    "record": 3,
    "file": 4,
}


def first_media_segment(
    message: OutgoingMessage | str,
) -> tuple[str, int]:
    """返回 (上传位置, 平台 file_type)；没有富媒体时为 ("", 0)。

    上传位置可能是 http(s) URL，也可能是本地文件路径（表情包/Mermaid
    渲染结果）——由调用方决定用 ``url`` 还是 ``file_data`` 上传。
    file_type：1 图片 / 2 视频 / 3 语音 / 4 文件。
    """
    if isinstance(message, str):
        return "", 0
    for seg in getattr(message, "segments", None) or []:
        if not isinstance(seg, OutgoingSegment):
            continue
        file_type = _MEDIA_FILE_TYPES.get(seg.type, 0)
        if not file_type:
            continue
        location = str(
            seg.data.get("host_path")
            or seg.data.get("url")
            or seg.data.get("file")
            or ""
        )
        if location:
            return location, file_type
    return "", 0


def build_reference(msg_idx: str) -> dict[str, str]:
    """构造引用消息的 ``message_reference``（message_id 为 msg_idx）。"""
    return {"message_id": msg_idx}


def build_text_payload(
    content: str,
    *,
    msg_id: str | None = None,
    msg_seq: int = 1,
    event_id: str | None = None,
    reference: dict[str, str] | None = None,
    is_wakeup: bool = False,
) -> dict[str, Any]:
    """构造文本消息载荷。

    ``msg_id``（被动回复）与 ``event_id``（互动召回等事件）二选一；
    两者都没有时是主动消息，需平台允许。
    """
    text = (content or "").strip()
    if not text:
        raise ValueError("QQBot 文本消息内容为空")
    payload: dict[str, Any] = {"content": text, "msg_type": 0}
    if msg_id:
        payload["msg_id"] = str(msg_id)
        payload["msg_seq"] = int(msg_seq)
    elif event_id:
        payload["event_id"] = str(event_id)
    if reference:
        payload["message_reference"] = reference
    if is_wakeup:
        payload["is_wakeup"] = True
    return payload


def build_media_payload(
    file_info: str,
    *,
    msg_id: str | None = None,
    msg_seq: int = 1,
    reference: dict[str, str] | None = None,
) -> dict[str, Any]:
    """构造富媒体消息载荷（file_info 来自 /files 上传响应）。"""
    if not file_info:
        raise ValueError("QQBot 富媒体消息缺少 file_info")
    payload: dict[str, Any] = {"media": {"file_info": file_info}, "msg_type": 7}
    if msg_id:
        payload["msg_id"] = str(msg_id)
        payload["msg_seq"] = int(msg_seq)
    if reference:
        payload["message_reference"] = reference
    return payload


__all__ = [
    "build_media_payload",
    "build_reference",
    "build_text_payload",
    "first_media_segment",
    "first_media_url",
    "outgoing_message_to_text",
]
