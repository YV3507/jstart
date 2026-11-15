#!/usr/bin/env python3
# tests/core/test_oni_rag.py
"""
测试《缺氧》知识库读取层（utils/oni_rag.py 的 RagChunk / OniRagLoader）。

覆盖：
  - OniRagLoader: YAML 解析、文档拆分、文件加载、缓存逻辑
  - 缓存失效：(mtime_ns, size) 签名的新增/修改/删除/同刻度追加检测
  - 索引文件跳过规则（根 INDEX.md 跳过、子目录 index.md 保留）

注：Agent 工具的搜索/查找/刷新测试见 tests/core/tools/test_oni_wiki.py
（原 OniRagSearchTool 已于 2026-08 并入 query_oni_wiki）。
"""

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from tests.tmp_utils import workspace_tmpdir
from utils.oni_rag import OniRagLoader

# ── 测试用样本数据 ─────────────────────────────────────────────

SAMPLE_MD = """---
title: "精炼金属"
category: 资源
tags: ["资源", "金属"]
source: https://example.com/refined_metal
---

## 精炼金属

精炼金属是一种资源类型。金属矿石可以在金属精炼器中加工为精炼金属。

---

---
title: "塑料"
category: 资源
tags: ["固体", "资源"]
source: https://example.com/plastic
---

## 塑料

塑料是一种由石油提炼得到的资源，可用于建造高端建筑。

---

---
title: "氧气面罩"
category: 复制人
tags: ["氧气", "装备"]
source: https://example.com/oxygen_mask
---

## 氧气面罩

氧气面罩是一种能为复制人提供氧气的装备。
"""

SAMPLE_SINGLE = """---
title: "水草"
category: 植物
tags: ["植物", "水", "食物"]
source: https://example.com/water_plant
---

## 水草

水草是一种食物类植物，自然生成于海洋生态。
"""

SAMPLE_WITH_SECTION = """---
title: "复制人"
category: 复制人
source: https://example.com/duplicant
section: "新游戏"
---

## 复制人

在游戏开始时，玩家需要选择 3 名复制人。
"""


class TestOniRagLoader(unittest.TestCase):
    """测试 OniRagLoader 的解析与加载逻辑"""

    def setUp(self):
        self.loader = OniRagLoader(data_dir="data/oni_rag")

    # ── _parse_yaml_header ───────────────────────────────────

    def test_parse_yaml_header_full(self):
        header = """title: "精炼金属"
category: 资源
tags: ["资源", "金属"]
source: https://example.com/refined_metal
section: "概述"
"""
        result = self.loader._parse_yaml_header(header)
        self.assertEqual(result["title"], "精炼金属")
        self.assertEqual(result["category"], "资源")
        self.assertEqual(result["tags"], ["资源", "金属"])
        self.assertEqual(result["source_url"], "https://example.com/refined_metal")
        self.assertEqual(result["section"], "概述")

    def test_parse_yaml_header_minimal(self):
        header = 'title: "水草"\ncategory: 植物\nsource: https://example.com'
        result = self.loader._parse_yaml_header(header)
        self.assertEqual(result["title"], "水草")
        self.assertEqual(result["category"], "植物")
        self.assertEqual(result["tags"], [])
        self.assertEqual(result["source_url"], "https://example.com")

    def test_parse_yaml_header_empty(self):
        result = self.loader._parse_yaml_header("")
        self.assertEqual(result["title"], "")
        self.assertEqual(result["category"], "")
        self.assertEqual(result["tags"], [])
        self.assertEqual(result["source_url"], "")

    def test_parse_yaml_header_no_tags_field(self):
        header = 'title: "测试"\ncategory: 测试\nsource: https://example.com'
        result = self.loader._parse_yaml_header(header)
        self.assertEqual(result["tags"], [])

    def test_parse_yaml_header_quotes_stripped(self):
        header = """title: '单引号标题'
category: "双引号分类"
tags: ["tag1", "tag2"]
"""
        result = self.loader._parse_yaml_header(header)
        self.assertEqual(result["title"], "单引号标题")
        self.assertEqual(result["category"], "双引号分类")
        self.assertEqual(result["tags"], ["tag1", "tag2"])

    # ── _split_chunks ────────────────────────────────────────

    def test_split_chunks_multiple_blocks(self):
        chunks = self.loader._split_chunks(SAMPLE_MD, "test.md")
        self.assertEqual(len(chunks), 3)
        self.assertEqual(chunks[0].title, "精炼金属")
        self.assertEqual(chunks[1].title, "塑料")
        self.assertEqual(chunks[2].title, "氧气面罩")

    def test_split_chunks_single_block(self):
        chunks = self.loader._split_chunks(SAMPLE_SINGLE, "test.md")
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].title, "水草")
        self.assertEqual(chunks[0].category, "植物")
        self.assertEqual(chunks[0].tags, ["植物", "水", "食物"])

    def test_split_chunks_empty_text(self):
        chunks = self.loader._split_chunks("", "empty.md")
        self.assertEqual(len(chunks), 0)

    def test_split_chunks_preserves_content(self):
        chunks = self.loader._split_chunks(SAMPLE_SINGLE, "test.md")
        self.assertIn("水草是一种食物类植物", chunks[0].content)

    def test_split_chunks_section(self):
        chunks = self.loader._split_chunks(SAMPLE_WITH_SECTION, "test.md")
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].section, "新游戏")

    def test_split_chunks_source_url(self):
        chunks = self.loader._split_chunks(SAMPLE_MD, "test.md")
        self.assertEqual(chunks[0].source_url, "https://example.com/refined_metal")
        self.assertEqual(chunks[1].source_url, "https://example.com/plastic")
        self.assertEqual(chunks[2].source_url, "https://example.com/oxygen_mask")

    # ── load ─────────────────────────────────────────────────

    def test_load_from_temp_directory(self):
        with workspace_tmpdir() as tmpdir:
            # 创建两个 .md 文件
            file1 = Path(tmpdir) / "buildings.md"
            file1.write_text(SAMPLE_MD, encoding="utf-8")
            file2 = Path(tmpdir) / "plants.md"
            file2.write_text(SAMPLE_SINGLE, encoding="utf-8")

            loader = OniRagLoader(data_dir=tmpdir)
            chunks = loader.load(force=True)
            self.assertEqual(len(chunks), 4)  # 3 + 1

            titles = {c.title for c in chunks}
            self.assertIn("精炼金属", titles)
            self.assertIn("塑料", titles)
            self.assertIn("氧气面罩", titles)
            self.assertIn("水草", titles)

    def test_load_caching(self):
        with workspace_tmpdir() as tmpdir:
            file1 = Path(tmpdir) / "test.md"
            file1.write_text(SAMPLE_SINGLE, encoding="utf-8")

            loader = OniRagLoader(data_dir=tmpdir)
            chunks1 = loader.load(force=True)
            self.assertEqual(len(chunks1), 1)

            # 再次加载（无变更），应使用缓存
            chunks2 = loader.load(force=False)
            self.assertIs(chunks2, chunks1)

            # 强制重新加载
            chunks3 = loader.load(force=True)
            self.assertEqual(len(chunks3), 1)

    def test_load_directory_not_exists(self):
        loader = OniRagLoader(data_dir="/nonexistent/path/oni_rag")
        chunks = loader.load()
        self.assertEqual(chunks, [])

    def test_load_skips_index_md(self):
        with workspace_tmpdir() as tmpdir:
            Path(tmpdir, "INDEX.md").write_text("---\ntitle: Index\n---\nContent", encoding="utf-8")
            Path(tmpdir, "normal.md").write_text(SAMPLE_SINGLE, encoding="utf-8")
            loader = OniRagLoader(data_dir=tmpdir)
            chunks = loader.load(force=True)
            titles = {c.title for c in chunks}
            self.assertNotIn("Index", titles)
            self.assertIn("水草", titles)

    def test_load_keeps_subdir_index_md(self):
        # 回归：仅跳过根目录 INDEX.md；子目录 index.md 是内容文件，必须加载
        with workspace_tmpdir() as tmpdir:
            sub = Path(tmpdir, "02_resources")
            sub.mkdir()
            Path(tmpdir, "INDEX.md").write_text("---\ntitle: RootIndex\n---\n", encoding="utf-8")
            Path(sub, "index.md").write_text(SAMPLE_SINGLE, encoding="utf-8")
            loader = OniRagLoader(data_dir=tmpdir)
            chunks = loader.load(force=True)
            titles = {c.title for c in chunks}
            self.assertNotIn("RootIndex", titles)
            self.assertIn("水草", titles)

    # ── 缓存失效（逐文件签名） ───────────────────────────────

    def test_invalidation_new_file_picked_up(self):
        with workspace_tmpdir() as tmpdir:
            Path(tmpdir, "a.md").write_text(SAMPLE_SINGLE, encoding="utf-8")
            loader = OniRagLoader(data_dir=tmpdir)
            self.assertEqual(len(loader.load(force=True)), 1)

            # 新增文件 → 自动重载（逐文件签名检测到新文件）
            Path(tmpdir, "b.md").write_text(SAMPLE_WITH_SECTION, encoding="utf-8")
            chunks = loader.load(force=False)
            self.assertEqual(len(chunks), 2)

    def test_invalidation_modified_file_picked_up(self):
        with workspace_tmpdir() as tmpdir:
            p = Path(tmpdir, "a.md")
            p.write_text(SAMPLE_SINGLE, encoding="utf-8")
            loader = OniRagLoader(data_dir=tmpdir)
            chunks1 = loader.load(force=True)
            self.assertEqual(len(chunks1), 1)

            p.write_text(SAMPLE_MD, encoding="utf-8")
            # 显式推进 mtime，避免同粒度时钟刻度内两次写入签名不变（Windows 偶发）
            import os
            t = p.stat().st_mtime + 1.0
            os.utime(p, (t, t))
            chunks2 = loader.load(force=False)
            self.assertEqual(len(chunks2), 3)
            self.assertIsNot(chunks2, chunks1)

    def test_invalidation_deleted_file_picked_up(self):
        with workspace_tmpdir() as tmpdir:
            p = Path(tmpdir, "a.md")
            p.write_text(SAMPLE_SINGLE, encoding="utf-8")
            loader = OniRagLoader(data_dir=tmpdir)
            self.assertEqual(len(loader.load(force=True)), 1)

            p.unlink()
            self.assertEqual(loader.load(force=False), [])

    def test_invalidation_no_change_uses_cache(self):
        with workspace_tmpdir() as tmpdir:
            Path(tmpdir, "a.md").write_text(SAMPLE_SINGLE, encoding="utf-8")
            loader = OniRagLoader(data_dir=tmpdir)
            chunks1 = loader.load(force=True)
            chunks2 = loader.load(force=False)
            self.assertIs(chunks2, chunks1)

    def test_invalidate_force_reload(self):
        with workspace_tmpdir() as tmpdir:
            p = Path(tmpdir, "a.md")
            p.write_text(SAMPLE_SINGLE, encoding="utf-8")
            loader = OniRagLoader(data_dir=tmpdir)
            loader.load(force=True)
            p.write_text(SAMPLE_MD, encoding="utf-8")
            # 显式 invalidate 后即使签名未变也强制重载
            loader.invalidate()
            chunks = loader.load(force=False)
            self.assertEqual(len(chunks), 3)

    def test_invalidation_same_mtime_append_detected(self):
        """回归：同一 mtime 刻度内连续追加（ext4 1s 粒度下真实发生）。

        两次写入后把 mtime 强行回拨为同一值——仅靠 mtime 无法区分，
        必须依赖 (mtime_ns, size) 签名中的 size 变化触发重载。
        """
        import os
        with workspace_tmpdir() as tmpdir:
            p = Path(tmpdir, "auto.md")
            p.write_text(SAMPLE_SINGLE, encoding="utf-8")
            loader = OniRagLoader(data_dir=tmpdir)
            self.assertEqual(len(loader.load(force=True)), 1)

            # 追加第二个块，并将 mtime 回拨为与首次写入完全相同
            text = p.read_text(encoding="utf-8")
            p.write_text(text + "\n\n---\n\n" + SAMPLE_WITH_SECTION, encoding="utf-8")
            st = p.stat()
            os.utime(p, ns=(st.st_mtime_ns, st.st_mtime_ns))  # mtime_ns 回拨为首次写入时刻

            chunks = loader.load(force=False)
            # size 变化 → 签名不同 → 必须重载看到两个块
            self.assertEqual(len(chunks), 2)
            titles = {c.title for c in chunks}
            self.assertEqual(titles, {"水草", "复制人"})

class TestLoaderMissingDirectory(unittest.TestCase):
    """数据目录尚未创建时（按需增长），load 应返回空列表而不是报错。"""

    def test_load_returns_empty_without_creating_dir(self):
        with workspace_tmpdir() as tmpdir:
            missing = Path(tmpdir, "oni_rag_not_created")
            loader = OniRagLoader(data_dir=str(missing))
            self.assertEqual(loader.load(), [])
            self.assertFalse(missing.exists())


if __name__ == "__main__":
    unittest.main()
