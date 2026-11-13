# handlers/poke.py
"""
戳一戳通知处理器。

当机器人被戳时，根据配置回应（回戳 / 回复消息）。

本文件是纯函数模块，不包含任何 nonebot 模块级导入。
注册由 core/event_bindings.py 中的绑定层完成。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from base.message import OutgoingMessage
from utils.infra.logger import logger
from utils.infra.permissions import is_group_allowed, is_private_chat_allowed
from utils.text.text_utils import mask_qq

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from base.bot_protocol import BotProtocol
    from base.events import NoticeEvent


async def handle_poke_notice(
    event: "NoticeEvent",
    adapter: "BotProtocol",
    send_func: Callable[..., Awaitable[None]],
    finish_func: Callable[..., Awaitable[None]],
) -> None:
    """处理戳一戳通知事件。"""
    logger.info(
        f"[戳一戳] 收到戳一戳: target={mask_qq(str(event.target_id)) if event.target_id else 'None'}, "
        f"self={mask_qq(event.self_id)}, "
        f"group={mask_qq(str(event.group_id)) if event.group_id else 'None'}, "
        f"user={mask_qq(event.user_id)}"
    )

    try:
        from base.identity import normalize_group_id, normalize_user_id

        # 只处理戳机器人自己的事件（比较规范化后的 ID，跨平台一致）
        target_id = normalize_user_id(event.target_id) if event.target_id else None
        self_id = normalize_user_id(event.self_id) if event.self_id else None
        if target_id != self_id:
            logger.debug("戳一戳目标不是自己，忽略")
            return

        from core.config_view import HandlerConfig
        cfg = HandlerConfig.from_global()

        user_id = normalize_user_id(event.user_id) if event.user_id else None
        group_id = normalize_group_id(event.group_id) if event.group_id else None

        if user_id is None:
            logger.debug("戳一戳: event.user_id 为空，跳过")
            return

        # 群聊白名单 / 私聊名单模式判定（与命令管线 / decorators 共用同一套规则）
        if group_id and not is_group_allowed(group_id, cfg.allowed_group_ids):
            logger.info(f"[戳一戳] 群 {mask_qq(group_id)} 不在白名单，忽略")
            return
        if not group_id and not is_private_chat_allowed(
            user_id, cfg.allowed_friend_ids, cfg.private_chat_list_mode
        ):
            if cfg.private_chat_list_mode == "blacklist":
                logger.info(f"[戳一戳] 好友 {mask_qq(user_id)} 在黑名单中，忽略")
            else:
                logger.info(f"[戳一戳] 好友 {mask_qq(user_id)} 不在白名单，忽略")
            return

        if not cfg.poke_response_enable:
            logger.debug("戳一戳响应未启用")
            return

        target = str(group_id) if group_id else str(user_id)
        if cfg.poke_response_mode == "poke_back":
            logger.info(f"[戳一戳] 回戳用户 {mask_qq(user_id)}")
            await adapter.send_poke(
                target=target,
                user_id=str(user_id),
                is_group=bool(group_id),
            )
        elif cfg.poke_response_mode == "reply_message":
            logger.info(f"[戳一戳] 回复消息: {cfg.poke_response_message}")
            await send_func(OutgoingMessage.text(cfg.poke_response_message))

    except Exception as e:
        logger.error(f"戳一戳错误: {type(e).__name__}: {e}", exc_info=True)
