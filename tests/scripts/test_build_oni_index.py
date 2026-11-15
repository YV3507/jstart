#!/usr/bin/env python3
# tests/scripts/test_build_oni_index.py
"""
测试 data/oni_rag/INDEX.md 生成脚本（scripts/build_oni_index.py）。

验证：
  - 渲染格式与历史 INDEX.md 一致（分类 → 文件 → 文档块 分组、表格行）
  - 统计数与 OniRagLoader 解析结果完全一致
  - 确定性：两次渲染结果相同
  - 全部使用临时目录，不触碰真实数据
"""

import importlib.util
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from tests.tmp_utils import workspace_tmpdir
from utils.oni_rag import OniRagLoader

# scripts/ 不是包，按文件路径加载模块
_SPEC = importlib.util.spec_from_file_location(
    "build_oni_index", PROJECT_ROOT / "scripts" / "build_oni_index.py"
)
build_oni_index = importlib.util.module_from_spec(_SPEC)
assert _SPEC and _SPEC.loader
_SPEC.loader.exec_module(build_oni_index)

SAMPLE_FILES = {
    "01_buildings/base.md": """---
title: "手动发电机"
category: 建筑
subcategory: buildings_base
source: https://example.com/manual
tags: ["电力", "建筑"]
---

## 手动发电机

人力发电机。

---

---
title: "煤炭发电机"
category: 建筑
source: https://example.com/coal
tags: ["电力"]
---

## 煤炭发电机

烧煤。
""",
    "02_resources/gases.md": """---
title: "氧气"
category: 资源
source: https://example.com/oxygen
tags: ["气体"]
---

## 氧气

氧气正文。
""",
}


class TestRenderIndex(unittest.TestCase):
    def setUp(self):
        self.ctx = workspace_tmpdir()
        self.tmpdir = self.ctx.__enter__()
        for rel, text in SAMPLE_FILES.items():
            p = Path(self.tmpdir, rel)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")

    def tearDown(self):
        self.ctx.__exit__(None, None, None)

    def _chunks(self):
        return OniRagLoader(data_dir=self.tmpdir).load(force=True)

    def test_header_stats_match_loader(self):
        chunks = self._chunks()
        text = build_oni_index.render_index(chunks)
        total = len(chunks)
        unique = len({c.title for c in chunks})
        files = len({Path(c.file_path) for c in chunks})
        self.assertIn(f"> **总计**: {total} 个文档块 | {unique} 个页面 | {files} 个 Markdown 文件", text)

    def test_category_and_file_grouping(self):
        text = build_oni_index.render_index(self._chunks())
        self.assertIn("## 建筑 (2 块)", text)
        self.assertIn("## 资源 (1 块)", text)
        # 文件分组 details 块
        self.assertIn("<summary><strong>base</strong> — 2 块</summary>", text)
        self.assertIn("<summary><strong>gases</strong> — 1 块</summary>", text)
        # 行内容（标题 / 标签 / 原文链接）
        self.assertIn("| 手动发电机 | 电力, 建筑 | [原文](https://example.com/manual) |", text)
        self.assertIn("| 氧气 | 气体 | [原文](https://example.com/oxygen) |", text)

    def test_uncategorized_group(self):
        with workspace_tmpdir() as tmpdir:
            Path(tmpdir, "auto.md").write_text(
                "---\ntitle: \"新条目\"\nsource: https://example.com/x\n---\n\n## 新条目\n\n内容\n",
                encoding="utf-8",
            )
            chunks = OniRagLoader(data_dir=tmpdir).load(force=True)
            text = build_oni_index.render_index(chunks)
            self.assertIn("## 未分类 (1 块)", text)

    def test_deterministic(self):
        chunks = self._chunks()
        t1 = build_oni_index.render_index(chunks)
        t2 = build_oni_index.render_index(chunks)
        self.assertEqual(t1, t2)

    def test_main_writes_index_file(self):
        chunks = self._chunks()
        expected = build_oni_index.render_index(chunks)
        with unittest.mock.patch.object(sys, "argv", ["build_oni_index", self.tmpdir]):
            rc = build_oni_index.main()
        self.assertEqual(rc, 0)
        index_path = Path(self.tmpdir, "INDEX.md")
        self.assertTrue(index_path.exists())
        self.assertEqual(index_path.read_text(encoding="utf-8"), expected)
    def test_rebuild_index_file_writes_index(self):
        path = build_oni_index.rebuild_index_file(str(self.tmpdir))
        self.assertIsNotNone(path)
        self.assertEqual(Path(path).name, "INDEX.md")
        text = Path(path).read_text(encoding="utf-8")
        self.assertIn("> **总计**", text)
        self.assertIn("## 建筑", text)

    def test_rebuild_index_file_missing_dir_returns_none(self):
        missing = Path(self.tmpdir, "missing")
        self.assertIsNone(build_oni_index.rebuild_index_file(str(missing)))
        self.assertFalse(missing.exists())

    def test_rebuild_index_file_empty_dir_returns_none(self):
        with workspace_tmpdir() as empty:
            self.assertIsNone(build_oni_index.rebuild_index_file(str(empty)))
            self.assertFalse(Path(empty, "INDEX.md").exists())


if __name__ == "__main__":
    unittest.main()
