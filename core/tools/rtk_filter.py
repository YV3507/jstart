# core/tools/rtk_filter.py
"""
RTK (Real-Time Tokenization Filter)

对工具输出进行实时裁剪，移除冗余内容以节省 Token。

工作原理：
  通过可配置的 pattern matching 移除输出中的冗余部分，
  如连续空行、重复空白、过度冗长的截断标记等。

用法：
  from core.tools.rtk_filter import rtk_filter
  filtered, saved = rtk_filter(raw_output)
"""

import re
from typing import Tuple


_REDUNDANCY_PATTERNS = [
    (re.compile(r'\n{3,}'), '\n\n'),
    (re.compile(r'[ \t]{2,}'), ' '),
    (re.compile(r'…{2,}'), '…'),
    (re.compile(r'\.{4,}'), '...'),
    (re.compile(r'^[ \t]+\n', re.MULTILINE), ''),
    (re.compile(r'\n[ \t]+$', re.MULTILINE), ''),
    (re.compile(r'^\s*[-–—]+\s*$', re.MULTILINE), ''),
]


def rtk_filter(text: str) -> Tuple[str, int]:
    """
    对工具输出进行实时冗余裁剪。

    Args:
        text: 原始工具输出文本

    Returns:
        (过滤后的文本, 节省的字符数)
    """
    if not text:
        return text, 0

    original_len = len(text)
    filtered = text

    for pattern, replacement in _REDUNDANCY_PATTERNS:
        filtered = pattern.sub(replacement, filtered)

    filtered = filtered.strip()
    saved = original_len - len(filtered)
    return filtered, saved


def estimate_tokens_saved(text_len: int, chars_per_token: float = 4.0) -> int:
    """
    估算节省的 token 数。

    Args:
        text_len: 节省的字符数
        chars_per_token: 每 token 约等效字符数（中文约 1.5-2，英文约 4）

    Returns:
        估算的 token 数
    """
    return max(0, round(text_len / chars_per_token))
