# adapters/wechat/message.py
"""
微信消息文本提取工具

职责：
  在协议前置架构中，"协议层"的 WeChat 端无需消息段双向转换
  （微信只有文本），但 bridge 原有的消息降级逻辑（图片→[图片]、
  文件→[文件:xxx] 等）需要保留作为 BotProtocol.send_message()
  的预处理步骤——将 OneBot 风格的回复消息降级为微信可发的纯文本。

  本模块提供纯函数工具集，无 WeChatBot SDK 依赖，可在任何地方导入。

设计原则：
  - 所有适配逻辑完全封装在此模块内
  - 图片/文件/视频等非文本内容降级为文本描述
  - 支持占位文本（无有效内容时）

钩子注入：
  - try_resolve_meme_label: 可选回调，输入文件路径，输出表情标签文本
    由 adapters/wechat/bot.py 在初始化时注入，实现表情包哈希→标签的只读查询
"""

import re
from collections.abc import Callable

from base.message import expand_cq_segments
from utils.infra.logger import logger

CQ_NATIVE_PARSERS = {
    # 微信通道只有文本：@ / 表情 / 引用 / 戳一戳 均降级为可读文本占位，
    # 与现有 onebot_message_to_text 的降级口径保持一致。
    "at": lambda data: f"[@{data.get('qq') or ''}]",
    "face": lambda _data: "[表情]",
    "reply": lambda _data: "[引用]",
    "poke": lambda _data: "[戳一戳]",
}
"""微信的「CQ 码 → 平台原生」解析字典（全部降级为文本）。"""

_HASH_PATTERN = re.compile(r"([0-9a-fA-F]{64})")

try_resolve_meme_label: Callable[[str], str | None] | None = None
"""
外部注入的表情包标签解析回调。

签名: (file_path: str) -> Optional[str]
  输入：OneBot image 段 data.file 的值（URL、本地路径或 file:// URI）
  输出：匹配的标签名（如 "开心"），或 None（未匹配）

注入时机：由 WeChatBotAdapter.__init__() 在启动时设置。
默认值：None，此时图片降级为 generic "[图片]" 或 "[表情]"。
"""


def _detect_media_type(msg) -> str | None:
    """检测微信消息的媒体类型（影子函数，仅在消息对象有 type 属性时有效）。"""
    try:
        return getattr(msg, "type", None)
    except Exception:
        return None


def wechat_to_text(msg) -> str:
    """
    将微信 SDK 消息对象降级为纯文本。

    优先级：media_label > text（媒体消息的 msg.text 可能含 CDN URL，须降级为标签）

    如果消息包含引用（quoted_message / ref_msg），会在文本前追加引用内容，
    格式与主项目 parser 一致：`（回复的消息：...）`

    Args:
        msg: wechatbot-sdk IncomingMessage 对象

    Returns:
        提取的纯文本字符串，至少为 "[空消息]"
    """
    if not msg:
        return "[空消息]"

    quoted_prefix = _extract_quoted_text(msg)

    media_type = _detect_media_type(msg)
    # 媒体消息：SDK 会把图片 CDN URL 等非文本内容塞进 msg.text，
    # 必须优先按类型降级为文本标签，避免 CDN 链接进入 LLM 上下文
    if media_type in ("image", "voice", "video", "file"):
        label = None
        if media_type == "image":
            label = "[图片]"
        elif media_type == "voice":
            label = "[语音]"
        elif media_type == "video":
            label = "[视频]"
        elif media_type == "file":
            try:
                file_name = msg.files[0].file_name if msg.files else ""
                label = f"[文件: {file_name}]" if file_name else "[文件]"
            except Exception:
                label = "[文件]"
        if label:
            return quoted_prefix + " " + label if quoted_prefix else label

    text = getattr(msg, "text", "") or ""
    if text.strip():
        result = text.strip()
        if quoted_prefix:
            result = quoted_prefix + "\n" + result
        return result

    if quoted_prefix:
        return quoted_prefix

    return "[非文本消息]"


def _extract_quoted_text(msg) -> str:
    """
    从微信消息中提取引用消息的文本摘要。

    解析策略（按优先级）：
      1. SDK 层：msg.quoted_message.text / title
      2. 原始层：raw.item_list[i].ref_msg.message_item，按 type 分类处理
      3. iLink 平台限制：部分类型的引用消息不暴露原文，返回通用标记

    Args:
        msg: wechatbot-sdk 消息对象

    Returns:
        引用消息文本行（如 "（回复的消息：你好）"），无引用时为空字符串
    """
    quoted = getattr(msg, "quoted_message", None)
    if quoted is not None:
        quoted_text = (getattr(quoted, "text", None) or "").strip()
        quoted_title = (getattr(quoted, "title", None) or "").strip()
        resolved = quoted_text or quoted_title
        if resolved:
            return f"（回复的消息：{resolved}）"

    raw = getattr(msg, "raw", None)
    if raw is None:
        return ""

    try:
        item_list = raw.get("item_list", [])
        for item in item_list:
            ref_msg = item.get("ref_msg")
            if ref_msg is None:
                continue
            msg_item = ref_msg.get("message_item") or {}
            ref_result = _parse_message_item(msg_item)
            if ref_result:
                return ref_result
    except Exception as e:
        # iLink 引用消息结构解析失败：降级为空字符串，留 debug 日志便于排障
        logger.debug(f"解析微信引用消息结构失败: {e}")

    return ""


def _parse_message_item(msg_item: dict | None) -> str:
    """
    解析 iLink message_item 为引用消息文本行。

    iLink 返回的引用消息结构因消息类型不同而不同：
      type=1: text_item.text（普通文本）
      type=2: image_item（图片）
      type=3: voice_item + asr_text（语音）
      type=4: video_item（视频）
      type=5: file_item（文件）
      type=8: unsupported_item（iLink 不暴露原文内容，仅返回引用关系）
      其他:  未知类型降级

    Args:
        msg_item: iLink 协议中的 message_item 字典

    Returns:
        引用消息文本行，如 "（回复的消息：你好）" 或空字符串
    """
    if not isinstance(msg_item, dict):
        return ""

    item_type = msg_item.get("type", 0)

    if item_type == 1:
        text_item = msg_item.get("text_item") or {}
        ref_text = text_item.get("text", "").strip()
        if ref_text:
            return f"（回复的消息：{ref_text}）"

    elif item_type == 2:
        return "（回复的消息：[图片]）"

    elif item_type == 3:
        voice_item = msg_item.get("voice_item") or {}
        asr = voice_item.get("asr_text", "").strip()
        if asr:
            return f"（回复的消息：[语音: {asr}]）"
        return "（回复的消息：[语音]）"

    elif item_type == 4:
        return "（回复的消息：[视频]）"

    elif item_type == 5:
        file_item = msg_item.get("file_item") or {}
        file_name = file_item.get("file_name", "").strip()
        if file_name:
            return f"（回复的消息：[文件: {file_name}]）"
        return "（回复的消息：[文件]）"

    elif item_type == 8:
        return "（回复的消息：[引用]）"

    return ""


def _resolve_image_label(file_path: str | None, use_meme_label: bool = True) -> str:
    """
    将 image 消息段的 file 字段解析为微信端可读的文本标签。

    解析策略（按优先级）：
      1. 取 path 的最后一段文件名（去掉查询参数），如 "abc123.jpg"
      2. 若 use_meme_label 且文件名含 64 位 hex 哈希，且 try_resolve_meme_label 已注入，
         则通过回调查询表情包标签 → 返回 "[表情：开心]"
      3. 降级为 "[图片]"

    Args:
        file_path: OneBot image 段 data.file 的值，可能是 URL、本地路径或 file:// URI
        use_meme_label: 是否查询 memes.db 解析表情标签（text_only 降级模式传 False）

    Returns:
        文本标签字符串，如 "[图片]" 或 "[表情：开心]"
    """
    if not file_path:
        return "[图片]"

    path_only = file_path.split("?")[0].split("#")[0]

    if use_meme_label and try_resolve_meme_label:
        m = _HASH_PATTERN.search(file_path)
        if m:
            tag = try_resolve_meme_label(m.group(1))
            if tag:
                return f"[表情：{tag}]"

    filename = path_only.rsplit("/", 1)[-1] if "/" in path_only else path_only
    stem = filename.rsplit(".", 1)[0] if "." in filename else filename
    if _HASH_PATTERN.fullmatch(stem):
        return "[表情]"

    return "[图片]"


def onebot_message_to_text(message, use_meme_label: bool = True) -> str:
    """
    将 OneBot V11 message 字段转换为纯文本（用于发送到微信）。

    这是 BotProtocol 发送链路的最后一步：
    OutgoingMessage → OneBotMessageSegment[] → onebot_message_to_text() → 纯文本 → WeChat

    同时支持传统 OneBot dict 列表和协议前置 OutgoingMessage/OutgoingSegment。

    Args:
        message: OneBot 消息内容，可以是字符串、消息段数组、Message 对象、
                 OutgoingMessage 或 OutgoingSegment
        use_meme_label: 是否查询 memes.db 解析图片表情标签
            （WECHAT_DEGRADE_MODE=text_only 时传 False，所有非文本段统一降为通用文字标记）

    Returns:
        提取的纯文本字符串，至少为 "[空消息]"
    """
    from base.message import OutgoingMessage, OutgoingSegment

    if isinstance(message, OutgoingMessage):
        return onebot_message_to_text(
            expand_cq_segments(message.segments, CQ_NATIVE_PARSERS),
            use_meme_label=use_meme_label,
        )
    if isinstance(message, OutgoingSegment):
        return onebot_message_to_text([message], use_meme_label=use_meme_label)

    if isinstance(message, str):
        return message

    if isinstance(message, list):
        parts = []
        for seg in message:
            if isinstance(seg, OutgoingSegment):
                seg_type = seg.type
                seg_data = seg.data
                if seg_type == "text":
                    parts.append(seg_data.get("text", ""))
                elif seg_type == "image":
                    label = _resolve_image_label(seg_data.get("file", ""), use_meme_label)
                    parts.append(label)
                elif seg_type == "face":
                    parts.append("[表情]")
                elif seg_type == "record":
                    parts.append("[语音]")
                elif seg_type == "at":
                    qq = seg_data.get("qq", "")
                    parts.append(f"[@{qq}]")
                elif seg_type == "reply":
                    parts.append("[引用]")
                elif seg_type == "mface":
                    if use_meme_label:
                        key = seg_data.get("key", "") or seg_data.get("summary", "[商城表情]")
                        parts.append(f"[{key}]")
                    else:
                        parts.append("[表情]")
                else:
                    text_val = seg_data.get("text", "")
                    if text_val:
                        parts.append(text_val)
            elif isinstance(seg, dict):
                seg_type = seg.get("type", "")
                seg_data = seg.get("data", {})
                if seg_type == "text":
                    parts.append(seg_data.get("text", ""))
                elif seg_type == "image":
                    label = _resolve_image_label(seg_data.get("file", ""), use_meme_label)
                    parts.append(label)
                elif seg_type == "face":
                    parts.append("[表情]")
                elif seg_type == "record":
                    parts.append("[语音]")
                elif seg_type == "at":
                    qq = seg_data.get("qq", "")
                    parts.append(f"[@{qq}]")
                elif seg_type == "reply":
                    parts.append("[引用]")
                elif seg_type == "mface":
                    if use_meme_label:
                        key = seg_data.get("key", "") or seg_data.get("summary", "[商城表情]")
                        parts.append(f"[{key}]")
                    else:
                        parts.append("[表情]")
                else:
                    text_val = seg_data.get("text", "")
                    if text_val:
                        parts.append(text_val)
            elif isinstance(seg, str):
                parts.append(seg)
        return "".join(parts) if parts else "[空消息]"

    return str(message)
