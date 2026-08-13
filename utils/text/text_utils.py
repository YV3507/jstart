# utils/text/text_utils.py
"""
文本工具与日志辅助函数

从 utils/infra/logger 拆分而来，职责：
  - mask_qq()      : QQ 号脱敏
  - truncate_msg() : 消息截断显示
  - log_sent_message() : 记录已发送消息日志
  - markdown_to_text() : Markdown → 纯文本（保留 [表情:XX] 标识符）
"""

import re

from utils.infra.logger import logger


def mask_qq(qq: int | str | None) -> str:
    """QQ 号脱敏：长度 ≤6 全遮蔽，否则保留首 3 尾 3 位，中间用 * 填充。"""
    if qq is None:
        # None 表示"未知账号"，返回 N/A 而非 "****"（后者会误导为真实脱敏号）
        return "N/A"
    s = str(qq)
    length = len(s)
    if length <= 6:
        return "*" * length
    return s[:3] + "*" * (length - 6) + s[-3:]


def truncate_msg(msg: str, max_len: int = 100) -> str:
    """截断消息用于日志显示：换行替换为空格，超长追加省略号。"""
    if not msg:
        return ""
    msg = msg.replace("\n", " ").replace("\r", "")
    return msg[:max_len] + "..." if len(msg) > max_len else msg


def log_sent_message(event, reply_text: str = "", is_forward: bool = False, segment_count: int = 0):
    """记录已发送消息日志：区分群聊/私聊/未知事件，账号与群号脱敏。"""
    # 协议无关事件的 group_id 属性恒存在（私聊时为 None），
    # 需按值判断而非 hasattr，避免私聊被误记为群聊。
    group_id = getattr(event, "group_id", None)
    if group_id is not None:
        group_id = mask_qq(group_id)
        user_id = mask_qq(event.user_id)
        if is_forward:
            logger.success(
                f"[message.group.reply]: Reply to {user_id}@[群:{group_id}] via forward message ({segment_count} segments)"
            )
        else:
            truncated = truncate_msg(reply_text)
            logger.success(
                f"[message.group.reply]: Reply to {user_id}@[群:{group_id}] '{truncated}'"
            )
    elif hasattr(event, "user_id"):
        user_id = mask_qq(event.user_id)
        if is_forward:
            logger.success(
                f"[message.private.reply]: Reply to {user_id} via forward message ({segment_count} segments)"
            )
        else:
            truncated = truncate_msg(reply_text)
            logger.success(
                f"[message.private.reply]: Reply to {user_id} '{truncated}'"
            )
    else:
        logger.success(f"Sent message: {truncate_msg(reply_text)}")


# ── 表情标记占位符（防止 markdown 清理误伤） ─────────────────
_MEME_PLACEHOLDER = "\x00MEME_PLACEHOLDER_"
_MEME_PATTERN = re.compile(r"\[表情:(.*?)\]")


def _protect_meme_tags(text: str) -> tuple[str, list[str]]:
    """将 [表情:XX] 替换为占位符并返回原始标签列表。"""
    tags = []
    def _replace(m: re.Match) -> str:
        tags.append(m.group(0))
        return f"{_MEME_PLACEHOLDER}{len(tags)-1}\x00"
    return _MEME_PATTERN.sub(_replace, text), tags


def _restore_meme_tags(text: str, tags: list[str]) -> str:
    """将占位符还原为原始 [表情:XX] 标签。"""
    for i, tag in enumerate(tags):
        text = text.replace(f"{_MEME_PLACEHOLDER}{i}\x00", tag)
    return text


# ── Mermaid 代码块占位符（防止被代码块正则剥离） ─────────────
_MERMAID_PLACEHOLDER = "\x00MERMAID_BLOCK_"
_MERMAID_BLOCK_PATTERN = re.compile(
    r"(?:```mermaid\s*\n|^\s*\[Mermaid 图表\]\s*\n)"
    r"([\s\S]*?)"
    r"(?:\n```|\n\s*\[/M(?:ermaid|图表)\])",
    re.MULTILINE,
)


def _protect_mermaid_blocks(text: str) -> tuple[str, list[str]]:
    """将 ```mermaid\n...\n``` 或 [Mermaid 图表]\n...\n[/Mermaid|/M图表]
    替换为占位符并返回原始代码块。"""
    blocks = []
    def _replace(m: re.Match) -> str:
        blocks.append(m.group(0))
        return f"{_MERMAID_PLACEHOLDER}{len(blocks)-1}\x00"
    return _MERMAID_BLOCK_PATTERN.sub(_replace, text), blocks


def _restore_mermaid_blocks(text: str, blocks: list[str]) -> str:
    """将占位符还原为原始 ```mermaid``` 代码块。"""
    for i, block in enumerate(blocks):
        text = text.replace(f"{_MERMAID_PLACEHOLDER}{i}\x00", block)
    return text


# ── Markdown 语法正则 ─────────────────────────────────────
_MD_CODE_FENCE = re.compile(r"```(\s*[\s\S]*?\s*)```")
_MD_INLINE_CODE = re.compile(r"`([^`]+)`")
_MD_HEADING = re.compile(r"^#{1,6}\s+", re.MULTILINE)
_MD_BOLD_ITALIC = re.compile(r"\*{3}([^*]+)\*{3}")
_MD_BOLD = re.compile(r"\*{2}([^*]+)\*{2}")
_MD_ITALIC = re.compile(r"(?<!\*)\*(?!\*)([^*]+)(?<!\*)\*(?!\*)")
_MD_LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
_MD_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]+\)")
_MD_STRIKETHROUGH = re.compile(r"~~([^~]+)~~")
_MD_BLOCKQUOTE = re.compile(r"^>\s?", re.MULTILINE)
_MD_HORIZONTAL_RULE = re.compile(r"^[-*_]{3,}\s*$", re.MULTILINE)
_MD_LIST_MARKER = re.compile(r"^(\s*)[-*+]\s+", re.MULTILINE)
_MD_ORDERED_LIST = re.compile(r"^\s*\d+\.\s+", re.MULTILINE)
_MD_TABLE_SEP = re.compile(r"^[|\s:-]+$", re.MULTILINE)


def _code_fence_repl(m: re.Match) -> str:
    """将 ```code``` 转换为 \n\ncode\n\n"""
    content = m.group(1).strip()
    if not content:
        return ""
    return f"\n\n{content}\n\n"


def markdown_to_text(text: str) -> str:
    """
    将 Markdown 格式文本转换为纯文本，保留 [表情:XX] 标识符不变。
    同时保留 ```mermaid ... ``` 及 [Mermaid 图表] ... [/Mermaid|/M图表]
    代码块不被剥离，供下游 mermaid_renderer 处理。

    处理的 Markdown 元素：
      - 代码块、行内代码
      - 标题（# → 无前缀文本）
      - 粗体、斜体、粗斜体、删除线
      - 链接（保留显示文本）、图片（保留 alt 文本）
      - 引用块、分割线
      - 无序/有序列表（去除标记，保留缩进）
      - 表格分隔行
      - 多余空行压缩

    Args:
        text: 可能包含 Markdown 格式的输入文本

    Returns:
        清理后的纯文本
    """
    if not text:
        return text

    # Step 1: 保护 [表情:XX] 标签
    text, meme_tags = _protect_meme_tags(text)

    # Step 1.5: 保护 mermaid 代码块（```mermaid 围栏 和 [Mermaid 图表] 标签，防止被代码块正则剥离）
    text, mermaid_blocks = _protect_mermaid_blocks(text)

    # Step 2: 按顺序清理 Markdown 语法
    text = _MD_CODE_FENCE.sub(_code_fence_repl, text)   # ```code``` → \n\ncode\n\n
    text = _MD_INLINE_CODE.sub(r"\1", text)             # `code`
    text = _MD_IMAGE.sub(r"\1", text)                   # ![alt](url)
    text = _MD_LINK.sub(r"\1（\2）", text)              # [text](url) → text（url）
    text = _MD_BOLD_ITALIC.sub(r"\1", text)             # ***text***
    text = _MD_BOLD.sub(r"\1", text)                    # **text**
    text = _MD_ITALIC.sub(r"\1", text)                  # *text*
    text = _MD_STRIKETHROUGH.sub(r"\1", text)           # ~~text~~
    text = _MD_BLOCKQUOTE.sub("", text)                 # > quote
    text = _MD_HEADING.sub("", text)                    # # heading
    text = _MD_HORIZONTAL_RULE.sub("", text)            # ---
    text = _MD_LIST_MARKER.sub(r"\1", text)             # - item / * item
    text = _MD_ORDERED_LIST.sub("", text)               # 1. item
    text = _MD_TABLE_SEP.sub("", text)                  # |---|---|

    # Step 3: 清理多余空行（保留段落分隔）
    text = re.sub(r"\n{3,}", "\n\n", text)

    # Step 4: 首尾空白
    text = text.strip()

    # Step 4.5: 恢复 mermaid 代码块
    text = _restore_mermaid_blocks(text, mermaid_blocks)

    # Step 5: 恢复 [表情:XX] 标签
    return _restore_meme_tags(text, meme_tags)

