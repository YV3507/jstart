"""
消息降级模块 — CQ 码 → 微信可读文本标签。

职责：
  将 OneBot 协议的 CQ 码消息段替换为微信可读的纯文本描述。
  纯函数，无状态，可独立测试。

设计：
  - 所有 CQ 码正则集中在模块级常量中，单一真实来源
  - degrade_reply() 是唯一的公开函数，接收文本返回降级后的文本
  - 不依赖任何 WeChatBotAdapter 或 SDK 实例

使用方式：
    from adapters.wechat.degrade import degrade_reply
    clean_text = degrade_reply("[CQ:image,file=a.jpg]")  # → "[图片]"
"""

import re

# ── CQ 码正则（用于 text_only 降级模式） ─────────────────────────
_CQ_IMAGE_PATTERN = re.compile(r'\[CQ:image,[^\]]*\]')
_CQ_RECORD_PATTERN = re.compile(r'\[CQ:record,[^\]]*\]')
_CQ_VIDEO_PATTERN = re.compile(r'\[CQ:video,[^\]]*\]')
_CQ_FACE_PATTERN = re.compile(r'\[CQ:face,[^\]]*\]')

# 按替换优先级排序（先长匹配后短匹配，实际无冲突）
_CQ_REPLACEMENTS = [
    (_CQ_IMAGE_PATTERN, "[图片]"),
    (_CQ_RECORD_PATTERN, "[语音]"),
    (_CQ_VIDEO_PATTERN, "[视频]"),
    (_CQ_FACE_PATTERN, "[表情]"),
]


def degrade_reply(text: str | None) -> str:
    """
    将文本中的 CQ 码降级为微信可读的文本标签。

    CQ 码是 OneBot 协议的消息段格式，WeChat SDK 无法识别。
    此函数将所有 CQ 码替换为对应的文字描述。

    Args:
        text: 可能含 CQ 码的原始文本

    Returns:
        降级后的纯文本，None 输入返回空字符串
    """
    if not text:
        return text or ""
    result = text
    for pattern, replacement in _CQ_REPLACEMENTS:
        result = pattern.sub(replacement, result)
    return result
