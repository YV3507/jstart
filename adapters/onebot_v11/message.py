# adapters/onebot_v11/message.py
"""
OneBot V11 消息模型双向转换 — 协议无关 ↔ OneBot 原生格式。

职责：
  在 base.message 中定义的协议无关消息模型与 OneBot V11 原生消息格式之间
  做双向转换，使业务代码操作统一消息模型，适配层负责平台差异适配。

转换方向：
  - 入站（Incoming）：OneBotMessage → IncomingMessage（接收消息时）
  - 出站（Outgoing）：OutgoingMessage → OneBotMessage（发送消息时）
  - 转发节点：ForwardNode → OneBot 转发节点格式（合并转发场景）

支持的段类型：
  入站：text, image, at, reply, forward, face, mface, ...（全量支持）
  出站：text, image, at, reply, face, music, share, mface（+ 兜底 fallthrough）

设计原则：
  - 无损转换：不支持的段类型使用 segment_to_onebot 泛化 fallthrough，保留原始数据
  - 自动学习：入站时检测 mface 段，自动建立商城表情 key→ID 映射（受配置控制）
  - 零依赖：本文件只依赖 OneBot V11 SDK 的基础类型，无 NoneBot 框架耦合

关联文档：
  - 协议无关消息模型：base/message.py
  - OneBot Bot 适配：adapters/onebot_v11/bot.py
  - 表情包映射：utils/text/meme_utils.py
"""

from typing import List

from nonebot.adapters.onebot.v11 import Message as OneBotMessage
from nonebot.adapters.onebot.v11 import MessageSegment as OneBotMessageSegment

from base.message import (
    IncomingMessage,
    IncomingSegment,
    OutgoingMessage,
    OutgoingSegment,
)
from base.bot_protocol import ForwardNode


def segment_from_onebot(seg: OneBotMessageSegment) -> IncomingSegment:
    """将 OneBotMessageSegment 转换为协议无关的 IncomingSegment。

    Args:
        seg: OneBot V11 消息段

    Returns:
        协议无关的入站消息段（浅拷贝 data 防止外部修改）
    """
    return IncomingSegment(type=seg.type, data=dict(seg.data))


def incoming_from_onebot(message: OneBotMessage) -> IncomingMessage:
    """将 OneBotMessage 转换为协议无关的 IncomingMessage。

    在完成基本转换后，自动检测并学习 mface 商城表情映射。

    Args:
        message: OneBot V11 消息实例

    Returns:
        协议无关的入站消息
    """
    segments = [segment_from_onebot(seg) for seg in message]
    _try_learn_mface(segments)
    return IncomingMessage(segments=segments)


def _try_learn_mface(segments: list) -> None:
    """自动学习收到的 mface 商城表情映射。

    当 enable_auto_learn_mface 开启、mface 段包含非空 key 且该 key
    尚未存在于 _TAG_MFACE_MAP 时，自动注册映射并持久化。
    与 enable_auto_collect_meme（自动收集图片到本地表情库）独立控制。
    """
    try:
        from core.config_view import HandlerConfig
        cfg = HandlerConfig.from_global()
        if not cfg.enable_auto_learn_mface:
            return
    except Exception:
        return

    for seg in segments:
        if seg.type != "mface":
            continue
        data = seg.data
        key = (data.get("key") or "").strip()
        if not key:
            continue
        from utils.text.meme_utils import get_mface_map, set_mface_mapping
        if key in get_mface_map():
            continue
        try:
            set_mface_mapping(key, {
                "emoji_package_id": data.get("emoji_package_id", ""),
                "emoji_id": data.get("emoji_id", ""),
                "key": key,
                "summary": data.get("summary", ""),
            })
        except Exception:
            pass


def segment_to_onebot(seg: OutgoingSegment) -> OneBotMessageSegment:
    """将协议无关的 OutgoingSegment 转换为 OneBotMessageSegment。

    支持的段类型：text, image, at, reply, face, music, share, mface。
    不支持的段类型通过泛化 fallthrough 保留原始数据。

    Args:
        seg: 协议无关的出站消息段

    Returns:
        OneBot V11 消息段实例
    """
    if seg.type == "text":
        return OneBotMessageSegment.text(seg.data.get("text", ""))
    elif seg.type == "image":
        return OneBotMessageSegment.image(seg.data.get("file", ""))
    elif seg.type == "at":
        return OneBotMessageSegment.at(int(seg.data.get("qq", "0")))
    elif seg.type == "reply":
        return OneBotMessageSegment.reply(int(seg.data.get("id", "0")))
    elif seg.type == "face":
        return OneBotMessageSegment.face(int(seg.data.get("id", "0")))
    elif seg.type == "music":
        return OneBotMessageSegment.music(
            seg.data.get("type", ""),
            seg.data.get("id", ""),
        )
    elif seg.type == "share":
        return OneBotMessageSegment.share(
            seg.data.get("url", ""),
            seg.data.get("title", ""),
            seg.data.get("content", ""),
            seg.data.get("image", ""),
        )
    elif seg.type == "mface":
        return OneBotMessageSegment("mface", {
            "emoji_package_id": seg.data.get("emoji_package_id", ""),
            "emoji_id": seg.data.get("emoji_id", ""),
            "key": seg.data.get("key", ""),
            "summary": seg.data.get("summary", ""),
        })  # type: ignore[call-arg]
    else:
        # 兜底 fallthrough：不支持的段类型直接透传，保留原始数据
        return OneBotMessageSegment(seg.type, seg.data)  # type: ignore[call-arg]


def outgoing_to_onebot(message: OutgoingMessage) -> OneBotMessage:
    """将协议无关的 OutgoingMessage 转换为 OneBotMessage。

    Args:
        message: 协议无关的出站消息

    Returns:
        OneBot V11 消息实例
    """
    segments = [segment_to_onebot(seg) for seg in message.segments]
    return OneBotMessage(segments)


def forward_nodes_to_onebot(nodes: List[ForwardNode]) -> List[dict]:
    """将 ForwardNode 列表转换为 OneBot 合并转发消息的节点格式。

    每个节点包含 name（发送者昵称）、uin（发送者QQ号）、content（消息内容）。

    Args:
        nodes: 协议无关的转发节点列表

    Returns:
        OneBot 合并转发节点字典列表，格式：
        [{"type": "node", "data": {"name": str, "uin": str, "content": OneBotMessage}}, ...]
    """
    result = []
    for node in nodes:
        content = outgoing_to_onebot(node.content)
        result.append({
            "type": "node",
            "data": {
                "name": node.name,
                "uin": int(node.uin) if node.uin else 0,
                "content": content,
            },
        })
    return result
