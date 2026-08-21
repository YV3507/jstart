#!/usr/bin/env python3
# tests/core/tools/test_oni_wiki.py
"""
测试《缺氧》Wiki 查询工具（core/tools/oni_wiki.py，明文 Markdown 数据库版）。

覆盖：
  - 本地知识库命中（含同标题多块）→ 返回完整正文，不调用 API
  - 本地未命中 → API 兜底并**写回 Markdown**（新条目追加 / 就地更新）
  - 后台刷新：内容未变不重写、内容有变就地更新（保留 front-matter）、
    新条目追加、跳过窗口防重复拉取
  - **数据保护**：所有写测试使用工作区临时目录；对真实 data/oni_rag
    仅做只读验证（命中本地、不落盘、不改变任何文件）
"""

import asyncio
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.tools.oni_wiki import OniWikiTool
from tests.tmp_utils import workspace_tmpdir
from utils.oni_rag import OniRagLoader

# 模拟 bwiki API 输出（与 parse_bwiki_page_by_api 同构：标题行 + 信息框 + 正文）
API_OXYGEN = "【氧气】\n--------------------\n【密度】: 15.9994 克/摩尔\n--------------------\n氧气正文"
API_NEW_ITEM = "【新条目】\n--------------------\n【类型】: 测试\n--------------------\n全新条目正文"

# API_OXYGEN 经 convert_api_text_to_markdown 转换后的完整正文（含信息框表格）
OXYGEN_CONVERTED_BODY = "## 氧气\n\n| 属性 | 值 |\n|---|---|\n| 密度 | 15.9994 克/摩尔 |\n\n氧气正文"


def _seed_file(tmpdir: str, text: str, name: str = "gases.md") -> Path:
    p = Path(tmpdir) / name
    p.write_text(text, encoding="utf-8")
    return p


# 一个带完整 front-matter 的既有块（含未知键 subcategory/id，用于校验保留）
CHUNK_OXYGEN = """---
title: "氧气"
category: 资源
subcategory: resources_gas
id: 02_resources/gases/氧气
source: https://example.com/oxygen
tags: ["气体", "氧气"]
---

## 氧气

氧气是游戏中最重要的资源之一。
"""

CHUNK_OXYGEN_UPDATED_BODY = OXYGEN_CONVERTED_BODY


class TestOniWikiExecute(unittest.IsolatedAsyncioTestCase):
    """execute() 主流程"""

    def setUp(self):
        self.ctx = workspace_tmpdir()
        self.tmpdir = self.ctx.__enter__()

    def tearDown(self):
        self.ctx.__exit__(None, None, None)

    def _make_tool(self) -> OniWikiTool:
        return OniWikiTool(
            data_dir=self.tmpdir,
            auto_file=str(Path(self.tmpdir) / "17_wiki_auto.md"),
        )

    async def test_local_hit_returns_content_no_api(self):
        _seed_file(self.tmpdir, CHUNK_OXYGEN)
        tool = self._make_tool()
        with (
            patch.object(tool, "_trigger_refresh") as mock_refresh,
            patch("core.tools.oni_wiki.parse_bwiki_page_by_api", new=AsyncMock()) as mock_api,
        ):
            result = await tool.execute("氧气")
        self.assertIn("氧气是游戏中最重要的资源之一", result)
        self.assertIn("来自本地知识库", result)
        mock_refresh.assert_called_once_with("氧气")
        mock_api.assert_not_called()

    async def test_local_hit_multi_chunk_concatenated(self):
        # 同标题多块（页面按小节拆分）→ 全部返回
        _seed_file(self.tmpdir, CHUNK_OXYGEN + "\n\n---\n\n---\ntitle: \"氧气\"\nsource: https://example.com/oxygen\n---\n\n## 氧气\n\n第二小节内容\n")
        tool = self._make_tool()
        with patch.object(tool, "_trigger_refresh"):
            result = await tool.execute("氧气")
        self.assertIn("氧气是游戏中最重要的资源之一", result)
        self.assertIn("第二小节内容", result)

    async def test_miss_fetches_api_and_writes_markdown(self):
        tool = self._make_tool()
        with (
            patch("core.tools.oni_wiki.parse_bwiki_page_by_api",
                  new=AsyncMock(return_value=API_NEW_ITEM)) as mock_api,
            patch("core.tools.oni_wiki.search_bwiki_page", new=AsyncMock(return_value=[])),
        ):
            result = await tool.execute("新条目")
        self.assertIn("全新条目正文", result)
        mock_api.assert_awaited_once()

        # 已写回 Markdown：loader 能读回
        loader = OniRagLoader(data_dir=self.tmpdir)
        chunks = loader.load(force=True)
        self.assertEqual([c.title for c in chunks], ["新条目"])
        self.assertEqual(chunks[0].source_url, "https://wiki.biligame.com/oni/%E6%96%B0%E6%9D%A1%E7%9B%AE")

    async def test_miss_api_fails_no_write(self):
        tool = self._make_tool()
        with (
            patch("core.tools.oni_wiki.parse_bwiki_page_by_api",
                  new=AsyncMock(return_value="页面「X」不存在")),
            patch("core.tools.oni_wiki.search_bwiki_page", new=AsyncMock(return_value=[])),
        ):
            result = await tool.execute("X")
        self.assertIn("未找到", result)
        self.assertFalse(Path(self.tmpdir, "17_wiki_auto.md").exists())

    async def test_opensearch_fallback(self):
        tool = self._make_tool()
        # 精确查询失败（返回非【 开头）→ opensearch 命中 → 二次拉取成功
        with (
            patch("core.tools.oni_wiki.parse_bwiki_page_by_api",
                  new=AsyncMock(side_effect=["页面不存在", API_NEW_ITEM])),
            patch("core.tools.oni_wiki.search_bwiki_page",
                  new=AsyncMock(return_value=[("新条目", "https://wiki.biligame.com/oni/新条目")])),
        ):
            result = await tool.execute("新条目")
        self.assertIn("全新条目正文", result)


class TestOniWikiRefresh(unittest.IsolatedAsyncioTestCase):
    """后台刷新（_async_refresh / _trigger_refresh）"""

    def setUp(self):
        self.ctx = workspace_tmpdir()
        self.tmpdir = self.ctx.__enter__()

    def tearDown(self):
        self.ctx.__exit__(None, None, None)

    def _make_tool(self) -> OniWikiTool:
        return OniWikiTool(
            data_dir=self.tmpdir,
            auto_file=str(Path(self.tmpdir) / "17_wiki_auto.md"),
        )

    async def test_refresh_content_unchanged_no_rewrite(self):
        # 种子块正文与 API 转换结果完全一致 → 不重写文件
        seed = CHUNK_OXYGEN.split("---\n\n")[0] + "---\n\n" + CHUNK_OXYGEN_UPDATED_BODY + "\n"
        p = _seed_file(self.tmpdir, seed)
        tool = self._make_tool()
        with patch("core.tools.oni_wiki.parse_bwiki_page_by_api",
                   new=AsyncMock(return_value=API_OXYGEN)) as mock_api:
            await tool._async_refresh("氧气")
        mock_api.assert_awaited_once()
        # 文件未重写（无 updated_at 注入；正文保持种子值）
        text = p.read_text(encoding="utf-8")
        self.assertNotIn("updated_at", text)
        self.assertIn(CHUNK_OXYGEN_UPDATED_BODY, text)
        # 跳过窗口已设置 → 再次触发刷新不应拉取 API
        self.assertIn("氧气", tool._skip_until)
        self.assertTrue(tool._skip_until["氧气"] > time.time() + 1000)

    async def test_refresh_content_changed_updates_in_place(self):
        p = _seed_file(self.tmpdir, CHUNK_OXYGEN)
        tool = self._make_tool()
        with patch("core.tools.oni_wiki.parse_bwiki_page_by_api",
                   new=AsyncMock(return_value=API_OXYGEN)):
            await tool._async_refresh("氧气")
        text = p.read_text(encoding="utf-8")
        # 正文更新 + updated_at 注入 + 未知键保留
        self.assertIn("氧气正文", text)
        self.assertIn("updated_at", text)
        self.assertIn("subcategory: resources_gas", text)
        self.assertIn("id: 02_resources/gases/氧气", text)
        self.assertIn('tags: ["气体", "氧气"]', text)
        self.assertNotIn("氧气是游戏中最重要的资源之一", text)
        # loader 读回一致
        loader = OniRagLoader(data_dir=self.tmpdir)
        chunks = loader.load(force=True)
        self.assertEqual(chunks[0].content.strip(), CHUNK_OXYGEN_UPDATED_BODY)

    async def test_refresh_new_entry_appends_to_auto_file(self):
        tool = self._make_tool()
        with patch("core.tools.oni_wiki.parse_bwiki_page_by_api",
                   new=AsyncMock(return_value=API_NEW_ITEM)):
            await tool._async_refresh("新条目")
        auto = Path(self.tmpdir, "17_wiki_auto.md")
        self.assertTrue(auto.exists())
        loader = OniRagLoader(data_dir=self.tmpdir)
        chunks = loader.load(force=True)
        self.assertEqual([c.title for c in chunks], ["新条目"])
        self.assertIn("全新条目正文", chunks[0].content)

    async def test_refresh_failure_no_write(self):
        tool = self._make_tool()
        with (
            patch("core.tools.oni_wiki.parse_bwiki_page_by_api",
                  new=AsyncMock(return_value="页面不存在")),
            patch("core.tools.oni_wiki.search_bwiki_page", new=AsyncMock(return_value=[])),
        ):
            await tool._async_refresh("X")
        self.assertFalse(Path(self.tmpdir, "17_wiki_auto.md").exists())

    async def test_trigger_refresh_skip_window(self):
        tool = self._make_tool()
        # 跳过窗口内 → 不创建后台任务
        tool._skip_until["氧气"] = time.time() + 3600
        with patch.object(tool, "_async_refresh", new=AsyncMock()) as mock_refresh:
            tool._trigger_refresh("氧气")
            await asyncio.sleep(0)
            mock_refresh.assert_not_awaited()
        # 窗口外 → 创建后台任务并执行
        tool._skip_until.pop("氧气")
        with patch.object(tool, "_async_refresh", new=AsyncMock()) as mock_refresh:
            tool._trigger_refresh("氧气")
            await asyncio.sleep(0)
            mock_refresh.assert_awaited_once()

    async def test_concurrent_refresh_skipped(self):
        tool = self._make_tool()
        tool._pending_updates.add("氧气")
        with patch("core.tools.oni_wiki.parse_bwiki_page_by_api", new=AsyncMock()) as mock_api:
            await tool._async_refresh("氧气")
        mock_api.assert_not_awaited()


class TestOniWikiDataProtection(unittest.TestCase):
    """数据保护：对真实 data/oni_rag 仅读不写"""

    def test_real_data_read_only(self):
        real_dir = PROJECT_ROOT / "data" / "oni_rag"
        if not real_dir.is_dir():
            self.skipTest("真实数据目录不存在")
        auto = real_dir / "17_wiki_auto.md"
        # 快照：记录全部文件 mtime，确保本次测试无任何写入
        before = {
            str(p): p.stat().st_mtime_ns
            for p in real_dir.rglob("*") if p.is_file()
        }

        async def _run():
            tool = OniWikiTool(
                data_dir=str(real_dir),
                auto_file=str(auto),
            )
            with patch.object(tool, "_trigger_refresh"):
                return await tool.execute("氧气")

        result = asyncio.run(_run())
        self.assertIn("氧气", result)

        self.assertFalse(auto.exists(), "测试不得创建 17_wiki_auto.md")
        after = {
            str(p): p.stat().st_mtime_ns
            for p in real_dir.rglob("*") if p.is_file()
        }
        self.assertEqual(before, after, "测试不得修改任何真实数据文件")

    def test_clear_cache_invalidates_instances(self):
        with workspace_tmpdir() as tmpdir:
            _seed_file(tmpdir, CHUNK_OXYGEN)
            tool = OniWikiTool(data_dir=tmpdir, auto_file=str(Path(tmpdir) / "a.md"))
            self.assertTrue(tool._rag_loader.load(force=True))
            tool._skip_until["氧气"] = 9999999999.0
            OniWikiTool._clear_cache()
            self.assertEqual(tool._skip_until, {})
            # loader 失效后重新加载仍正常
            self.assertEqual(len(tool._rag_loader.load()), 1)


if __name__ == "__main__":
    unittest.main()
