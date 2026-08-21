#!/usr/bin/env python3
# tests/core/tools/test_oni_rag_writer.py
"""
测试《缺氧》知识库 Markdown 写入器（utils/oni_rag_writer.py）。

重点：
  - 写入结果能被 OniRagLoader 无损读回（round-trip）
  - 就地更新保留全部既有 front-matter 字段（含未知键）
  - 追加格式与现有文件一致（---\\n\\n--- 分隔）
  - **所有测试使用临时目录，绝不触碰真实 data/oni_rag**
"""

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from tests.tmp_utils import workspace_tmpdir
from utils.oni_rag import OniRagLoader
from utils.oni_rag_writer import (
    append_chunk,
    build_chunk_text,
    convert_api_text_to_markdown,
    serialize_frontmatter,
    update_chunk_body,
)

# 模拟真实文件的多块格式（与 test_oni_rag.SAMPLE_MD 同构）
SAMPLE_TWO_BLOCKS = """---
title: "氧气"
category: 资源
subcategory: resources_gas
id: 02_resources/gases/氧气
source: https://example.com/oxygen
tags: ["气体", "氧气"]
---

## 氧气

氧气是游戏中最重要的资源之一。

---

---
title: "氢气"
category: 资源
source: https://example.com/hydrogen
tags: ["气体"]
---

## 氢气

氢气是最轻的气体。
"""


class TestSerializeFrontmatter(unittest.TestCase):
    """front-matter 序列化"""

    def test_basic_fields(self):
        text = serialize_frontmatter({
            "title": "氧气", "category": "资源", "tags": ["气体", "氧气"],
        })
        self.assertIn('title: 氧气', text)          # 无特殊字符 → 裸值
        self.assertIn("category: 资源", text)
        self.assertIn('tags: ["气体", "氧气"]', text)  # tags 元素统一引号

    def test_special_chars_quoted(self):
        # 冒号 / 引号 / 反斜杠 → 双引号包裹并转义
        text = serialize_frontmatter({"title": '测试:含冒号"引号"\\反斜杠'})
        self.assertIn(r'title: "测试:含冒号\"引号\"\\反斜杠"', text)

    def test_empty_value_quoted(self):
        self.assertEqual(serialize_frontmatter({"title": ""}), 'title: ""')

    def test_unknown_key_appended(self):
        text = serialize_frontmatter({
            "title": "A", "updated_at": "2026-08-14 10:00:00",
        })
        lines = text.split("\n")
        self.assertEqual(lines[0], "title: A")
        self.assertEqual(lines[1], 'updated_at: "2026-08-14 10:00:00"')


class TestChunkRoundTrip(unittest.TestCase):
    """写入 → loader 读回的一致性"""

    def _load_titles(self, tmpdir: str) -> list[str]:
        loader = OniRagLoader(data_dir=tmpdir)
        return [c.title for c in loader.load(force=True)]

    def test_build_chunk_round_trip(self):
        with workspace_tmpdir() as tmpdir:
            file_path = Path(tmpdir) / "test.md"
            file_path.write_text(
                build_chunk_text(
                    {"title": "氧气", "category": "资源", "tags": ["气体"]},
                    "## 氧气\n\n氧气正文",
                ),
                encoding="utf-8",
            )
            loader = OniRagLoader(data_dir=tmpdir)
            chunks = loader.load(force=True)
            self.assertEqual(len(chunks), 1)
            self.assertEqual(chunks[0].title, "氧气")
            self.assertEqual(chunks[0].category, "资源")
            self.assertEqual(chunks[0].tags, ["气体"])
            self.assertIn("氧气正文", chunks[0].content)

    def test_append_to_new_file(self):
        with workspace_tmpdir() as tmpdir:
            auto = Path(tmpdir) / "17_wiki_auto.md"
            append_chunk(auto, {"title": "新条目"}, "## 新条目\n\n内容")
            self.assertTrue(auto.exists())
            self.assertEqual(self._load_titles(tmpdir), ["新条目"])

    def test_append_to_existing_file(self):
        with workspace_tmpdir() as tmpdir:
            auto = Path(tmpdir) / "auto.md"
            auto.write_text(
                build_chunk_text({"title": "A"}, "## A\n\n内容A"),
                encoding="utf-8",
            )
            append_chunk(auto, {"title": "B"}, "## B\n\n内容B")
            titles = self._load_titles(tmpdir)
            self.assertEqual(titles, ["A", "B"])
            # 追加后文件仍能被正确切分（无残留分隔符问题）
            text = auto.read_text(encoding="utf-8")
            self.assertIn("\n\n---\n\n---\n", text)

    def test_append_round_trip_multi(self):
        with workspace_tmpdir() as tmpdir:
            auto = Path(tmpdir) / "auto.md"
            for i in range(5):
                append_chunk(auto, {"title": f"条目{i}"}, f"## 条目{i}\n\n正文{i}")
            titles = self._load_titles(tmpdir)
            self.assertEqual(titles, [f"条目{i}" for i in range(5)])


class TestUpdateChunkBody(unittest.TestCase):
    """就地更新"""

    def test_update_preserves_unknown_keys(self):
        with workspace_tmpdir() as tmpdir:
            file_path = Path(tmpdir) / "gases.md"
            file_path.write_text(SAMPLE_TWO_BLOCKS, encoding="utf-8")

            ok = update_chunk_body(
                file_path, "氧气", "## 氧气\n\n更新后的正文",
                extra_meta={"updated_at": "2026-08-14 10:00:00"},
            )
            self.assertTrue(ok)

            text = file_path.read_text(encoding="utf-8")
            # 未知键（subcategory/id）与 tags 原样保留
            self.assertIn("subcategory: resources_gas", text)
            self.assertIn("id: 02_resources/gases/氧气", text)
            self.assertIn('tags: ["气体", "氧气"]', text)
            self.assertIn("updated_at: \"2026-08-14 10:00:00\"", text)
            # 正文已替换，且“氢气”块未受影响
            self.assertIn("更新后的正文", text)
            self.assertNotIn("氧气是游戏中最重要的资源", text)
            self.assertIn("氢气是最轻的气体", text)

    def test_update_not_found_returns_false(self):
        with workspace_tmpdir() as tmpdir:
            file_path = Path(tmpdir) / "gases.md"
            file_path.write_text(SAMPLE_TWO_BLOCKS, encoding="utf-8")
            before = file_path.read_text(encoding="utf-8")
            ok = update_chunk_body(file_path, "不存在的标题", "新正文")
            self.assertFalse(ok)
            self.assertEqual(file_path.read_text(encoding="utf-8"), before)

    def test_update_missing_file_returns_false(self):
        with workspace_tmpdir() as tmpdir:
            ok = update_chunk_body(Path(tmpdir) / "none.md", "X", "正文")
            self.assertFalse(ok)

    def test_update_body_with_block_separator_rejected(self):
        """正文含块分隔符（---\\n\\n---）→ 拒绝写入，原文件不变"""
        with workspace_tmpdir() as tmpdir:
            file_path = Path(tmpdir) / "gases.md"
            file_path.write_text(SAMPLE_TWO_BLOCKS, encoding="utf-8")
            before = file_path.read_text(encoding="utf-8")
            ok = update_chunk_body(file_path, "氧气", "## 氧气\n\n前半\n\n---\n\n---\n后半")
            self.assertFalse(ok)
            self.assertEqual(file_path.read_text(encoding="utf-8"), before)

    def test_append_missing_title_rejected(self):
        """缺少 title 的追加 → ValueError，不落盘"""
        with workspace_tmpdir() as tmpdir:
            auto = Path(tmpdir) / "auto.md"
            with self.assertRaises(ValueError):
                append_chunk(auto, {}, "## 无标题")
            self.assertFalse(auto.exists())

    def test_append_body_with_block_separator_rejected(self):
        """追加正文含块分隔符 → ValueError，原文件不变"""
        with workspace_tmpdir() as tmpdir:
            auto = Path(tmpdir) / "auto.md"
            auto.write_text(build_chunk_text({"title": "A"}, "## A\n\n内容A"), encoding="utf-8")
            before = auto.read_text(encoding="utf-8")
            with self.assertRaises(ValueError):
                append_chunk(auto, {"title": "B"}, "## B\n\n前半\n\n---\n\n---\n后半")
            self.assertEqual(auto.read_text(encoding="utf-8"), before)

    def test_update_round_trip(self):
        with workspace_tmpdir() as tmpdir:
            file_path = Path(tmpdir) / "gases.md"
            file_path.write_text(SAMPLE_TWO_BLOCKS, encoding="utf-8")
            update_chunk_body(
                file_path, "氧气", "## 氧气\n\n新内容",
                extra_meta={"updated_at": "2026-08-14 10:00:00"},
            )
            loader = OniRagLoader(data_dir=tmpdir)
            chunks = loader.load(force=True)
            oxygen = next(c for c in chunks if c.title == "氧气")
            self.assertEqual(oxygen.content.strip(), "## 氧气\n\n新内容")
            self.assertEqual(oxygen.category, "资源")
            self.assertEqual(oxygen.source_url, "https://example.com/oxygen")


class TestConvertApiTextToMarkdown(unittest.TestCase):
    """bwiki API 扁平输出 → Markdown 转换"""

    def test_with_infobox(self):
        meta, body = convert_api_text_to_markdown(
            "【氧气】\n--------------------\n【密度】: 15.9994 克/摩尔\n"
            "【其他】: 无色\n--------------------\n氧气正文\n【用途】\n用于呼吸"
        )
        self.assertEqual(meta["title"], "氧气")
        self.assertTrue(body.startswith("## 氧气"))
        self.assertIn("| 属性 | 值 |", body)
        self.assertIn("| 密度 | 15.9994 克/摩尔 |", body)
        self.assertIn("## 用途", body)
        self.assertIn("用于呼吸", body)

    def test_without_infobox(self):
        meta, body = convert_api_text_to_markdown(
            "【隔热砖】\n正文内容\n【使用】\n建造用"
        )
        self.assertEqual(meta["title"], "隔热砖")
        self.assertNotIn("| 属性 |", body)
        self.assertIn("## 使用", body)

    def test_default_title_fallback(self):
        meta, body = convert_api_text_to_markdown("无标题内容", default_title="兜底标题")
        self.assertEqual(meta["title"], "兜底标题")
        self.assertTrue(body.startswith("## 兜底标题"))


class TestAtomicWrite(unittest.TestCase):
    """原子写入：不残留 .tmp 文件"""

    def test_no_tmp_leftover(self):
        with workspace_tmpdir() as tmpdir:
            auto = Path(tmpdir) / "auto.md"
            append_chunk(auto, {"title": "A"}, "## A")
            self.assertFalse(auto.with_name("auto.md.tmp").exists())
            update_chunk_body(auto, "A", "## A\n\n新版", extra_meta={"updated_at": "x"})
            self.assertFalse(auto.with_name("auto.md.tmp").exists())


if __name__ == "__main__":
    unittest.main()
