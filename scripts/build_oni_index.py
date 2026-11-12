#!/usr/bin/env python3
# scripts/build_oni_index.py
"""
重新生成 data/oni_rag/INDEX.md（缺氧知识库文档索引）。

索引与运行期读取完全一致：通过 OniRagLoader 解析全部 Markdown 文档块，
按 分类 → 文件（stem）→ 文档块 分组输出，统计数来自实际解析结果，
避免手工维护导致的计数漂移（如块数变化、新条目按分类写入 <分类目录>/_auto.md 后）。

用法:
    python scripts/build_oni_index.py [data_dir]   # 默认 data/oni_rag
"""

import sys
from collections import OrderedDict
from collections.abc import Mapping
from pathlib import Path

# 保证脚本可从任意工作目录运行
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from utils.oni_rag import OniRagLoader, RagChunk

# 分类展示顺序（沿用历史 INDEX.md 的顺序，保持既有阅读习惯）
CATEGORY_ORDER = [
    "建筑", "资源", "植物", "小动物", "复制人", "房间", "疾病",
    "游戏机制", "故事特质", "教程", "物品", "DLC", "食物", "技术", "小行星",
]

_UNCATEGORIZED = "未分类"


def _group_chunks(chunks: list[RagChunk]) -> OrderedDict[str, OrderedDict[str, list[RagChunk]]]:
    """按 分类 → 文件路径 → 文档块 分组（保持加载顺序）。"""
    groups: OrderedDict[str, OrderedDict[str, list[RagChunk]]] = OrderedDict()
    for chunk in chunks:
        category = chunk.category.strip() or _UNCATEGORIZED
        if category not in groups:
            groups[category] = OrderedDict()
        if chunk.file_path not in groups[category]:
            groups[category][chunk.file_path] = []
        groups[category][chunk.file_path].append(chunk)
    return groups


def _ordered_categories(groups: Mapping[str, object]) -> list[str]:
    """分类输出顺序：既有约定顺序在前，其余按名称排序在后。"""
    known = [c for c in CATEGORY_ORDER if c in groups]
    extra = sorted(c for c in groups if c not in CATEGORY_ORDER)
    return known + extra


def render_index(chunks: list[RagChunk]) -> str:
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


def main() -> int:
    data_dir = sys.argv[1] if len(sys.argv) > 1 else "data/oni_rag"
    data_path = Path(data_dir)
    index_path = data_path / "INDEX.md"

    if not data_path.is_dir():
        print(f"错误: 数据目录不存在 {data_path}")
        return 1

    loader = OniRagLoader(str(data_path))
    chunks = loader.load(force=True)
    if not chunks:
        print(f"警告: 未解析到任何文档块（{data_path}）")
        return 1

    text = render_index(chunks)
    # 原子写入，避免半写文件被运行中的 loader 读到
    tmp_path = index_path.with_name(index_path.name + ".tmp")
    tmp_path.write_text(text, encoding="utf-8")
    import os
    os.replace(tmp_path, index_path)

    print(f"已生成 {index_path}")
    print(f"  文档块: {len(chunks)} | 页面: {len({c.title for c in chunks})} | 文件: {len({Path(c.file_path) for c in chunks})}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
