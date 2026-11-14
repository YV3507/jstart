# commands/meme_user.py
"""
用户端表情包命令模块（合并 /说）。

提供普通用户使用的表情包相关命令：
  /发 <标签>       — 发送指定标签的表情包
  /发送 <标签>     — 同上（别名）
  /表情             — 随机发送一个表情包
  /随机表情         — 同上（别名）
  /发个表情         — 同上（别名）
  /说 <文本>        — 管理员发送文本（与 /发 合并，别名）

权限：仅限白名单群或白名单好友使用。
      发送文本内容需管理员权限。
      纯 [表情:标签] 格式对白名单内所有用户开放。

本文件是纯函数模块，不包含任何 nonebot 模块级导入。
注册由 core/event_bindings.py 中的绑定层完成。
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from base.message import OutgoingMessage, OutgoingSegment
from utils.infra.decorators import check_whitelist
from utils.infra.logger import logger
from utils.text.meme_utils import (
    get_container_path,
    resolve_meme_tag,
    split_meme_segments,
)
from utils.text.text_utils import mask_qq, truncate_msg

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from base.bot_protocol import BotProtocol
    from base.events import MessageEvent

_MSG_SERVICE_UNAVAILABLE = "表情包服务不可用"
_MSG_EMPTY_LIBRARY = "表情包库为空"
_MSG_NO_MATCH = "没有找到匹配的表情包"
_MSG_TEXT_NEEDS_ADMIN_TAG = "发送文本需要管理员权限，请使用纯表情标签：/发 [表情:标签]"
_MSG_TEXT_NEEDS_ADMIN = "发送文本需要管理员权限，请使用 /发 [表情:标签] 发送表情包"


# ══════════════════════════════════════════════════════════════════
# 帮助函数
# ══════════════════════════════════════════════════════════════════


def _get_meme_service():
    """惰性获取 meme 服务。"""
    from base.service_registry import Services
    return Services.meme()


def _is_admin(user_id: int | str) -> bool:
    """检查用户是否为管理员（user_id 是否在 admin_ids 配置中）。"""
    from base.identity import normalize_user_id
    from core.config_view import EntryConfig

    normalized = normalize_user_id(user_id)
    return any(
        normalize_user_id(item) == normalized
        for item in EntryConfig.from_global().admin_ids
    )


def _strip_command_prefix(segments: list[dict], cmd_starts: Any) -> list[dict]:
    """去掉首段的命令前缀；首段因此变空时整段丢弃。"""
    if not segments or segments[0]["type"] != "text":
        return segments
    first = segments[0]["content"]
    if any(first.startswith(cs) for cs in cmd_starts):
        space_idx = first.find(" ")
        first = first[space_idx + 1:].strip() if space_idx > 0 else ""
    if not first:
        return segments[1:]
    segments[0]["content"] = first
    return segments


def _has_text_segment(segments: list[dict]) -> bool:
    """是否含非空文本段。"""
    return any(s["type"] == "text" and s["content"].strip() for s in segments)


def _extract_command_args(plain_text: str, cmd_starts: Any) -> str:
    """剥掉命令前缀后取第一个空格之后的参数文本。"""
    cmd_text = plain_text
    for cs in cmd_starts:
        if cmd_text.startswith(cs):
            cmd_text = cmd_text[len(cs):]
            break
    parts = cmd_text.split(maxsplit=1)
    return parts[1].strip() if len(parts) > 1 else ""


async def _resolve_tag_segments(
    segments: list[dict], meme_service: Any
) -> tuple[list[dict], list[str]]:
    """把标签段解析成可发送段；返回（解析结果，需要累加使用次数的图片路径）。"""
    resolved: list[dict] = []
    meme_paths: list[str] = []
    for seg in segments:
        if seg["type"] == "text":
            if seg["content"].strip():
                resolved.append({"type": "text", "content": seg["content"]})
            continue
        if seg["type"] != "tag":
            continue
        seg_type, seg_data = await resolve_meme_tag(seg["content"], meme_service)
        if seg_type is None or seg_data is None:
            continue
        if seg_type == "image":
            resolved.append({"type": "image", "content": seg_data["file"]})
            meme_paths.append(seg_data["original_path"])
        elif seg_type == "mface":
            resolved.append({
                "type": "mface",
                "emoji_package_id": seg_data.get("emoji_package_id", ""),
                "emoji_id": seg_data.get("emoji_id", ""),
                "key": seg_data.get("key", ""),
                "summary": seg_data.get("summary", ""),
            })
        elif seg_type == "face":
            resolved.append({"type": "face", "id": seg_data["id"]})
        elif seg_type == "text":
            resolved.append({"type": "text", "content": seg_data["text"]})
    return resolved, meme_paths


def _to_outgoing(seg: dict) -> OutgoingMessage | None:
    """把解析结果段转成平台无关的 OutgoingMessage。"""
    seg_type = seg["type"]
    if seg_type == "text":
        return OutgoingMessage.text(seg["content"])
    if seg_type == "image":
        return OutgoingMessage.image(str(seg["content"]))
    if seg_type == "mface":
        return OutgoingMessage(segments=[OutgoingSegment.mface(
            emoji_package_id=seg["emoji_package_id"],
            emoji_id=seg["emoji_id"],
            key=seg.get("key", ""),
            summary=seg.get("summary", ""),
        )])
    if seg_type == "face":
        return OutgoingMessage(segments=[OutgoingSegment.face(seg["id"])])
    return None


async def _send_resolved_segments(
    resolved: list[dict], send_func: Callable[..., Awaitable[None]]
) -> None:
    """逐段发送解析结果。"""
    for seg in resolved:
        message = _to_outgoing(seg)
        if message is not None:
            await send_func(message)


async def _handle_tag_message(
    user_id: str,
    segments: list[dict],
    cmd_starts: Any,
    send_func: Callable[..., Awaitable[None]],
    finish_func: Callable[..., Awaitable[None]],
) -> None:
    """处理含 [表情:标签] 的消息。"""
    segments = _strip_command_prefix(list(segments), cmd_starts)
    if _has_text_segment(segments) and not _is_admin(user_id):
        await finish_func(_MSG_TEXT_NEEDS_ADMIN_TAG)
        return

    meme_service = _get_meme_service()
    if meme_service is None:
        await finish_func(_MSG_SERVICE_UNAVAILABLE)
        return

    resolved, meme_paths = await _resolve_tag_segments(segments, meme_service)
    if not resolved:
        await finish_func(_MSG_NO_MATCH)
        return

    await _send_resolved_segments(resolved, send_func)
    for path in meme_paths:
        await meme_service.increment_usage(path)


async def _send_random_meme(
    finish_func: Callable[..., Awaitable[None]],
) -> None:
    """发送一个随机表情包。"""
    meme_service = _get_meme_service()
    if meme_service is None:
        await finish_func(_MSG_SERVICE_UNAVAILABLE)
        return
    meme_path = await meme_service.get_meme_by_tag_fuzzy("随机")
    if not meme_path:
        await finish_func(_MSG_EMPTY_LIBRARY)
        return
    container_path = get_container_path(Path(meme_path).absolute())
    await finish_func(OutgoingMessage.image(str(container_path)))


async def _send_text_admin(
    user_id: str,
    args: str,
    send_func: Callable[..., Awaitable[None]],
    finish_func: Callable[..., Awaitable[None]],
) -> None:
    """管理员以 /发 <文本> 形式发送纯文本。"""
    from core.config_view import ContextConfig

    if not _is_admin(user_id):
        await finish_func(_MSG_TEXT_NEEDS_ADMIN)
        return
    max_len = ContextConfig.from_global().max_message_length or 2000
    if len(args) > max_len:
        args = args[:max_len] + "…"
    await send_func(OutgoingMessage.text(args))
    logger.info(f"管理员 {mask_qq(user_id)} 使用 /发 发送文本: {truncate_msg(args)}")


# ══════════════════════════════════════════════════════════════════
# 主处理器
# ══════════════════════════════════════════════════════════════════


async def handle_send_meme(
    event: "MessageEvent",
    _adapter: "BotProtocol",
    send_func: Callable[..., Awaitable[None]],
    finish_func: Callable[..., Awaitable[None]],
) -> None:
    """
    /发 命令主处理器。

    支持通过 [表情:标签] 语法在文本中嵌入表情包。
    纯标签消息对所有白名单用户开放。
    包含文本的消息仅限管理员。
    """
    from base.identity import normalize_group_id, normalize_user_id
    from core.config_view import EntryConfig

    user_id = normalize_user_id(event.user_id)
    group_id = (
        normalize_group_id(event.group_id)
        if event.group_id and event.is_group
        else None
    )
    if not user_id:
        await finish_func("无法识别你的用户ID")
        return

    # ── 权限检查 ──
    if not await check_whitelist(user_id, group_id, event.is_group, finish_func):
        return

    plain_text = event.get_plaintext()
    segments = split_meme_segments(plain_text)
    cmd_starts = EntryConfig.from_global().command_start

    if any(s["type"] == "tag" for s in segments):
        await _handle_tag_message(user_id, segments, cmd_starts, send_func, finish_func)
        return

    args = _extract_command_args(plain_text, cmd_starts)
    if not args:
        await _send_random_meme(finish_func)
        return
    await _send_text_admin(user_id, args, send_func, finish_func)
