#!/usr/bin/env python3
# scripts/build_oni_index.py
"""
重新生成缺氧知识库索引 `data/oni_rag/INDEX.md`。

注意：`data/oni_rag/` **不随仓库分发**（.gitignore 全量忽略），它是运行期
按需从 Wiki 拉取、逐步增长的本地知识库；INDEX.md 同样是生成物。本脚本
与运行期（`OniWikiTool` 后台刷新后自动重建）共用
`utils.oni_rag_index.render_index/rebuild_index_file`，保证统计数一致。

用法:
    python scripts/build_oni_index.py [data_dir]   # 默认 data/oni_rag
"""

import sys
from pathlib import Path

# 保证脚本可从任意工作目录运行
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from utils.oni_rag import OniRagLoader
from utils.oni_rag_index import rebuild_index_file, render_index

# 兼容既有测试/调用方：从本模块直接访问 render_index
__all__ = ["main", "rebuild_index_file", "render_index"]


def main() -> int:
    data_dir = sys.argv[1] if len(sys.argv) > 1 else "data/oni_rag"
    data_path = Path(data_dir)

    if not data_path.is_dir():
        print(f"知识库目录不存在（按需创建，尚无内容）: {data_path}")
        return 0

    chunks = OniRagLoader(str(data_path)).load(force=True)
    if not chunks:
        print(f"知识库为空（尚无文档块），跳过索引生成: {data_path}")
        return 0

    index_path = rebuild_index_file(data_path, chunks)
    if index_path is None:
        print(f"未生成索引（知识库为空）: {data_path}")
        return 0

    print(f"已生成 {index_path}")
    print(
        f"  文档块: {len(chunks)} | 页面: {len({c.title for c in chunks})}"
        f" | 文件: {len({Path(c.file_path) for c in chunks})}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
