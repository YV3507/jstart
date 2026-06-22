# pipeline/steps/permission.py
"""
权限检查步骤 — 消息管线的第 2 步。

职责：
  检查用户是否有权限与机器人交互：
  - 黑名单检查：user_id 在黑名单中直接拒绝
  - @提及检查：群聊中未 @ 机器人且不含关键词时忽略
  - 私聊名单模式：whitelist/blacklist 两种模式
  - 消息类型过滤：支持白名单群/私聊开关

设计原则：
  - 快速失败：前置检查，不进入后续处理
  - 配置驱动：所有规则来自 MessageContextConfig
"""

import re
from typing import TYPE_CHECKING

from utils.infra.logger import logger
from utils.text.text_utils import mask_qq

if TYPE_CHECKING:
    from pipeline.message_context import MessageContext


def _is_mentioned(ctx: "MessageContext") -> bool:
    """判断机器人是否被 @ 提及。兼容协议前置和传统两种模式。"""
    if ctx._is_protocol_mode and ctx.base_event:
        if ctx.base_event.is_mentioned():
            return True
        try:
            original = ctx.base_event.extra.get("original_event")
            if original is not None and hasattr(original, "is_tome"):
                return original.is_tome()
        except Exception:
            pass
    if ctx.event:
        return ctx.event.is_tome()
    return False


async def check_permission(ctx: "MessageContext") -> bool:
    cfg = ctx._cfg
    if ctx.user_id in cfg.blacklist_user_ids:
        logger.info(f"用户 {mask_qq(ctx.user_id)} 在黑名单中，拒绝响应")
        return False

    if ctx.is_group:
        return await _check_group_permission(ctx)
    else:
        return await _check_private_permission(ctx)


async def _check_private_permission(ctx: "MessageContext") -> bool:
    cfg = ctx._cfg
    in_list = ctx.user_id in cfg.allowed_friend_ids
    if cfg.private_chat_list_mode == "blacklist":
        allowed = not in_list
    else:
        allowed = in_list
    if not allowed:
        logger.info(
            f"私聊权限拒绝 user={mask_qq(ctx.user_id)} "
            f"(模式={cfg.private_chat_list_mode})"
        )
    return allowed


async def _check_group_permission(ctx: "MessageContext") -> bool:
    cfg = ctx._cfg
    if ctx.group_id not in cfg.allowed_group_ids:
        logger.info(f"群聊权限拒绝 group={ctx.group_id} (白名单: {cfg.allowed_group_ids})")
        return False

    at_triggered = _is_mentioned(ctx)
    keyword_triggered = False

    if cfg.enable_keyword_trigger and not (at_triggered and cfg.keyword_at_priority):
        if cfg.keyword_match_mode == "contain":
            keyword_triggered = any(kw in ctx.raw_text for kw in cfg.keyword_list)
        elif cfg.keyword_match_mode == "exact":
            keyword_triggered = any(ctx.raw_text == kw for kw in cfg.keyword_list)
        elif cfg.keyword_match_mode == "regex":
            for pattern in cfg.keyword_list:
                if re.search(pattern, ctx.raw_text):
                    keyword_triggered = True
                    break

    allowed = at_triggered or keyword_triggered
    if not allowed:
        logger.info(f"群聊权限拒绝: group={ctx.group_id} user={mask_qq(ctx.user_id)} "
                     f"at={at_triggered} keyword={keyword_triggered} "
                     f"keyword_at_priority={cfg.keyword_at_priority}")
    return allowed
