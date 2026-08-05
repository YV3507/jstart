# memory/file_utils.py
"""
文件记忆通用工具函数

包含不依赖具体类实例的纯函数工具集：
  - expand_query()            : jieba 分词查询扩展
  - cjk_relevance_boost()     : 中文字符重叠度评分
  - guess_importance()        : 基于关键词的内容重要性估算
  - extract_facts()           : 基于正则的用户事实提取
"""

import re
import warnings
from typing import TYPE_CHECKING

_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]")

_HAS_JEBA = False
_HAS_JEBA_IMPORT: bool
# jieba 的 _compat.py 使用已弃用的 pkg_resources，屏蔽该警告
# 上游 jieba 长期未修复此问题，故在导入时抑制
with warnings.catch_warnings():
    warnings.filterwarnings("ignore", message="pkg_resources is deprecated")
    try:
        import jieba
        _HAS_JEBA = True
        _HAS_JEBA_IMPORT = True
    except ImportError:
        _HAS_JEBA_IMPORT = False

if TYPE_CHECKING:
    import jieba

if _HAS_JEBA:
    import logging
    logging.getLogger("jieba").setLevel(logging.ERROR)


# ── SQLite 写库语句（file_backend / file_maintenance 共享） ──────────
# memory_fts / memory_meta 的插入语句在多处重复，收敛为公共常量，
# 保证列清单与占位符数量一致（新增列时只需修改此处）。
FTS_INSERT_SQL = (
    "INSERT INTO memory_fts(conversation_id, role, content, timestamp, source_type) "
    "VALUES (?, ?, ?, ?, ?)"
)
META_INSERT_SQL = (
    "INSERT OR IGNORE INTO memory_meta("
    "doc_id, conversation_id, role, source_type, timestamp, "
    "user_id, user_name, importance) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
)


def has_cjk(text: str) -> bool:
    return bool(_CJK_RE.search(text))


def expand_query(query: str, enabled: bool) -> str:
    if not enabled or not has_cjk(query):
        return query
    if not _HAS_JEBA:
        return query
    words = jieba.lcut(query, cut_all=False)
    expanded = set()
    for w in words:
        w = w.strip()
        if len(w) >= 2 and has_cjk(w):
            expanded.add(w)
    if not expanded:
        return query
    result_parts = [query]
    for w in sorted(expanded, key=len, reverse=True):
        if w not in query:
            result_parts.append(w)
    return " ".join(result_parts)


_NEGATION_WORDS = {"不", "没", "别", "不要", "不喜欢"}


def _extract_phrases(text: str) -> list[str]:
    """提取所有2字以上连续CJK子串"""
    if not text:
        return []
    phrases: list[str] = []
    i = 0
    while i < len(text):
        if _CJK_RE.match(text[i]):
            j = i
            while j < len(text) and _CJK_RE.match(text[j]):
                j += 1
            if j - i >= 2:
                block = text[i:j]
                for start in range(len(block)):
                    for end in range(start + 2, len(block) + 1):
                        phrases.append(block[start:end])
            i = j
        else:
            i += 1
    return phrases


def cjk_relevance_boost(query: str, content: str) -> float:
    if not query or not content:
        return 0.0
    query_chars = set(_CJK_RE.findall(query))
    content_chars = set(_CJK_RE.findall(content))
    if not query_chars:
        return 0.0

    # 1. 字符重叠度（原逻辑）
    intersection = query_chars & content_chars
    overlap_ratio = len(intersection) / len(query_chars)
    score = overlap_ratio * 0.3

    # 2. 连续多字短语匹配加分
    query_phrases = set(_extract_phrases(query))
    content_phrases = set(_extract_phrases(content))
    matched_phrases = query_phrases & content_phrases
    score += len(matched_phrases) * 0.1

    # 3. 否定词惩罚
    for neg in _NEGATION_WORDS:
        if neg in query and neg not in content:
            score -= 0.2
            break

    # 4. 钳制在 [0.0, 0.5] 范围
    return max(0.0, min(0.5, score))


def guess_importance(content: str, role: str) -> float:
    if role != "user" or not content:
        return 0.0
    if any(kw in content for kw in ["我叫", "我是", "我的名字", "我是做", "我是学"]):
        return 0.8
    if any(kw in content for kw in ["我喜欢", "我不喜欢", "我讨厌", "我很喜欢", "我最爱"]):
        return 0.7
    if any(kw in content for kw in ["我住在", "我来自", "我在", "我今年", "我生日"]):
        return 0.7
    if len(content) > 100:
        return 0.5
    return 0.0


def extract_facts(content: str) -> list:
    facts = []
    patterns = [
        (r"(?:我)?(?:叫|是|的名字(?:是|叫))\s*(.+?)(?:，|。|$|\,)", "自我介绍"),
        (r"(?:我)?(?:喜欢|不喜欢|讨厌|爱|恨)\s*(.+?)(?:，|。|$|\,)", "偏好"),
        (r"(?:我)?(?:住在|来自|在)\s*(.+?)(?:，|。|$|\,)", "位置"),
        (r"(?:我)?(?:今年|生日|出生)\s*(.+?)(?:，|。|$|\,)", "个人信息"),
        (r"(?:我是|我是一名|我从事)\s*(.+?)(?:，|。|$|\,)", "职业"),
    ]
    for pattern, category in patterns:
        matches = re.findall(pattern, content)
        for m in matches:
            fact = f"[{category}] {m.strip()}"
            if fact not in facts:
                facts.append(fact)
    return facts
