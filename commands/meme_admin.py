# commands/meme_admin.py
"""
表情包管理命令（管理员专用）。

这些命令需要管理员权限，用于管理表情包库。

本文件是纯函数模块，不包含任何 nonebot 模块级导入。
注册由 core/event_bindings.py 中的绑定层完成。
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import TYPE_CHECKING

from base.message import OutgoingMessage
from utils.infra.decorators import check_admin
from utils.infra.logger import logger
from utils.text.meme_utils import get_container_path

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from base.bot_protocol import BotProtocol
    from base.events import MessageEvent
    from base.interfaces import MemeService


# ══════════════════════════════════════════════════════════════════
# 帮助函数
# ══════════════════════════════════════════════════════════════════


def _get_meme_service() -> "MemeService | None":
    """惰性获取 meme 服务。"""
    from base.service_registry import Services
    return Services.meme()


def _parse_plaintext(event: "MessageEvent") -> tuple[str, list[str]]:
    """从事件中提取纯文本和参数列表。"""
    raw = event.get_plaintext()
    parts = raw.split()
    return raw, parts


def _safe_user_id(event: "MessageEvent") -> str | None:
    """取事件的命名空间用户 ID（与数据库/白名单口径一致，失败返回 None）。"""
    from base.identity import normalize_user_id

    value = normalize_user_id(event.user_id)
    if not value:
        logger.warning(f"无法解析用户 ID: {event.user_id!r}")
        return None
    return value


# ══════════════════════════════════════════════════════════════════
# /查看标签
# ══════════════════════════════════════════════════════════════════


async def handle_view_tags(
    event: "MessageEvent",
    _adapter: "BotProtocol",
    send_func: Callable[..., Awaitable[None]],
    finish_func: Callable[..., Awaitable[None]],
) -> None:
    """查看表情包标签。"""
    user_id = _safe_user_id(event)
    if user_id is None:
        await finish_func("无法识别你的用户ID")
        return
    if not await check_admin(user_id, finish_func):
        return

    meme_service = _get_meme_service()
    if meme_service is None:
        await finish_func("表情包服务不可用")
        return

    _, parts = _parse_plaintext(event)

    if len(parts) > 1 and parts[1].isdigit():
        meme_id = int(parts[1])
        info = await meme_service.get_meme_info(meme_id)
        if not info:
            await finish_func(f"ID为 {meme_id} 的表情包不存在")
            return
        tags = info["tags"]
        abs_path = Path(info["file_path"]).absolute()
        container_path = get_container_path(abs_path)
        await send_func(OutgoingMessage.image(str(container_path)))
        await finish_func(f"ID: {meme_id}\n标签: {', '.join(tags) if tags else '无标签'}")
    else:
        meme_path = await meme_service.random_meme()
        if not meme_path:
            await finish_func("表情包库为空")
            return
        meme_id = await meme_service.get_meme_id_by_path(meme_path)
        if meme_id is not None:
            info = await meme_service.get_meme_info(meme_id)
            tags = info["tags"] if info else []
            abs_path = Path(meme_path).absolute()
            container_path = get_container_path(abs_path)
            await send_func(OutgoingMessage.image(str(container_path)))
            await finish_func(
                f"ID: {meme_id}\n标签: {', '.join(tags) if tags else '无标签'}"
            )
        else:
            await finish_func("获取随机表情包失败")


# ══════════════════════════════════════════════════════════════════
# /修改标签
# ══════════════════════════════════════════════════════════════════


async def handle_update_tags(
    event: "MessageEvent",
    _adapter: "BotProtocol",
    _send_func: Callable[..., Awaitable[None]],
    finish_func: Callable[..., Awaitable[None]],
) -> None:
    """修改表情包标签。"""
    user_id = _safe_user_id(event)
    if user_id is None:
        await finish_func("无法识别你的用户ID")
        return
    if not await check_admin(user_id, finish_func):
        return

    meme_service = _get_meme_service()
    if meme_service is None:
        await finish_func("表情包服务不可用")
        return

    _, parts = _parse_plaintext(event)
    if len(parts) < 3:
        await finish_func("格式错误：修改标签 [图片ID] [标签1,标签2,...]")
        return

    try:
        meme_id = int(parts[1])
        tag_str = parts[2]
        raw_tags = [t.strip() for t in tag_str.split(",") if t.strip()]
        new_tags = [t.lower() for t in raw_tags]
    except ValueError:
        await finish_func("参数格式错误")
        return

    info = await meme_service.get_meme_info(meme_id)
    if not info:
        await finish_func(f"ID为 {meme_id} 的表情包不存在")
        return

    await meme_service.update_tags(meme_id, new_tags)
    await finish_func(f"已更新图片 {meme_id} 的标签为：{', '.join(new_tags)}")


# ══════════════════════════════════════════════════════════════════
# /添加表情包
# ══════════════════════════════════════════════════════════════════


async def handle_add_meme(
    event: "MessageEvent",
    _adapter: "BotProtocol",
    _send_func: Callable[..., Awaitable[None]],
    finish_func: Callable[..., Awaitable[None]],
) -> None:
    """添加表情包。"""
    user_id = _safe_user_id(event)
    if user_id is None:
        await finish_func("无法识别你的用户ID")
        return
    if not await check_admin(user_id, finish_func):
        return

    meme_service = _get_meme_service()
    if meme_service is None:
        await finish_func("表情包服务不可用")
        return

    # 从消息中查找图片段
    image_seg = None
    for seg in event.message.segments:
        if seg.type == "image":
            image_seg = seg
            break

    if not image_seg:
        await finish_func("请发送一张图片")
        return

    _, parts = _parse_plaintext(event)
    tags = []
    if len(parts) > 1:
        raw_tags = [t.strip() for t in parts[1].split(",") if t.strip()]
        tags = [t.lower() for t in raw_tags]

    img_url = image_seg.data.get("url")
    if not img_url:
        await finish_func("无法获取图片URL")
        return

    meme_id = await meme_service.add_meme_from_url(
        url=img_url,
        source="admin",
        user_id=user_id,
        tags=tags,
    )

    if meme_id == -1:
        await finish_func("添加失败（图片已存在或下载失败）")
    else:
        tag_msg = f"，标签：{', '.join(tags)}" if tags else ""
        await finish_func(f"表情包已添加，ID：{meme_id}{tag_msg}")


# ══════════════════════════════════════════════════════════════════
# /列出表情
# ══════════════════════════════════════════════════════════════════


async def handle_list_memes(
    event: "MessageEvent",
    _adapter: "BotProtocol",
    _send_func: Callable[..., Awaitable[None]],
    finish_func: Callable[..., Awaitable[None]],
) -> None:
    """列出表情包。"""
    user_id = _safe_user_id(event)
    if user_id is None:
        await finish_func("无法识别你的用户ID")
        return
    if not await check_admin(user_id, finish_func):
        return

    meme_service = _get_meme_service()
    if meme_service is None:
        await finish_func("表情包服务不可用")
        return

    from core.config_view import HandlerConfig

    _, parts = _parse_plaintext(event)
    page = 1
    tag_filter = None
    if len(parts) > 1:
        try:
            page = int(parts[1])
        except ValueError:
            tag_filter = parts[1].strip().lower()

    page_size = HandlerConfig.from_global().meme_list_page_size
    memes, total = await meme_service.list_memes(page, page_size, tag_filter)

    if not memes:
        await finish_func("没有找到表情包")
        return

    total_pages = math.ceil(total / page_size)
    msg = f"表情包列表 (第 {page}/{total_pages} 页，共 {total} 个)：\n"
    for meme in memes:
        tag_display = ", ".join(meme["tags"]) if meme["tags"] else "无标签"
        msg += f"ID: {meme['id']} | 标签: {tag_display}\n"

    if page < total_pages:
        msg += f"\n输入「/列出表情 {page+1}」查看下一页"
    if tag_filter:
        msg = f"标签「{tag_filter}」的{msg}"

    await finish_func(msg.strip())


# ══════════════════════════════════════════════════════════════════
# /删除表情
# ══════════════════════════════════════════════════════════════════


async def handle_delete_meme(
    event: "MessageEvent",
    _adapter: "BotProtocol",
    _send_func: Callable[..., Awaitable[None]],
    finish_func: Callable[..., Awaitable[None]],
) -> None:
    """删除表情包。"""
    user_id = _safe_user_id(event)
    if user_id is None:
        await finish_func("无法识别你的用户ID")
        return
    if not await check_admin(user_id, finish_func):
        return

    meme_service = _get_meme_service()
    if meme_service is None:
        await finish_func("表情包服务不可用")
        return

    _, parts = _parse_plaintext(event)
    if len(parts) < 2:
        await finish_func("请指定要删除的表情包ID，例如：/删除表情 5")
        return

    try:
        meme_id = int(parts[1])
    except ValueError:
        await finish_func("ID必须为数字")
        return

    info = await meme_service.get_meme_info(meme_id)
    if not info:
        await finish_func(f"ID为 {meme_id} 的表情包不存在")
        return

    # 由服务端事务性处理：先删数据库记录，提交成功后再删文件。
    # 避免先删文件后数据库删除失败，产生"记录指向缺失文件"的僵尸数据。
    success = await meme_service.delete_meme(meme_id, delete_file=True)
    if success:
        await finish_func(f"表情包 {meme_id} 已删除")
    else:
        logger.warning(f"表情包 {meme_id} 删除失败（数据库或文件操作失败）")
        await finish_func(f"表情包 {meme_id} 删除失败，请稍后重试或联系管理员")
