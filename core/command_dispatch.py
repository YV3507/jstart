# core/command_dispatch.py
"""协议无关的命令识别与分发。

NoneBot 通道由 ``core/event_bindings.py`` 用 ``on_command`` 绑定；官方 QQ Bot、
微信桥接等自定义通道没有 NoneBot matcher，需要在这里自行解析命令前缀、
匹配命令名/别名并把消息交给统一的 handler 签名：
``(event, adapter, send_func, finish_func)``。

能力门控：``CommandDef.required_capabilities`` 声明命令依赖的协议能力，
分发前用 :func:`base.bot_protocol.supports` 检查；缺少能力时由协议层直接
阻断并提示用户，命令文本不再进入普通消息管线（也不会被当成聊天内容发给 LLM）。
"""

from __future__ import annotations

import contextlib
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from base.bot_protocol import (
    CAP_EMOJI_REACTION,
    CAP_GROUP_SIGN,
    CAP_ONLINE_STATUS,
    CAP_SEND_POKE,
    supports,
)
from core.dispatcher import CommandDef, EventDispatcher
from core.dispatcher import dispatcher as default_dispatcher
from utils.infra.logger import logger

if TYPE_CHECKING:
    from base.events import MessageEvent

SendFunc = Callable[..., Awaitable[Any]]
FinishFunc = Callable[..., Awaitable[Any]]

# 能力标识 → 面向用户的中文说明
CAPABILITY_LABELS: dict[str, str] = {
    CAP_SEND_POKE: "戳一戳",
    CAP_EMOJI_REACTION: "表情回应",
    CAP_GROUP_SIGN: "群签到",
    CAP_ONLINE_STATUS: "在线状态设置",
}


def default_command_prefixes() -> set[str]:
    """读取配置中的命令前缀（``COMMAND_START``）。"""
    try:
        from config.config_loader import config

        prefixes = getattr(config, "command_start", None)
    except Exception:
        prefixes = None
    if not prefixes:
        return {"#"}
    return {str(prefix) for prefix in prefixes if str(prefix)}


def match_command(
    text: str,
    prefixes: set[str],
    dispatcher: EventDispatcher = default_dispatcher,
) -> CommandDef | None:
    """按命令前缀 + 命令名/别名匹配命令，未命中返回 ``None``。

    匹配规则：去掉前缀后取第一个 token，与命令名或别名**完全相等**才算命中；
    多个候选等价时取更长的那个（便于将来出现前缀型别名）。
    """
    stripped = (text or "").lstrip()
    if not stripped:
        return None

    matched_prefix = ""
    for prefix in sorted(prefixes, key=len, reverse=True):
        if prefix and stripped.startswith(prefix):
            matched_prefix = prefix
            break
    if not matched_prefix:
        return None

    body = stripped[len(matched_prefix) :].lstrip()
    if not body:
        return None
    token = body.split(maxsplit=1)[0]

    best: CommandDef | None = None
    best_len = 0
    for defn in dispatcher.commands.values():
        for candidate in (defn.name, *defn.aliases):
            if candidate == token and len(candidate) > best_len:
                best = defn
                best_len = len(candidate)
    return best


def missing_capabilities(defn: CommandDef, adapter: Any) -> list[str]:
    """返回命令需要、但当前协议不支持的能力标识列表。"""
    return sorted(
        capability
        for capability in defn.required_capabilities
        if not supports(adapter, capability)
    )


def _capability_blocked_message(capabilities: list[str]) -> str:
    labels = "、".join(CAPABILITY_LABELS.get(cap, cap) for cap in capabilities)
    return f"当前协议不支持该指令（缺少能力：{labels}）"


async def dispatch_command(
    event: MessageEvent,
    adapter: Any,
    send_func: SendFunc,
    finish_func: FinishFunc,
    *,
    prefixes: set[str] | None = None,
    dispatcher: EventDispatcher = default_dispatcher,
) -> bool:
    """尝试把一条消息当作命令分发。

    Returns:
        ``True`` = 已命中命令（无论执行成功、被能力阻断还是执行异常），
        调用方应停止后续消息管线；``False`` = 不是命令，继续普通消息流程。
    """
    text = ""
    with contextlib.suppress(Exception):
        text = event.get_plaintext() or ""
    if not text.strip():
        return False

    defn = match_command(
        text,
        prefixes if prefixes is not None else default_command_prefixes(),
        dispatcher,
    )
    if defn is None:
        return False

    missing = missing_capabilities(defn, adapter)
    if missing:
        logger.info(
            "命令 %r 被协议能力阻断（缺少：%s）", defn.name, ", ".join(missing)
        )
        with contextlib.suppress(Exception):
            await finish_func(_capability_blocked_message(missing))
        return True

    try:
        await defn.handler(event, adapter, send_func, finish_func)
    except Exception as e:
        logger.error(
            "命令 %r 执行异常: %s: %s", defn.name, type(e).__name__, e, exc_info=True
        )
        with contextlib.suppress(Exception):
            await finish_func("指令执行失败，请稍后再试")
    return True


__all__ = [
    "CAPABILITY_LABELS",
    "default_command_prefixes",
    "dispatch_command",
    "match_command",
    "missing_capabilities",
]
