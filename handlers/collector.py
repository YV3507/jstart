# handlers/collector.py
"""
表情包自动收集处理器。

监听群消息中的图片，自动将其添加到表情包库。

本文件是纯函数模块，不包含任何 nonebot 模块级导入。
注册由 core/event_bindings.py 中的绑定层完成。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from utils.infra.logger import logger
from utils.text.text_utils import mask_qq

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from base.bot_protocol import BotProtocol
    from base.events import MessageEvent


def _get_meme_service():
    """惰性获取 meme 服务。"""
    from base.service_registry import Services
    return Services.meme()


async def handle_collect_meme(
    event: "MessageEvent",
    _adapter: "BotProtocol",
    _send_func: Callable[..., Awaitable[None]],
    _finish_func: Callable[..., Awaitable[None]],
) -> None:
    """自动收集群消息中的图片到表情包库。"""
    # 仅在群聊中收集
    if not event.is_group:
        return

    from core.config_view import HandlerConfig

    if not HandlerConfig.from_global().enable_auto_collect_meme:
        logger.debug("collector: 自动收集未启用，跳过")
        return

    meme_service = _get_meme_service()
    if meme_service is None:
        logger.debug("collector: 表情包服务未注册，跳过收集")
        return

    from base.identity import normalize_group_id, normalize_user_id

    for seg in event.message.segments:
        if seg.type == "image":
            img_url = seg.data.get("url")
            if not img_url:
                continue

            try:
                meme_id = await meme_service.add_meme_from_url(
                    url=img_url,
                    source="group",
                    group_id=(
                        (normalize_group_id(event.group_id) or None)
                        if event.group_id
                        else None
                    ),
                    user_id=normalize_user_id(event.user_id) or None,
                    tags=[],
                )
                if meme_id != -1:
                    group_str = str(event.group_id) if event.group_id else "unknown"
                    logger.info(f"已收集群 {mask_qq(group_str)} 的图片，ID: {meme_id}")
            except Exception as e:
                logger.error(f"收集图片失败: {e}", exc_info=True)
