# utils/infra/decorators.py
"""
命令处理装饰器 & 权限检查纯函数

两种使用方式：
  1. 装饰器风格（兼容现有绑定层）：
       @require_admin(test_cmd)
       @test_cmd.handle()
       async def handle_test(bot, event): ...

  2. 纯函数风格（新架构，可直接测试）：
       if not await check_admin(user_id, send_func):
           return
       if not await check_whitelist(user_id, group_id, is_group, send_func):
           return
"""

from __future__ import annotations

import functools
from typing import TYPE_CHECKING

from utils.infra.logger import logger

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from nonebot.adapters.onebot.v11 import Bot, MessageEvent

# ══════════════════════════════════════════════════════════════════
# 纯函数权限检查（可直接测试，无 NoneBot matcher 依赖）
# ══════════════════════════════════════════════════════════════════

async def check_admin(
    user_id: int,
    send_func: Callable[..., Awaitable[None]] | None = None,
) -> bool:
    """检查用户是否有管理员权限。

    Args:
        user_id: 用户 ID
        send_func: 可选，无权限时的拒绝回调（如 cmd.finish）

    Returns:
        True = 有权限, False = 无权限（已拒绝）
    """
    from base.identity import normalize_user_id
    from core.config_view import HandlerConfig
    if normalize_user_id(user_id) not in {
        normalize_user_id(item) for item in HandlerConfig.from_global().admin_ids
    }:
        if send_func is not None:
            await send_func("你没有权限执行此操作")
        return False
    return True


async def check_whitelist(
    user_id: int,
    group_id: int | None,
    is_group: bool,
    send_func: Callable[..., Awaitable[None]] | None = None,
) -> bool:
    """检查用户是否在白名单内。

    Args:
        user_id: 用户 ID
        group_id: 群 ID（私聊时为 None）
        is_group: 是否为群聊
        send_func: 可选，拒绝时的回调

    Returns:
        True = 通过, False = 已拒绝
    """
    from core.config_view import HandlerConfig
    from utils.infra.permissions import is_group_allowed, is_private_chat_allowed
    cfg = HandlerConfig.from_global()

    if is_group:
        return is_group_allowed(group_id, cfg.allowed_group_ids)

    # 私聊：按 private_chat_list_mode 名单模式判定
    if is_private_chat_allowed(
        user_id, cfg.allowed_friend_ids, cfg.private_chat_list_mode
    ):
        return True
    if send_func is not None:
        if cfg.private_chat_list_mode == "blacklist":
            await send_func("你已被禁止使用此功能")
        else:
            await send_func("你没有权限执行此操作")
    return False


# ══════════════════════════════════════════════════════════════════
# 装饰器（兼容现有绑定层）
# ══════════════════════════════════════════════════════════════════

def command_error_handler(cmd, tag: str = "命令"):
    """
    包装命令处理函数，统一处理 FinishedException 和通用 Exception。

    Args:
        cmd: NoneBot Matcher 对象（用于调用 cmd.finish）
        tag: 日志标签，用于标识命令名
    """

    def decorator(func):
        @functools.wraps(func)
        async def wrapper(bot: Bot, event: MessageEvent):
            # 惰性导入：本模块被 commands/* 纯函数路径导入时不需要 nonebot，
            # 仅在 NoneBot 绑定装饰器实际执行时依赖（延迟到调用点）。
            from nonebot.exception import FinishedException
            try:
                await func(bot, event)
            except FinishedException:
                raise
            except Exception as e:
                logger.error(
                    f"/{tag} 异常: {type(e).__name__}: {e}", exc_info=True
                )
                await cmd.finish("操作失败，请稍后重试")

        return wrapper

    return decorator


def require_admin(cmd):
    """
    管理员权限检查装饰器。

    用法：
      @require_admin(test_cmd)
      @test_cmd.handle()
      async def handle_test(bot, event): ...
    """

    def decorator(func):
        @functools.wraps(func)
        async def wrapper(bot: Bot, event: MessageEvent):
            if not await check_admin(event.user_id, cmd.finish):
                return
            await func(bot, event)

        return wrapper

    return decorator


def require_whitelist(cmd, require_group: bool = True, require_friend: bool = True):
    """
    白名单/黑名单权限检查装饰器。

    Args:
        cmd: NoneBot Matcher 对象
        require_group: 群消息是否强制群白名单校验（False 时群消息不校验直接放行）
        require_friend: 私聊消息是否强制好友/黑名单校验（False 时私聊不校验直接放行）

    用法：
      @require_whitelist(poke_cmd)
      @poke_cmd.handle()
      async def handle_poke(bot, event): ...
    """

    def decorator(func):
        @functools.wraps(func)
        async def wrapper(bot: Bot, event: MessageEvent):
            # 惰性导入 GroupMessageEvent（isinstance 运行时使用），
            # 保持模块导入路径不依赖 nonebot（见 command_error_handler 注释）
            from nonebot.adapters.onebot.v11 import GroupMessageEvent
            is_group = isinstance(event, GroupMessageEvent)
            # 按参数决定是否对该场景做白名单校验
            if (is_group and not require_group) or (not is_group and not require_friend):
                await func(bot, event)
                return
            group_id = event.group_id if is_group else None
            # 群聊内不发送拒绝消息（避免刷屏），私聊发送明确拒绝提示
            send_func = None if is_group else cmd.finish
            if not await check_whitelist(event.user_id, group_id, is_group, send_func):
                return
            await func(bot, event)

        return wrapper

    return decorator
