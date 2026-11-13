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
from typing import TYPE_CHECKING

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
    from base.identity import raw_id
    from core.config_view import ContextConfig, EntryConfig

    try:
        user_id = int(raw_id(event.user_id))
        group_id = int(raw_id(event.group_id)) if event.group_id and event.is_group else None
    except (TypeError, ValueError):
        # 与 meme_admin._safe_user_id 一致：非数字 ID 直接拒绝，避免 int() 异常炸命令
        await finish_func("无法识别你的用户ID")
        return

    # ── 权限检查 ──
    if not await check_whitelist(user_id, group_id, event.is_group, finish_func):
        return

    plain_text = event.get_plaintext()
    segments = split_meme_segments(plain_text)

    has_tags = any(s["type"] == "tag" for s in segments)

    if has_tags:
        # 清理命令前缀
        if segments and segments[0]["type"] == "text":
            first = segments[0]["content"]
            cmd_starts = EntryConfig.from_global().command_start
            if any(first.startswith(cs) for cs in cmd_starts):
                space_idx = first.find(" ")
                first = first[space_idx + 1:].strip() if space_idx > 0 else ""
            if first:
                segments[0]["content"] = first
            else:
                segments.pop(0)

        # 检查是否有文本段（非管理员禁止发送文本）
        has_text = any(
            s["type"] == "text" and s["content"].strip()
            for s in segments
        )
        if has_text and not _is_admin(user_id):
            await finish_func(
                "发送文本需要管理员权限，请使用纯表情标签：/发 [表情:标签]"
            )
            return

        # 解析标签
        meme_service = _get_meme_service()
        if meme_service is None:
            await finish_func("表情包服务不可用")
            return

        resolved = []
        meme_paths_to_increment = []
        for seg in segments:
            if seg["type"] == "text":
                if seg["content"].strip():
                    resolved.append({"type": "text", "content": seg["content"]})
            elif seg["type"] == "tag":
                seg_type, seg_data = await resolve_meme_tag(seg["content"], meme_service)
                if seg_type is None or seg_data is None:
                    continue
                if seg_type == "image":
                    resolved.append({"type": "image", "content": seg_data["file"]})
                    meme_paths_to_increment.append(seg_data["original_path"])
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

        if not resolved:
            await finish_func("没有找到匹配的表情包")
            return

        # 发送解析后的段
        for seg in resolved:
            if seg["type"] == "text":
                await send_func(OutgoingMessage.text(seg["content"]))
            elif seg["type"] == "image":
                await send_func(OutgoingMessage.image(str(seg["content"])))
            elif seg["type"] == "mface":
                await send_func(OutgoingMessage(segments=[OutgoingSegment.mface(
                    emoji_package_id=seg["emoji_package_id"],
                    emoji_id=seg["emoji_id"],
                    key=seg.get("key", ""),
                    summary=seg.get("summary", ""),
                )]))
            elif seg["type"] == "face":
                await send_func(OutgoingMessage(segments=[OutgoingSegment.face(seg["id"])]))

        for mp in meme_paths_to_increment:
            await meme_service.increment_usage(mp)
        return

    # ── 无标签时，处理命令参数 ──
    cmd_text = plain_text
    cmd_starts = EntryConfig.from_global().command_start
    for cs in cmd_starts:
        if cmd_text.startswith(cs):
            cmd_text = cmd_text[len(cs):]
            break
    parts = cmd_text.split(maxsplit=1)
    args = parts[1].strip() if len(parts) > 1 else ""

    # 无参数 → 随机表情包
    if not args:
        meme_service = _get_meme_service()
        if meme_service is None:
            await finish_func("表情包服务不可用")
            return
        meme_path = await meme_service.get_meme_by_tag_fuzzy("随机")
        if meme_path:
            abs_path = Path(meme_path).absolute()
            container_path = get_container_path(abs_path)
            await finish_func(OutgoingMessage.image(str(container_path)))
        else:
            await finish_func("表情包库为空")
        return

    # 有参数 → 仅限管理员发送文本
    if not _is_admin(user_id):
        await finish_func(
            "发送文本需要管理员权限，请使用 /发 [表情:标签] 发送表情包"
        )
        return

    max_len = ContextConfig.from_global().max_message_length or 2000
    if len(args) > max_len:
        args = args[:max_len] + "…"

    await send_func(OutgoingMessage.text(args))
    logger.info(f"管理员 {mask_qq(user_id)} 使用 /发 发送文本: {truncate_msg(args)}")
