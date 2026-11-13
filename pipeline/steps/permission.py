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
from utils.infra.permissions import is_group_allowed, is_private_chat_allowed
from utils.text.text_utils import mask_qq

if TYPE_CHECKING:
    from pipeline.message_context import MessageContext


def _is_mentioned(ctx: "MessageContext") -> bool:
    """判断机器人是否被 @ 提及（协议前置模式）。"""
    if ctx.base_event:
        if ctx.base_event.is_mentioned():
            return True
        try:
            original = ctx.base_event.extra.get("original_event")
            if original is not None and hasattr(original, "is_tome"):
                return original.is_tome()
        except Exception:
            pass
    return False


async def check_permission(ctx: "MessageContext") -> bool:
    """
    权限检查入口 — 消息管线的第 2 步。

    检查顺序：
      1. 黑名单检查：若 user_id 在黑名单中直接拒绝
      2. 群聊权限：调用 _check_group_permission（白名单 + @/关键词触发检查）
      3. 私聊权限：调用 _check_private_permission（whitelist/blacklist 名单模式）

    Args:
        ctx: 消息处理上下文

    Returns:
        True = 权限通过，False = 拒绝响应
    """
    cfg = ctx._cfg
    from base.identity import normalize_user_id

    if any(normalize_user_id(item) == normalize_user_id(ctx.user_id) for item in cfg.blacklist_user_ids):
        logger.info(f"用户 {mask_qq(ctx.user_id)} 在黑名单中，拒绝响应")
        return False

    if ctx.is_group:
        return await _check_group_permission(ctx)
    return await _check_private_permission(ctx)


async def _check_private_permission(ctx: "MessageContext") -> bool:
    """
    私聊权限检查。

    根据 private_chat_list_mode 配置决定名单模式：
      - whitelist: 仅 allowed_friend_ids 中的用户可交互
      - blacklist: 禁止 allowed_friend_ids 中的用户，其他用户可交互

    Args:
        ctx: 消息处理上下文

    Returns:
        True = 允许交互，False = 拒绝响应
    """
    cfg = ctx._cfg
    allowed = is_private_chat_allowed(
        ctx.user_id, cfg.allowed_friend_ids, cfg.private_chat_list_mode
    )
    if not allowed:
        logger.info(
            f"私聊权限拒绝 user={mask_qq(ctx.user_id)} "
            f"(模式={cfg.private_chat_list_mode})"
        )
    return allowed


async def _check_group_permission(ctx: "MessageContext") -> bool:
    """
    群聊权限检查。

    检查条件（全部满足才允许）：
      1. 群号在 allowed_group_ids 白名单中
      2. 至少满足以下条件之一：
         - 消息中 @ 了机器人（is_mentioned）
         - 消息包含关键词触发（keyword_list），keyword_match_mode 决定匹配模式

    关键词匹配模式（cfg.keyword_match_mode）：
      - contain: 子串包含匹配
      - exact: 精确匹配
      - regex: 正则表达式匹配

    若 cfg.keyword_at_priority=True 且已 @ 触发，则跳过关键词检查。

    Args:
        ctx: 消息处理上下文

    Returns:
        True = 允许交互，False = 拒绝响应
    """
    cfg = ctx._cfg
    if not is_group_allowed(ctx.group_id, cfg.allowed_group_ids):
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
