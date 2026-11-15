# utils/oni_rag_index.py
"""
《缺氧》知识库**派生索引**（倒排索引 + BM25 排序）。

设计定位：`data/oni_rag/**/*.md` 明文 Markdown 仍是唯一事实来源（SSOT），
本模块只是从 `RagChunk` 列表**可重建**的内存索引——不落盘、不改变数据格式。
索引在文档块列表（`OniRagLoader`）发生变更时重建，供 `query_oni_wiki` 检索。

解决的问题（替换原先的纯字符计数打分 `_score_chunk`）：
  - 中文无分词：改按 CJK 二元组（bigram）建索引，单字查询退化为 unigram；
  - 长文/高频词压制精确标题：BM25 含长度归一 + IDF，且标题/标签额外加权；
  - 任意单字命中即返回全文：多字查询只用 bigram 召回，显著降低噪声。

页面身份：同一 Wiki 页面的多个小节块共享 `source` URL，故以 `source`
（回退 id 前缀 / 文件+标题）作为**页面键**，供调用方聚合同页多块。
"""

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from utils.oni_rag import RagChunk

# ── 分词 ─────────────────────────────────────────────────────────────

_CJK_RUN_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]+")
_ASCII_WORD_RE = re.compile(r"[a-z0-9]{2,}")

# 字段权重：标题 > 标签 > 小节 > 正文
_FIELD_WEIGHTS: dict[str, float] = {
    "title": 4.0,
    "tags": 3.0,
    "section": 1.5,
    "content": 1.0,
}

# BM25 超参
_K1 = 1.2
_B = 0.6

# 标题/标签的额外加成（保证精确条目压过长文）
_EXACT_TITLE_BONUS = 8.0
_CONTAIN_TITLE_BONUS = 3.0
_TITLE_IN_QUERY_BONUS = 2.0
_EXACT_TAG_BONUS = 2.0
_CONTAIN_TAG_BONUS = 1.0


def _index_tokens(text: str) -> list[str]:
    """建索引分词：CJK 出 bigram + unigram；ASCII 出小写词。

    unigram 的作用：让**单字查询**（如 "水"）能召回长标题（"污染水"）。
    多字查询只用 bigram（见 _query_tokens），因此 unigram 不会给长查询带噪；
    它们只贡献文档长度 dl（BM25 长度归一的分母）。
    """
    t = text.lower()
    tokens: list[str] = [f"w:{w}" for w in _ASCII_WORD_RE.findall(t)]
    for run in _CJK_RUN_RE.findall(t):
        tokens.extend(f"2:{run[i:i + 2]}" for i in range(len(run) - 1))
        tokens.extend(f"1:{ch}" for ch in run)
    return tokens


def _query_tokens(query: str) -> list[str]:
    """查询分词：多字 CJK 只用 bigram（避免单字噪声主导）；单字 CJK 用 unigram。"""
    t = query.lower()
    tokens: list[str] = [f"w:{w}" for w in _ASCII_WORD_RE.findall(t)]
    for run in _CJK_RUN_RE.findall(t):
        if len(run) == 1:
            tokens.append(f"1:{run}")
        else:
            tokens.extend(f"2:{run[i:i + 2]}" for i in range(len(run) - 1))
    return tokens


def page_key(chunk: RagChunk) -> str:
    """页面键：同页多块共享 `source` URL；缺失时回退 id 前缀 / 文件+标题。"""
    if chunk.source_url:
        return chunk.source_url
    if chunk.id:
        return chunk.id.rsplit("/", 1)[0]
    return f"{chunk.file_path}::{chunk.title}"


@dataclass
class _FieldIndex:
    """单字段倒排表与长度统计。"""
    postings: dict[str, dict[int, int]]
    doc_len: list[int]
    avgdl: float


class OniRagIndex:
    """文档块的倒排索引 + BM25 排序（按 chunks 列表身份缓存）。"""

    def __init__(self) -> None:
        self._source: Sequence[RagChunk] | None = None
        self._chunks: list[RagChunk] = []
        self._fields: dict[str, _FieldIndex] = {}
        self._n = 0
        self._page_map: dict[str, list[int]] = {}

    # ── 构建 ─────────────────────────────────────────────────────

    def ensure(self, chunks: Sequence[RagChunk]) -> None:
        """chunks 与上次构建的是同一列表（loader 缓存命中）则跳过重建。

        身份比较必须针对**调用方传入的那个序列对象**：`_source` 保存原始引用，
        `_chunks` 保存供内部索引的列表，二者在正常情况下是同一对象。
        """
        if chunks is self._source:
            return
        self._build(chunks)

    def _build(self, chunks: Sequence[RagChunk]) -> None:
        # 保留调用方的原始引用用于身份判断；仅在确需索引时物化为 list
        self._source = chunks
        self._chunks = chunks if isinstance(chunks, list) else list(chunks)
        self._n = len(chunks)
        fields: dict[str, _FieldIndex] = {}
        for field in _FIELD_WEIGHTS:
            postings: dict[str, dict[int, int]] = {}
            doc_len: list[int] = []
            for idx, chunk in enumerate(chunks):
                text = " ".join(chunk.tags) if field == "tags" else getattr(chunk, field, "")
                toks = _index_tokens(text or "")
                doc_len.append(len(toks))
                if not toks:
                    continue
                local: dict[str, int] = {}
                for tok in toks:
                    local[tok] = local.get(tok, 0) + 1
                for tok, tf in local.items():
                    postings.setdefault(tok, {})[idx] = tf
            total = sum(doc_len)
            fields[field] = _FieldIndex(
                postings=postings,
                doc_len=doc_len,
                avgdl=(total / self._n) if self._n else 0.0,
            )
        self._fields = fields

        page_map: dict[str, list[int]] = {}
        for idx, chunk in enumerate(chunks):
            page_map.setdefault(page_key(chunk), []).append(idx)
        self._page_map = page_map

    # ── 检索 ─────────────────────────────────────────────────────

    def search(self, query: str, limit: int | None = None) -> list[tuple[float, RagChunk]]:
        """返回 [(score, chunk), ...]（按分数降序）。"""
        query = (query or "").strip()
        q_tokens = _query_tokens(query)
        if not query or not q_tokens or self._n == 0:
            return []

        candidates: set[int] = set()
        for field_idx in self._fields.values():
            for tok in q_tokens:
                posting = field_idx.postings.get(tok)
                if posting:
                    candidates.update(posting.keys())
        if not candidates:
            return []

        n = self._n
        scores: list[tuple[float, int]] = []
        for idx in candidates:
            score = 0.0
            for field, weight in _FIELD_WEIGHTS.items():
                fx = self._fields[field]
                avgdl = fx.avgdl or 1.0
                dl = fx.doc_len[idx] or 1
                for tok in q_tokens:
                    posting = fx.postings.get(tok)
                    if not posting:
                        continue
                    tf = posting.get(idx)
                    if not tf:
                        continue
                    df = len(posting)
                    idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
                    norm = tf * (_K1 + 1) / (tf + _K1 * (1 - _B + _B * dl / avgdl))
                    score += weight * idf * norm
            score += self._field_bonus(self._chunks[idx], query)
            if score > 0:
                scores.append((score, idx))

        scores.sort(key=lambda x: (-x[0], self._chunks[x[1]].title, self._chunks[x[1]].file_path))
        if limit is not None:
            scores = scores[:limit]
        return [(score, self._chunks[idx]) for score, idx in scores]

    @staticmethod
    def _field_bonus(chunk: RagChunk, query: str) -> float:
        """标题/标签的规则加成（BM25 之外的确定性排序信号）。"""
        ql = query.lower()
        tl = (chunk.title or "").lower()
        bonus = 0.0
        if tl:
            if ql == tl:
                bonus += _EXACT_TITLE_BONUS
            elif ql in tl:
                bonus += _CONTAIN_TITLE_BONUS
            elif tl in ql:
                bonus += _TITLE_IN_QUERY_BONUS
        for tag in chunk.tags:
            tagl = (tag or "").lower()
            if not tagl:
                continue
            if ql == tagl:
                bonus += _EXACT_TAG_BONUS
            elif ql in tagl:
                bonus += _CONTAIN_TAG_BONUS
        return bonus

    # ── 页面聚合 ─────────────────────────────────────────────────

    def blocks_of_page(self, key: str) -> list[RagChunk]:
        """返回同一页面的全部文档块（保持加载顺序）。"""
        return [self._chunks[i] for i in self._page_map.get(key, [])]


# ── INDEX.md 渲染 / 重建（与 scripts/build_oni_index.py 共用） ──────────
#
# data/oni_rag 不入库后，INDEX.md 变成纯生成的运行时产物：
#   - 知识库可能从零开始（目录都不存在），此时不生成空索引；
#   - 后台刷新/写入后由 OniWikiTool 去抖触发重建，保证计数与实际内容一致；
#   - 仍可用 `python scripts/build_oni_index.py` 手动重建。

# 分类展示顺序（沿用历史 INDEX.md 的顺序，保持既有阅读习惯）
CATEGORY_ORDER = [
    "建筑", "资源", "植物", "小动物", "复制人", "房间", "疾病",
    "游戏机制", "故事特质", "教程", "物品", "DLC", "食物", "技术", "小行星",
]

_UNCATEGORIZED = "未分类"


def _group_chunks(
    chunks: Sequence[RagChunk],
) -> dict[str, dict[str, list[RagChunk]]]:
    """按 分类 → 文件路径 → 文档块 分组（dict 保持插入顺序）。"""
    groups: dict[str, dict[str, list[RagChunk]]] = {}
    for chunk in chunks:
        category = chunk.category.strip() or _UNCATEGORIZED
        if category not in groups:
            groups[category] = {}
        if chunk.file_path not in groups[category]:
            groups[category][chunk.file_path] = []
        groups[category][chunk.file_path].append(chunk)
    return groups


def _ordered_categories(groups: Mapping[str, object]) -> list[str]:
    """分类输出顺序：既有约定顺序在前，其余按名称排序在后。"""
    known = [c for c in CATEGORY_ORDER if c in groups]
    extra = sorted(c for c in groups if c not in CATEGORY_ORDER)
    return known + extra


def render_index(chunks: Sequence[RagChunk]) -> str:
    """渲染 INDEX.md 全文（格式与历史版本一致）。"""
    groups = _group_chunks(chunks)
    total = len(chunks)
    unique_titles = len({c.title for c in chunks})
    file_count = len({Path(c.file_path) for c in chunks})

    lines: list[str] = [
        "# 缺氧 Wiki RAG 文档索引",
        "",
        f"> **总计**: {total} 个文档块 | {unique_titles} 个页面 | {file_count} 个 Markdown 文件",
        "",
        "---",
    ]

    for category in _ordered_categories(groups):
        cat_chunks = sum(len(v) for v in groups[category].values())
        lines.append("")
        lines.append(f"## {category} ({cat_chunks} 块)")
        for file_path, file_chunks in groups[category].items():
            stem = Path(file_path).stem
            lines.append("")
            lines.append("<details>")
            lines.append(f"<summary><strong>{stem}</strong> — {len(file_chunks)} 块</summary>")
            lines.append("")
            lines.append("| 标题 | 标签 | 原文链接 |")
            lines.append("|------|------|----------|")
            for chunk in file_chunks:
                tags = ", ".join(chunk.tags)
                source = chunk.source_url
                link = f"[原文]({source})" if source else " "
                lines.append(f"| {chunk.title} | {tags} | {link} |")
            lines.append("")
            lines.append("</details>")
        lines.append("")
        lines.append("---")

    return "\n".join(lines) + "\n"


def rebuild_index_file(
    data_dir: str | Path,
    chunks: Sequence[RagChunk] | None = None,
    *,
    output_path: str | Path | None = None,
) -> Path | None:
    """从数据目录重建 INDEX.md（原子写）。

    Args:
        data_dir: 知识库根目录（通常是 data/oni_rag）。
        chunks: 已解析的文档块；为空时内部用 OniRagLoader 解析。
        output_path: 输出路径，默认 ``<data_dir>/INDEX.md``。

    Returns:
        写入的路径；目录不存在或没有任何文档块时返回 ``None``
        （知识库从零开始时不应生成空索引）。
    """
    import os

    from utils.oni_rag import OniRagLoader

    root = Path(data_dir)
    if not root.is_dir():
        return None
    if chunks is None:
        chunks = OniRagLoader(str(root)).load(force=True)
    chunks = list(chunks)
    if not chunks:
        return None

    target = Path(output_path) if output_path else root / "INDEX.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(target.name + ".tmp")
    tmp_path.write_text(render_index(chunks), encoding="utf-8")
    os.replace(tmp_path, target)
    return target
