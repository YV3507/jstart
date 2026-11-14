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
  出站：text, image, at, reply, face, music, share, mface,
        record, video, json, xml, contact, file, rps, dice,
        location, forward, poke（+ 兜底 fallthrough）

设计原则：
  - 无损转换：不支持的段类型使用 segment_to_onebot 泛化 fallthrough，保留原始数据
  - 自动学习：入站时检测 mface 段，自动建立商城表情 key→ID 映射（受配置控制）
  - 零依赖：本文件只依赖 OneBot V11 SDK 的基础类型，无 NoneBot 框架耦合

关联文档：
  - 协议无关消息模型：base/message.py
  - OneBot Bot 适配：adapters/onebot_v11/bot.py
  - 表情包映射：utils/text/meme_utils.py
"""


import contextlib

from nonebot.adapters.onebot.v11 import Message as OneBotMessage
from nonebot.adapters.onebot.v11 import MessageSegment as OneBotMessageSegment

from base.bot_protocol import ForwardNode
from base.identity import raw_id
from base.message import (
    IncomingMessage,
    IncomingSegment,
    OutgoingMessage,
    OutgoingSegment,
    expand_cq_segments,
)

from . import napcat_compat

CQ_NATIVE_PARSERS = {
    # CQ 码 → OneBot 原生消息段（OneBot 对四类能力均有原生段）
    "at": lambda data: OutgoingSegment.at(data.get("qq") or "all"),
    "face": lambda data: OutgoingSegment.face(str(data.get("id") or "0")),
    "reply": lambda data: OutgoingSegment("reply", {"id": str(data.get("id") or "0")}),
    "poke": lambda data: OutgoingSegment(
        "poke", {"type": "poke", "id": str(data.get("qq") or "0")}
    ),
}
"""OneBot 的「CQ 码 → 平台原生」解析字典（类属性暴露给适配器）。"""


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

    在完成基本转换后，自动检测并学习 mface 商城表情映射，
    并对 NapCat 入站 image 段做增强标注。

    Args:
        message: OneBot V11 消息实例

    Returns:
        协议无关的入站消息
    """
    segments = [segment_from_onebot(seg) for seg in message]
    # NapCat 入站增强：标记 image(file=marketface) 为 sub_type=marketface
    for seg in segments:
        napcat_compat.apply_napcat_inbound_image(seg)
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
        data = seg.data

        # NapCat 特殊处理：商城表情以 image(file=marketface) 段上报
        if seg.type == "image" and data.get("file") == "marketface":
            # NapCat image 型 mface 缺少 emoji_package_id/key，只有 file_id
            # 无法构建完整映射，静默跳过（非 mface 段不参与学习）
            continue

        if seg.type != "mface":
            continue

        key = (data.get("key") or "").strip()
        if not key:
            continue

        from utils.text.meme_utils import get_mface_map, set_mface_mapping
        if key in get_mface_map():
            continue
        with contextlib.suppress(Exception):
            set_mface_mapping(key, {
                "emoji_package_id": data.get("emoji_package_id", ""),
                "emoji_id": data.get("emoji_id", ""),
                "key": key,
                "summary": data.get("summary", ""),
            })


_OPTIONAL_IMAGE_KEYS = ("type", "name", "summary", "sub_type", "cache", "proxy", "timeout")
_OPTIONAL_RECORD_KEYS = ("magic", "name", "cache", "proxy", "timeout")
_OPTIONAL_VIDEO_KEYS = ("name", "thumb", "cache", "proxy", "timeout")


def _segment_with_optional(
    seg_type: str, base: dict, seg: OutgoingSegment, keys: tuple[str, ...]
) -> OneBotMessageSegment:
    """构造包含可选扩展字段的消息段（None 值不写入）。"""
    data = dict(base)
    for key in keys:
        val = seg.data.get(key)
        if val is not None:
            data[key] = val
    return OneBotMessageSegment(seg_type, data)  # type: ignore[call-arg]


def _convert_text(seg: OutgoingSegment) -> OneBotMessageSegment:
    return OneBotMessageSegment.text(seg.data.get("text", ""))


def _convert_image(seg: OutgoingSegment) -> OneBotMessageSegment:
    # OneBot v11 标准 + NapCat 扩展字段
    # 标准：file(必填), type(flash=闪照), cache, proxy, timeout
    # NapCat 扩展：name, summary, sub_type
    return _segment_with_optional(
        "image", {"file": seg.data.get("file", "")}, seg, _OPTIONAL_IMAGE_KEYS
    )


def _convert_at(seg: OutgoingSegment) -> OneBotMessageSegment:
    qq = seg.data.get("qq", "0")
    # OneBot v11 标准：qq="all" 表示 @全体成员，不能走 int() 转换
    if qq == "all":
        return OneBotMessageSegment("at", {"qq": "all"})  # type: ignore[call-arg]
    # 业务层使用命名空间 ID，OneBot 协议只接受平台原始 QQ 号
    return OneBotMessageSegment.at(int(raw_id(qq)))


def _convert_reply(seg: OutgoingSegment) -> OneBotMessageSegment:
    return OneBotMessageSegment.reply(int(seg.data.get("id", "0")))


def _convert_face(seg: OutgoingSegment) -> OneBotMessageSegment:
    return OneBotMessageSegment.face(int(seg.data.get("id", "0")))


def _convert_music(seg: OutgoingSegment) -> OneBotMessageSegment:
    music_type = seg.data.get("type", "")
    if music_type == "custom":
        # OneBot v11 标准：type=custom 为自定义音源
        # NapCat V4 规范使用 "singer" 字段名（对应 OneBot v11 标准的 "content"）
        # 优先读 content，回退到 singer，兼顾标准与 NapCat 命名差异
        content = seg.data.get("content") or seg.data.get("singer")
        return OneBotMessageSegment.music_custom(  # type: ignore[call-arg]
            url=seg.data.get("url", ""),
            audio=seg.data.get("audio", ""),
            title=seg.data.get("title", ""),
            content=content,
            img_url=seg.data.get("image"),
        )
    return OneBotMessageSegment.music(music_type, int(seg.data.get("id", "0")))


def _convert_share(seg: OutgoingSegment) -> OneBotMessageSegment:
    return OneBotMessageSegment.share(
        seg.data.get("url", ""),
        seg.data.get("title", ""),
        seg.data.get("content", ""),
        seg.data.get("image", ""),
    )


def _convert_mface(seg: OutgoingSegment) -> OneBotMessageSegment:
    return OneBotMessageSegment("mface", {
        "emoji_package_id": seg.data.get("emoji_package_id", ""),
        "emoji_id": seg.data.get("emoji_id", ""),
        "key": seg.data.get("key", ""),
        "summary": seg.data.get("summary", ""),
    })  # type: ignore[call-arg]


def _convert_record(seg: OutgoingSegment) -> OneBotMessageSegment:
    # 语音消息 — NapCat 扩展：支持 name 可选参数
    return _segment_with_optional(
        "record", {"file": seg.data.get("file", "")}, seg, _OPTIONAL_RECORD_KEYS
    )


def _convert_video(seg: OutgoingSegment) -> OneBotMessageSegment:
    # 短视频消息 — NapCat 扩展：支持 name、thumb 可选参数
    return _segment_with_optional(
        "video", {"file": seg.data.get("file", "")}, seg, _OPTIONAL_VIDEO_KEYS
    )


def _convert_json(seg: OutgoingSegment) -> OneBotMessageSegment:
    return OneBotMessageSegment.json(seg.data.get("data", ""))


def _convert_xml(seg: OutgoingSegment) -> OneBotMessageSegment:
    return OneBotMessageSegment.xml(seg.data.get("data", ""))


def _convert_contact(seg: OutgoingSegment) -> OneBotMessageSegment:
    # 推荐好友/群
    return OneBotMessageSegment.contact(
        seg.data.get("type", "qq"),
        int(seg.data.get("id", "0")),
    )


def _convert_file(seg: OutgoingSegment) -> OneBotMessageSegment:
    return OneBotMessageSegment("file", {
        "file": seg.data.get("file", ""),
        "name": seg.data.get("name", ""),
    })  # type: ignore[call-arg]


def _convert_rps(seg: OutgoingSegment) -> OneBotMessageSegment:
    return OneBotMessageSegment.rps()


def _convert_dice(seg: OutgoingSegment) -> OneBotMessageSegment:
    return OneBotMessageSegment.dice()


def _convert_location(seg: OutgoingSegment) -> OneBotMessageSegment:
    return OneBotMessageSegment.location(
        latitude=float(seg.data.get("lat", "0")),
        longitude=float(seg.data.get("lon", "0")),
        title=seg.data.get("title"),
        content=seg.data.get("content"),
    )


def _convert_forward(seg: OutgoingSegment) -> OneBotMessageSegment:
    # 合并转发段（引用已有转发消息）
    return OneBotMessageSegment.forward(seg.data.get("id", ""))


def _convert_poke(seg: OutgoingSegment) -> OneBotMessageSegment:
    # 戳一戳消息段（NapCat 推荐通过 group_poke/friend_poke API 发送，
    # 而非消息段方式。此段保留作为标准 OneBot v11 兼容。）
    return OneBotMessageSegment.poke(
        seg.data.get("type", ""),
        seg.data.get("id", ""),
    )


def _convert_markdown(seg: OutgoingSegment) -> OneBotMessageSegment:
    return OneBotMessageSegment("markdown", {
        "data": seg.data.get("data", ""),
    })  # type: ignore[call-arg]


def _convert_online_file(seg: OutgoingSegment) -> OneBotMessageSegment:
    # NapCat 扩展：在线文件消息段
    return OneBotMessageSegment("online_file", {
        "file_id": seg.data.get("file_id", ""),
    })  # type: ignore[call-arg]


def _convert_flash_transfer(seg: OutgoingSegment) -> OneBotMessageSegment:
    # NapCat 扩展：QQ 闪传消息段
    return OneBotMessageSegment("flash_transfer", dict(seg.data))  # type: ignore[call-arg]


def _convert_lightapp(seg: OutgoingSegment) -> OneBotMessageSegment:
    # 小程序卡片消息段
    return OneBotMessageSegment("lightapp", dict(seg.data))  # type: ignore[call-arg]


_SEGMENT_CONVERTERS = {
    "text": _convert_text,
    "image": _convert_image,
    "at": _convert_at,
    "reply": _convert_reply,
    "face": _convert_face,
    "music": _convert_music,
    "share": _convert_share,
    "mface": _convert_mface,
    "record": _convert_record,
    "video": _convert_video,
    "json": _convert_json,
    "xml": _convert_xml,
    "contact": _convert_contact,
    "file": _convert_file,
    "rps": _convert_rps,
    "dice": _convert_dice,
    "location": _convert_location,
    "forward": _convert_forward,
    "poke": _convert_poke,
    "markdown": _convert_markdown,
    "online_file": _convert_online_file,
    "flash_transfer": _convert_flash_transfer,
    "lightapp": _convert_lightapp,
}


def segment_to_onebot(seg: OutgoingSegment) -> OneBotMessageSegment:
    """将协议无关的 OutgoingSegment 转换为 OneBotMessageSegment。

    支持的段类型见 _SEGMENT_CONVERTERS；不支持的段类型通过泛化
    fallthrough 保留原始数据。

    注：NapCat 模式下不可发送的段类型（share/location）由
    napcat_compat.apply_napcat_segment_fallback 自动转为文本描述。

    Args:
        seg: 协议无关的出站消息段

    Returns:
        OneBot V11 消息段实例
    """
    # NapCat 模式 fallback：将不支持的段类型转为文本
    napcat_fallback = napcat_compat.apply_napcat_segment_fallback(seg)
    if isinstance(napcat_fallback, OutgoingSegment):
        return OneBotMessageSegment(napcat_fallback.type, napcat_fallback.data)  # type: ignore[call-arg]

    converter = _SEGMENT_CONVERTERS.get(seg.type)
    if converter is not None:
        return converter(seg)
    # 兜底 fallthrough：不支持的段类型直接透传，保留原始数据
    return OneBotMessageSegment(seg.type, seg.data)  # type: ignore[call-arg]


def outgoing_to_onebot(message: OutgoingMessage) -> OneBotMessage:
    """将协议无关的 OutgoingMessage 转换为 OneBotMessage。

    Args:
        message: 协议无关的出站消息

    Returns:
        OneBot V11 消息实例
    """
    segments = [
        segment_to_onebot(seg)
        for seg in expand_cq_segments(message.segments, CQ_NATIVE_PARSERS)
    ]
    return OneBotMessage(segments)


def forward_nodes_to_onebot(nodes: list[ForwardNode]) -> list[dict]:
    """将 ForwardNode 列表转换为 OneBot 合并转发消息的节点格式。

    支持两种节点模式：
      1. 自定义节点：使用 name/uin/content 构造伪造消息
      2. 引用节点：使用 ref_id 引用已有消息

    NapCat 模式下额外处理：
      - 自动将 user_id 从 str 转为 int，满足 NapCat protobuf 协议要求

    Args:
        nodes: 协议无关的转发节点列表

    Returns:
        OneBot 合并转发节点字典列表，格式：
        - 自定义节点：[{"type": "node", "data": {"nickname": str, "user_id": str/int, "content": OneBotMessage}}, ...]
        - 引用节点：[{"type": "node", "data": {"id": str}}, ...]
    """
    result = []
    for node in nodes:
        if node.ref_id:
            # 引用节点：引用已有消息
            result.append({
                "type": "node",
                "data": {
                    "id": node.ref_id,
                },
            })
        else:
            # 自定义节点
            content = outgoing_to_onebot(node.content)
            result.append({
                "type": "node",
                "data": {
                    "nickname": node.name,
                    "user_id": node.uin or "0",
                    "content": content,
                },
            })
    return napcat_compat.apply_napcat_forward_nodes(result)
