#!/usr/bin/env python3
# tests/core/test_oni_rag.py
"""
测试 OniRagSearchTool（本地 RAG 知识库搜索工具）

覆盖：
  - OniRagLoader: YAML 解析、文档拆分、文件加载、缓存逻辑
  - OniRagSearchTool: 相关性打分、输出格式化、execute 全流程
  - 分类过滤功能
  - 边界情况（空查询、无结果、空分类）
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.tools.oni_rag_search import OniRagSearchTool
from tests.tmp_utils import workspace_tmpdir
from utils.oni_rag import OniRagLoader, RagChunk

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


class TestOniRagSearchToolScore(unittest.TestCase):
    """测试 OniRagSearchTool 的打分逻辑"""

    def setUp(self):
        self.tool = OniRagSearchTool()
        self.sample_chunk = RagChunk(
            title="精炼金属",
            category="资源",
            tags=["资源", "金属"],
            source_url="https://example.com/refined_metal",
            section="",
            content="精炼金属是一种资源类型。金属矿石可以在金属精炼器中加工为精炼金属。",
            file_path="test.md",
        )

    def test_exact_title_match_gives_highest_score(self):
        score = self.tool._score_chunk(self.sample_chunk, "精炼金属")
        self.assertGreaterEqual(score, 10.0)

    def test_partial_title_match(self):
        score = self.tool._score_chunk(self.sample_chunk, "精炼")
        self.assertGreaterEqual(score, 5.0)
        self.assertLess(score, 10.0)

    def test_title_keyword_match(self):
        score = self.tool._score_chunk(self.sample_chunk, "金属")
        self.assertGreaterEqual(score, 2.0)

    def test_tag_match(self):
        chunk = RagChunk(
            title="测试", category="测试", tags=["氧气", "装备"],
            source_url="", section="", content="", file_path="t.md",
        )
        score = self.tool._score_chunk(chunk, "氧气")
        self.assertGreaterEqual(score, 2.0)

    def test_content_match_adds_score(self):
        chunk = RagChunk(
            title="无关标题", category="测试", tags=[],
            source_url="", section="", content="金属精炼器是一种重要设备。",
            file_path="t.md",
        )
        score = self.tool._score_chunk(chunk, "金属")
        # 内容中包含 "金属" 应有得分
        self.assertGreater(score, 0)

    def test_no_match_returns_zero(self):
        chunk = RagChunk(
            title="水草", category="植物", tags=[],
            source_url="", section="", content="海洋植物",
            file_path="t.md",
        )
        score = self.tool._score_chunk(chunk, "火箭引擎")
        self.assertEqual(score, 0)

    def test_section_match(self):
        chunk = RagChunk(
            title="复制人", category="复制人", tags=[],
            source_url="", section="新游戏",
            content="新游戏开始时选择复制人。",
            file_path="t.md",
        )
        score = self.tool._score_chunk(chunk, "新游戏")
        self.assertGreaterEqual(score, 2.0)


class TestOniRagSearchToolFormat(unittest.TestCase):
    """测试 OniRagSearchTool 的输出格式化"""

    def setUp(self):
        self.tool = OniRagSearchTool()

    def test_format_chunk_with_section(self):
        chunk = RagChunk(
            title="复制人", category="复制人", tags=[],
            source_url="https://example.com/dup",
            section="新游戏",
            content="游戏开始内容",
            file_path="test.md",
        )
        result = self.tool._format_chunk(chunk, 1, 10.0)
        self.assertIn("[1] 复制人 - 新游戏", result)
        self.assertIn("分类: 复制人", result)
        self.assertIn("https://example.com/dup", result)

    def test_format_chunk_without_section(self):
        chunk = RagChunk(
            title="精炼金属", category="资源", tags=["资源", "金属"],
            source_url="https://example.com/rm",
            section="",
            content="精炼金属内容预览。",
            file_path="test.md",
        )
        result = self.tool._format_chunk(chunk, 2, 15.5)
        self.assertIn("[2] 精炼金属", result)
        self.assertNotIn(" - ", result[:20])  # 没有 section 后缀
        self.assertIn("分类: 资源", result)

    def test_format_chunk_truncates_content(self):
        chunk = RagChunk(
            title="长内容", category="测试", tags=[],
            source_url="", section="",
            content="A" * 1000,
            file_path="t.md",
        )
        result = self.tool._format_chunk(chunk, 1, 5.0)
        # 内容应被截断到 600 字符
        self.assertLessEqual(len(result), 700)  # 600 + header


class TestOniRagSearchToolExecute(unittest.TestCase):
    """测试 OniRagSearchTool 的 execute 全流程"""

    def _make_loader(self, chunks: list[RagChunk]):
        loader = MagicMock()
        loader.load.return_value = chunks
        return loader

    def test_execute_returns_results(self):
        chunks = [
            RagChunk(
                title="精炼金属", category="资源",
                tags=["资源", "金属"], source_url="https://ex.com",
                section="", content="精炼金属说明", file_path="r.md",
            ),
            RagChunk(
                title="塑料", category="资源",
                tags=["固体", "资源"], source_url="https://ex.com",
                section="", content="塑料说明", file_path="r.md",
            ),
        ]
        tool = OniRagSearchTool()
        tool._loader = self._make_loader(chunks)
        import asyncio
        result = asyncio.run(tool.execute(query="精炼金属"))
        self.assertIn("精炼金属", result)
        self.assertIn("找到", result)
        self.assertIn("精炼金属说明", result)

    def test_execute_no_results(self):
        chunks = [
            RagChunk(
                title="水草", category="植物", tags=["植物"],
                source_url="", section="",
                content="水草说明", file_path="r.md",
            ),
        ]
        tool = OniRagSearchTool()
        tool._loader = self._make_loader(chunks)
        import asyncio
        result = asyncio.run(tool.execute(query="火箭引擎"))
        self.assertIn("未找到", result)
        self.assertIn("oni_wiki", result)

    def test_execute_empty_loader(self):
        tool = OniRagSearchTool()
        tool._loader = self._make_loader([])
        import asyncio
        result = asyncio.run(tool.execute(query="精炼金属"))
        self.assertIn("尚未加载", result)

    def test_execute_with_category_filter(self):
        chunks = [
            RagChunk(
                title="精炼金属", category="资源", tags=[],
                source_url="", section="",
                content="资源说明", file_path="02_resources/m.md",
            ),
            RagChunk(
                title="床铺", category="建筑", tags=[],
                source_url="", section="",
                content="建筑说明", file_path="01_buildings/f.md",
            ),
        ]
        tool = OniRagSearchTool()
        tool._loader = self._make_loader(chunks)
        import asyncio
        # 过滤资源分类
        result = asyncio.run(tool.execute(query="精炼金属", category="资源"))
        self.assertIn("精炼金属", result)
        self.assertNotIn("床铺", result)

    def test_execute_category_no_match(self):
        chunks = [
            RagChunk(
                title="精炼金属", category="资源", tags=[],
                source_url="", section="",
                content="资源说明", file_path="r.md",
            ),
        ]
        tool = OniRagSearchTool()
        tool._loader = self._make_loader(chunks)
        import asyncio
        result = asyncio.run(tool.execute(query="精炼金属", category="小动物"))
        self.assertIn("未找到相关内容", result)

    def test_execute_invalid_category_falls_back(self):
        """传入未知分类名时，降级为直接子串匹配"""
        chunks = [
            RagChunk(
                title="精炼金属", category="资源", tags=[],
                source_url="", section="",
                content="资源说明", file_path="r.md",
            ),
        ]
        tool = OniRagSearchTool()
        tool._loader = self._make_loader(chunks)
        import asyncio
        result = asyncio.run(tool.execute(query="精炼金属", category="unknown_cat"))
        self.assertIn("未找到相关内容", result)

    def test_execute_top_k_limits(self):
        chunks = [
            RagChunk(
                title=f"物品{i}", category="资源", tags=[],
                source_url="", section="",
                content=f"内容{i}", file_path="r.md",
            )
            for i in range(10)
        ]
        # 给所有 chunk 相同的关键词，确保都能匹配
        for c in chunks:
            c.content += " 金属"
            c.tags = ["金属"]
        tool = OniRagSearchTool()
        tool._loader = self._make_loader(chunks)
        import asyncio
        result = asyncio.run(tool.execute(query="金属", top_k=3))
        self.assertIn("3 个相关结果", result)

    def test_execute_top_k_clamped(self):
        """top_k 超出 [1,10] 范围时自动修正"""
        tool = OniRagSearchTool()
        # top_k 会被 clamp 到 1-10，不会报错
        import asyncio
        # 提供空 loader 以确保不会真正执行搜索
        tool._loader = self._make_loader([])
        result = asyncio.run(tool.execute(query="test", top_k=999))
        self.assertIn("尚未加载", result)


class TestOniRagSearchToolIntegration(unittest.TestCase):
    """集成测试：使用实际 RAG 数据目录"""

    REAL_RAG_DIR = str(PROJECT_ROOT / "data" / "oni_rag")

    @classmethod
    def setUpClass(cls):
        if not Path(cls.REAL_RAG_DIR).exists():
            raise unittest.SkipTest(f"RAG 数据目录不存在: {cls.REAL_RAG_DIR}")

    def setUp(self):
        self.tool = OniRagSearchTool()
        # 每个测试单独创建 loader 以隔离缓存
        self.tool._loader = OniRagLoader(data_dir=self.REAL_RAG_DIR)

    def test_integration_load_all_chunks(self):
        chunks = self.tool._loader.load(force=True)
        self.assertGreater(len(chunks), 500, f"应加载至少 500 个文档块，实际 {len(chunks)}")

    def test_integration_known_query(self):
        import asyncio
        result = asyncio.run(self.tool.execute(query="精炼金属"))
        self.assertIn("精炼金属", result)
        self.assertIn("找到", result)

    def test_integration_query_with_category(self):
        import asyncio
        result = asyncio.run(self.tool.execute(query="塑料", category="建筑"))
        self.assertIn("找到", result)

    def test_integration_category_no_result(self):
        """在不存在的分类中搜索，应返回提示"""
        import asyncio
        result = asyncio.run(self.tool.execute(query="塑料", category="不存在的分类"))
        self.assertIn("未找到相关内容", result)


class TestOniRagSearchToolEdgeCases(unittest.TestCase):
    """边界情况测试"""

    def test_execute_exception_handling(self):
        tool = OniRagSearchTool()
        loader = MagicMock()
        loader.load.side_effect = Exception("模拟错误")
        tool._loader = loader
        import asyncio
        result = asyncio.run(tool.execute(query="test"))
        self.assertIn("异常", result)

    def test_execute_empty_query(self):
        chunks = [
            RagChunk(
                title="精炼金属", category="资源", tags=[],
                source_url="", section="",
                content="内容", file_path="r.md",
            ),
        ]
        tool = OniRagSearchTool()
        tool._loader = self._make_loader(chunks)
        import asyncio
        result = asyncio.run(tool.execute(query=""))
        self.assertIn("请输入有效的搜索关键词", result)

    def _make_loader(self, chunks):
        loader = MagicMock()
        loader.load.return_value = chunks
        return loader


if __name__ == "__main__":
    unittest.main()
