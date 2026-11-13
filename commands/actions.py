# commands/actions.py
"""
普通用户动作类命令（戳一戳等）。

这些命令不限于管理员，但需在白名单群或好友列表内使用。

本文件是纯函数模块，不包含任何 nonebot 模块级导入。
注册由 core/event_bindings.py 中的绑定层完成。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from utils.infra.decorators import check_whitelist
from utils.infra.logger import logger
from utils.text.text_utils import mask_qq

from .actions_base import parse_poke_targets

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from base.bot_protocol import BotProtocol
    from base.events import MessageEvent


async def handle_poke(
    event: "MessageEvent",
    adapter: "BotProtocol",
    send_func: Callable[..., Awaitable[None]],
    finish_func: Callable[..., Awaitable[None]],
) -> None:
    """
    戳一戳指定用户（支持数字参数、@多人、去重）。

    处理流程：
      1. 权限检查 → check_whitelist（群聊检查群白名单，私聊检查好友名单）
      2. 目标解析 → parse_poke_targets（纯函数，见 actions_base.py）
         - 支持数字 QQ：/戳 123456
         - 支持 @ 用户：/戳 @user1 @user2
         - 支持混合：/戳 123456 @user1
         - 无目标时戳自己（发送者）
         - 自动去重：dict.fromkeys() 保持顺序去重
         - 排除机器人自身（但不能戳自己的提示独立处理）
      3. 逐一执行戳操作 → adapter.send_poke()
         - 群聊：向群内指定用户发送戳一戳
         - 私聊：向对话用户发送戳一戳
      4. 异常处理：单个目标失败不影响后续目标

    不通过 dispatcher 注册为命令，而是直接由 event_bindings 绑定到 NoneBot，
    因为此 handler 需要直接访问 bot.call_api 来执行戳操作。
    """
    # ── 权限检查 ──
    from base.identity import normalize_group_id, normalize_user_id, raw_id

    try:
        # 命令解析仍用平台原始数字 ID（parse_poke_targets 的入参约定），
        # 发送边界再转回命名空间 ID。
        user_id = int(raw_id(event.user_id))
        group_id = int(raw_id(event.group_id)) if event.group_id and event.is_group else None
        self_id = int(raw_id(event.self_id))
    except (TypeError, ValueError):
        await finish_func("无法识别你的用户ID")
        return
    if not await check_whitelist(user_id, group_id, event.is_group, finish_func):
        return

    # ── 解析 @ 目标 ──
    from core.config_view import HandlerConfig
    cfg = HandlerConfig.from_global()

    at_targets_str = event.message.get_at_targets()
    at_targets = [int(uid) for uid in at_targets_str if uid.isdigit() and uid != "all"]

    plain_text = event.get_plaintext()

    prefixes = cfg.command_start
    if not isinstance(prefixes, (set, list, tuple)):
        prefixes = {prefixes}

    target_ids, message = parse_poke_targets(
        plain_text=plain_text,
        at_targets=at_targets,
        self_id=self_id,
        sender_id=user_id,
        command_starts=tuple(prefixes),
    )

    if message:
        await send_func(message)
        if not target_ids:
            return

    if not target_ids:
        return

    # ── 执行戳一戳 ──
    for target in target_ids:
        try:
            await adapter.send_poke(
                target=(
                    normalize_group_id(event.group_id)
                    if event.is_group
                    else normalize_user_id(event.user_id)
                ),
                user_id=normalize_user_id(target),
                is_group=event.is_group,
            )
            logger.info(f"用户 {mask_qq(event.user_id)} 戳了 {mask_qq(target)}")
        except Exception as e:
            logger.error(f"戳 {mask_qq(target)} 失败: {e}")
