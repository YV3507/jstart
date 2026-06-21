# adapters/onebot_v11/message.py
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
    return IncomingSegment(type=seg.type, data=dict(seg.data))


def incoming_from_onebot(message: OneBotMessage) -> IncomingMessage:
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
    if seg.type == "text":
        return OneBotMessageSegment.text(seg.data.get("text", ""))
    elif seg.type == "image":
        return OneBotMessageSegment.image(seg.data.get("file", ""))
    elif seg.type == "at":
        return OneBotMessageSegment.at(seg.data.get("qq", "0"))
    elif seg.type == "reply":
        return OneBotMessageSegment.reply(seg.data.get("id", "0"))
    elif seg.type == "face":
        return OneBotMessageSegment.face(seg.data.get("id", "0"))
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
        })
    else:
        return OneBotMessageSegment(seg.type, seg.data)


def outgoing_to_onebot(message: OutgoingMessage) -> OneBotMessage:
    segments = [segment_to_onebot(seg) for seg in message.segments]
    return OneBotMessage(segments)


def forward_nodes_to_onebot(nodes: List[ForwardNode]) -> List[dict]:
    result = []
    for node in nodes:
        content = outgoing_to_onebot(node.content)
        result.append({
            "type": "node",
            "data": {
                "name": node.name,
                "uin": node.uin,
                "content": content,
            },
        })
    return result
