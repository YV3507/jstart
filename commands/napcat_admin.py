"""
NapCat 扩展管理员命令。

提供 NapCat 私有 API 的管理命令封装（表情回应、群签到、在线状态），
所有命令遵循 (event, adapter, send_func, finish_func) 协议前置模式。

回退策略：
  - NapCat 模式：正常调用
  - 标准 OneBot / 微信桥接：通过 is_api_error() 检测并给出友好提示
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from nonebot.exception import FinishedException

from utils.infra.decorators import check_admin
from utils.infra.errors import is_api_error
from utils.infra.logger import logger

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from base.bot_protocol import BotProtocol
    from base.events import MessageEvent


_CQ_REPLY_RE = re.compile(r"\[CQ:reply,id=(\d+)\]")


def _ids_from_plaintext(event: "MessageEvent") -> tuple[str, str]:
    """方式1：纯文本参数 /贴表情 <消息ID> <表情ID>。"""
    parts = event.get_plaintext().split(maxsplit=2)
    if len(parts) >= 3:
        return parts[1].strip(), parts[2].strip()
    return "", ""


def _ids_from_segments(segments) -> tuple[str, str]:
    """方式2：从消息段提取（回复+表情 / 纯表情）。"""
    message_id = ""
    emoji_id = ""
    for seg in segments:
        if seg.type == "reply" and not message_id:
            message_id = seg.data.get("id", "")
        elif seg.type == "face" and not emoji_id:
            emoji_id = seg.data.get("id", "")
    return message_id, emoji_id


def _reply_id_from_reply_attr(original: object) -> str:
    reply_attr = getattr(original, "reply", None)
    if reply_attr is None:
        return ""
    msg_id = None
    if hasattr(reply_attr, "data"):
        msg_id = reply_attr.data.get("id", "")
    elif isinstance(reply_attr, dict):
        msg_id = reply_attr.get("id", "")
    elif hasattr(reply_attr, "message_id"):
        msg_id = str(reply_attr.message_id)
    if msg_id and str(msg_id) != "0":
        return str(msg_id)
    return ""


def _reply_id_from_original_event(event: "MessageEvent") -> str:
    """方式3：回复信息不在消息段中（NapCat 在文字+回复时不包含 reply 段）。"""
    try:
        original = event.extra.get("original_event")
        if original is None:
            return ""
    except Exception:
        return ""
    try:
        message_id = _reply_id_from_reply_attr(original)
        if message_id:
            return message_id
        raw_msg = getattr(original, "raw_message", "") or ""
        match = _CQ_REPLY_RE.search(raw_msg)
        return match.group(1) if match else ""
    except Exception:
        return ""


def _reply_id_from_raw_elements(event: "MessageEvent") -> str:
    """方式4：NapCat 专有 raw.elements replyElement（ID 可能非 OneBot 格式）。"""
    try:
        raw = event.extra["original_event"].raw
    except Exception:
        return ""
    try:
        for elem in raw.get("elements", []):
            reply_elem = elem.get("replyElement") or {}
            for key in ("replayMsgId", "replayMsgSeq"):
                val = reply_elem.get(key) or ""
                if val and str(val) != "0":
                    return str(val)
    except Exception:
        return ""
    return ""


def _resolve_target_ids(event: "MessageEvent") -> tuple[str, str]:
    """按四种方式依次补齐消息 ID 与表情 ID。"""
    message_id, emoji_id = _ids_from_plaintext(event)
    if not message_id or not emoji_id:
        seg_message_id, seg_emoji_id = _ids_from_segments(event.message.segments)
        message_id = message_id or seg_message_id
        emoji_id = emoji_id or seg_emoji_id
    if not message_id:
        message_id = _reply_id_from_original_event(event)
    if not message_id:
        message_id = _reply_id_from_raw_elements(event)
    return message_id, emoji_id


async def handle_emoji_like(
    event: "MessageEvent",
    adapter: "BotProtocol",
    send_func: Callable[..., Awaitable[None]],
    finish_func: Callable[..., Awaitable[None]],
) -> None:
    """给指定消息点表情回应。

    支持两种触发方式（二选一）：
      1. 纯文本：/贴表情 <消息ID> <表情ID>
         示例：/贴表情 123456 128516
      2. 回复+表情：回复目标消息 + 发送 /贴表情 [附带一个表情]
         示例：回复一条消息，发送 "/贴表情" + 小黄豆表情
    """
    if not await check_admin(event.user_id, finish_func):
        return

    message_id, emoji_id = _resolve_target_ids(event)
    if not message_id or not emoji_id:
        await finish_func("用法：/贴表情 <消息ID> <表情ID>\n"
                          "  或回复目标消息后发送 /贴表情 + 表情")
        return

    # NapCat set_msg_emoji_like 要求 emoji_id 为 int；消息段 data 中的 id 是 str
    try:
        emoji_id_int = int(emoji_id)
        message_id_int = int(message_id)
    except (ValueError, TypeError):
        await finish_func("消息ID或表情ID无效，请输入数字")
        return

    try:
        result = await adapter.call_api(
            "set_msg_emoji_like",
            message_id=message_id_int,
            emoji_id=emoji_id_int,
        )
        if is_api_error(result):
            await finish_func(f"贴表情失败：{result}")
        else:
            # 成功时静默结束，不发送消息
            await finish_func()
    except FinishedException:
        raise
    except Exception as e:
        logger.error(f"set_msg_emoji_like 失败: {e}")
        await finish_func("贴表情失败：当前协议不支持此功能")


async def handle_group_sign(
    event: "MessageEvent",
    adapter: "BotProtocol",
    send_func: Callable[..., Awaitable[None]],
    finish_func: Callable[..., Awaitable[None]],
) -> None:
    """群签到。

    用法：/签到 [群号]  — 不指定群号时默认当前群
    """
    if not await check_admin(event.user_id, finish_func):
        return

    parts = event.get_plaintext().split(maxsplit=1)
    group_id = parts[1].strip() if len(parts) > 1 and parts[1].strip() else event.group_id

    if not group_id:
        await finish_func("私聊中请指定群号：/签到 <群号>")
        return

    try:
        result = await adapter.call_api("set_group_sign", group_id=group_id)
        if is_api_error(result):
            await finish_func(f"签到失败：{result}")
        else:
            await finish_func(f"群 {group_id} 签到成功")
    except FinishedException:
        raise
    except Exception as e:
        logger.error(f"set_group_sign 失败: {e}")
        await finish_func("签到失败：当前协议不支持群签到功能")


async def handle_set_online_status(
    event: "MessageEvent",
    adapter: "BotProtocol",
    send_func: Callable[..., Awaitable[None]],
    finish_func: Callable[..., Awaitable[None]],
) -> None:
    """设置在线状态。

    用法：/在线状态 <状态码>
    状态码：10=在线, 20=离开, 30=忙碌, 40=请勿打扰, 50=隐身
    示例：/在线状态 10
    """
    if not await check_admin(event.user_id, finish_func):
        return

    parts = event.get_plaintext().split(maxsplit=1)
    if len(parts) < 2:
        await finish_func("用法：/在线状态 <状态码>\n10=在线 20=离开 30=忙碌 40=请勿打扰 50=隐身")
        return

    status_map = {
        "10": ("在线", 10, 0),
        "20": ("离开", 20, 0),
        "30": ("忙碌", 30, 0),
        "40": ("请勿打扰", 40, 0),
        "50": ("隐身", 50, 1000),
    }

    code = parts[1].strip()
    if code not in status_map:
        await finish_func("无效状态码。可用：10=在线 20=离开 30=忙碌 40=请勿打扰 50=隐身")
        return

    label, status, ext = status_map[code]
    try:
        result = await adapter.call_api("set_online_status", status=status, ext_status=ext)
        if is_api_error(result):
            await finish_func(f"设置状态失败：{result}")
        else:
            await finish_func(f"在线状态已设置为：{label}")
    except FinishedException:
        raise
    except Exception as e:
        logger.error(f"set_online_status 失败: {e}")
        await finish_func("设置状态失败：当前协议不支持设置在线状态")
