#!/usr/bin/env python3
# tests/core/tools/test_oni_wiki.py
"""
测试《缺氧》Wiki 查询工具（core/tools/oni_wiki.py，明文 Markdown 数据库版）。

覆盖：
  - 本地知识库命中（含同标题多块）→ 返回完整正文，不调用 API
  - 本地未命中 → API 兜底并**写回 Markdown**（已有条目就地更新 / 新条目按分类落位）
  - 新条目落位：调用方 category → Wiki categories 映射 → 99_uncategorized 兜底，
    并按标题序插入 <分类目录>/_auto.md（不堆到文件末尾）
  - 数据库跟随 Wiki 演进：真实缺页删本地副本；重命名就地改名；
    **API 故障/被拦截/网络不可用绝不删除**（不确定 → 保守保留）
  - 后台刷新：内容未变不重写、内容有变就地更新、跳过窗口防重复拉取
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
from utils.parser.bwiki_api_parser import (
    FETCH_ERROR,
    FETCH_NOT_FOUND,
    FETCH_OK,
    PageResult,
)
from utils.wiki_sources import WIKI_CHAIN

# 模拟 bwiki API 输出（与 parse_bwiki_page_by_api 同构：标题行 + 信息框 + 正文）
API_OXYGEN = "【氧气】\n--------------------\n【密度】: 15.9994 克/摩尔\n--------------------\n氧气正文"
API_NEW_ITEM = "【新条目】\n--------------------\n【类型】: 测试\n--------------------\n全新条目正文"

# API_OXYGEN 经 convert_api_text_to_markdown 转换后的完整正文（含信息框表格）
OXYGEN_CONVERTED_BODY = "## 氧气\n\n| 属性 | 值 |\n|---|---|\n| 密度 | 15.9994 克/摩尔 |\n\n氧气正文"

# 无法判定分类时新条目的兜底落位（相对数据库根目录）
UNCATEGORIZED_AUTO = Path("99_uncategorized") / "_auto.md"

# 上游接缝：2026-09 起精确查询走 utils.wiki_sources.fetch_chain，测试只替换
# 「单源单页拉取」这一层，其余多源链逻辑（statuses / may_delete）真实执行。


def _page_ok(api_text: str, title: str = "") -> PageResult:
    """上游命中：返回以 【标题】 开头的正文。"""
    if not title:
        title = (
            api_text.split("】", 1)[0][1:].strip()
            if api_text.startswith("【")
            else ""
        )
    return PageResult(FETCH_OK, title, "", api_text)


def _page_not_found(title: str = "") -> PageResult:
    """该源明确回报缺页（仅当全链同结论时才可作为删除依据）。"""
    return PageResult(FETCH_NOT_FOUND, title, "", "")


def _page_error(title: str = "") -> PageResult:
    """该源不可达 / 响应异常（不确定，绝不据此删除）。"""
    return PageResult(FETCH_ERROR, title, "", "")


def _md_files(tmpdir: str) -> list[Path]:
    """临时目录内全部 Markdown 文件（用于断言"未落盘"）。"""
    return list(Path(tmpdir).rglob("*.md"))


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
        return OniWikiTool(data_dir=self.tmpdir)

    async def test_local_hit_returns_content_no_api(self):
        _seed_file(self.tmpdir, CHUNK_OXYGEN)
        tool = self._make_tool()
        with (
            patch.object(tool, "_trigger_refresh") as mock_refresh,
            patch("utils.wiki_sources.fetch_page_result", new=AsyncMock()) as mock_api,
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
            patch("utils.wiki_sources.fetch_page_result",
                  new=AsyncMock(return_value=_page_ok(API_NEW_ITEM))) as mock_api,
            patch("core.tools.oni_wiki.search_bwiki_page", new=AsyncMock(return_value=[])),
            patch("core.tools.oni_wiki.fetch_page_categories",
                  new=AsyncMock(return_value=[])),
        ):
            result = await tool.execute("新条目")
        self.assertIn("全新条目正文", result)
        mock_api.assert_awaited_once()

        # 无法判定分类 → 落未分类目录；loader 能读回
        self.assertTrue((Path(self.tmpdir) / UNCATEGORIZED_AUTO).exists())
        loader = OniRagLoader(data_dir=self.tmpdir)
        chunks = loader.load(force=True)
        self.assertEqual([c.title for c in chunks], ["新条目"])
        self.assertEqual(chunks[0].source_url, "https://wiki.biligame.com/oni/%E6%96%B0%E6%9D%A1%E7%9B%AE")

    async def test_miss_uses_caller_category_for_routing(self):
        """调用方 category 优先：命中时不查 Wiki 分类"""
        tool = self._make_tool()
        with (
            patch("utils.wiki_sources.fetch_page_result",
                  new=AsyncMock(return_value=_page_ok(API_NEW_ITEM))),
            patch("core.tools.oni_wiki.search_bwiki_page", new=AsyncMock(return_value=[])),
            patch("core.tools.oni_wiki.fetch_page_categories",
                  new=AsyncMock(return_value=[])) as mock_cats,
        ):
            await tool.execute("新条目", category="建筑")
        mock_cats.assert_not_awaited()
        self.assertTrue((Path(self.tmpdir) / "01_buildings" / "_auto.md").exists())
        chunks = OniRagLoader(data_dir=self.tmpdir).load(force=True)
        self.assertEqual(chunks[0].category, "建筑")

    async def test_miss_uses_wiki_category_when_no_hint(self):
        """无 category 提示 → 用 API 拉取的 Wiki categories 映射落位"""
        tool = self._make_tool()
        with (
            patch("utils.wiki_sources.fetch_page_result",
                  new=AsyncMock(return_value=_page_ok(API_NEW_ITEM))),
            patch("core.tools.oni_wiki.search_bwiki_page", new=AsyncMock(return_value=[])),
            patch("core.tools.oni_wiki.fetch_page_categories",
                  new=AsyncMock(return_value=["Category:资源", "Category:气体"])),
        ):
            await tool.execute("新条目")
        self.assertTrue((Path(self.tmpdir) / "02_resources" / "_auto.md").exists())
        chunks = OniRagLoader(data_dir=self.tmpdir).load(force=True)
        self.assertEqual(chunks[0].category, "资源")

    async def test_miss_category_api_failure_falls_back_uncategorized(self):
        """分类查询失败 → 落未分类，不影响写入本身"""
        tool = self._make_tool()
        with (
            patch("utils.wiki_sources.fetch_page_result",
                  new=AsyncMock(return_value=_page_ok(API_NEW_ITEM))),
            patch("core.tools.oni_wiki.search_bwiki_page", new=AsyncMock(return_value=[])),
            patch("core.tools.oni_wiki.fetch_page_categories",
                  new=AsyncMock(return_value=[])),
        ):
            result = await tool.execute("新条目")
        self.assertIn("全新条目正文", result)
        self.assertTrue((Path(self.tmpdir) / UNCATEGORIZED_AUTO).exists())

    async def test_miss_api_fails_no_write(self):
        tool = self._make_tool()
        with (
            patch("utils.wiki_sources.fetch_page_result",
                  new=AsyncMock(return_value=_page_not_found())),
            patch("core.tools.oni_wiki.search_bwiki_page", new=AsyncMock(return_value=[])),
        ):
            result = await tool.execute("X")
        self.assertIn("未找到", result)
        self.assertIn("Wiki 上不存在", result)   # 与"上游异常"区分文案
        self.assertEqual(_md_files(self.tmpdir), [])

    async def test_miss_upstream_error_no_write(self):
        """API 故障 / 被拦截 → 不落盘，提示按"网络不可用/上游异常"给出"""
        tool = self._make_tool()
        with (
            patch("utils.wiki_sources.fetch_page_result",
                  new=AsyncMock(return_value=_page_error())),
            patch("core.tools.oni_wiki.search_bwiki_page", new=AsyncMock(return_value=[])),
        ):
            result = await tool.execute("X")
        self.assertIn("未找到", result)
        self.assertIn("网络不可用", result)
        self.assertEqual(_md_files(self.tmpdir), [])

    async def test_opensearch_fallback(self):
        tool = self._make_tool()
        # 精确查询明确缺页 → opensearch 命中 → 二次拉取成功
        with (
            patch("utils.wiki_sources.fetch_page_result",
                  new=AsyncMock(return_value=_page_not_found())),
            patch("core.tools.oni_wiki.parse_bwiki_page_by_api",
                  new=AsyncMock(return_value=API_NEW_ITEM)),
            patch("core.tools.oni_wiki.search_bwiki_page",
                  new=AsyncMock(return_value=[("新条目", "https://wiki.biligame.com/oni/新条目")])),
            patch("core.tools.oni_wiki.fetch_page_categories",
                  new=AsyncMock(return_value=[])),
        ):
            result = await tool.execute("新条目")
        self.assertIn("全新条目正文", result)

    async def test_miss_confirmed_not_found_cached_no_repeat_api(self):
        """已确认"Wiki 上无此词条"→ 短期缓存，重复查询不再打 API（降低被限流风险）"""
        tool = self._make_tool()
        with (
            patch("utils.wiki_sources.fetch_page_result",
                  new=AsyncMock(return_value=_page_not_found())) as mock_api,
            patch("core.tools.oni_wiki.search_bwiki_page", new=AsyncMock(return_value=[])),
        ):
            first = await tool.execute("不存在的词条")
            second = await tool.execute("不存在的词条")
        self.assertEqual(first, second)
        # 缺页时链会问遍全部源（bwiki + wiki.gg），但第二次查询不再触网
        self.assertEqual(mock_api.await_count, len(WIKI_CHAIN))
        self.assertEqual(_md_files(self.tmpdir), [])

    async def test_miss_upstream_error_not_cached(self):
        """上游异常不缓存 → 网络恢复后立刻重试"""
        tool = self._make_tool()
        with (
            patch("utils.wiki_sources.fetch_page_result",
                  new=AsyncMock(return_value=_page_error())) as mock_api,
            patch("core.tools.oni_wiki.search_bwiki_page", new=AsyncMock(return_value=[])),
        ):
            await tool.execute("X")
            await tool.execute("X")
        self.assertEqual(mock_api.await_count, 2 * len(WIKI_CHAIN))

    async def test_sync_path_renames_local_copy_on_wiki_rename(self):
        """本地未命中（查新标题）+ Wiki 已把旧标题改名 → 旧副本就地改名，不留重复"""
        _seed_file(self.tmpdir, CHUNK_OXYGEN)
        tool = self._make_tool()
        renamed_api = (
            "【液氧】\n--------------------\n【类型】: 测试\n--------------------\n液氧正文内容"
        )
        with (
            patch("utils.wiki_sources.fetch_page_result",
                  new=AsyncMock(return_value=_page_ok(renamed_api))),
            patch("core.tools.oni_wiki.search_bwiki_page", new=AsyncMock(return_value=[])),
            patch("core.tools.oni_wiki.fetch_page_categories", new=AsyncMock(return_value=[])),
        ):
            # 用旧标题作为"查询词"，但本地索引查的是新标题（模拟用户直接问新名字）
            result = await tool._persist_and_return(
                "液氧", "", renamed_api, previous_title="氧气"
            )
        self.assertIn("液氧正文内容", result)
        titles = [c.title for c in OniRagLoader(data_dir=self.tmpdir).load(force=True)]
        self.assertEqual(titles, ["液氧"])          # 旧标题残留已消除
        self.assertFalse(Path(self.tmpdir, "99_uncategorized", "_auto.md").exists())


class TestOniWikiRefresh(unittest.IsolatedAsyncioTestCase):
    """后台刷新（_async_refresh / _trigger_refresh）"""

    def setUp(self):
        self.ctx = workspace_tmpdir()
        self.tmpdir = self.ctx.__enter__()

    def tearDown(self):
        self.ctx.__exit__(None, None, None)

    def _make_tool(self) -> OniWikiTool:
        return OniWikiTool(data_dir=self.tmpdir)

    async def test_refresh_content_unchanged_no_rewrite(self):
        # 种子块正文与 API 转换结果完全一致 → 不重写文件
        seed = CHUNK_OXYGEN.split("---\n\n")[0] + "---\n\n" + CHUNK_OXYGEN_UPDATED_BODY + "\n"
        p = _seed_file(self.tmpdir, seed)
        tool = self._make_tool()
        with patch("utils.wiki_sources.fetch_page_result",
                   new=AsyncMock(return_value=_page_ok(API_OXYGEN))) as mock_api:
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
        with patch("utils.wiki_sources.fetch_page_result",
                   new=AsyncMock(return_value=_page_ok(API_OXYGEN))):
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

    async def test_refresh_new_entry_written_to_category_dir(self):
        """新条目按 Wiki 分类落到 <分类目录>/_auto.md（不再是单一 auto 文件末尾）"""
        tool = self._make_tool()
        with (
            patch("utils.wiki_sources.fetch_page_result",
                  new=AsyncMock(return_value=_page_ok(API_NEW_ITEM))),
            patch("core.tools.oni_wiki.fetch_page_categories",
                  new=AsyncMock(return_value=["资源"])),
        ):
            await tool._async_refresh("新条目")
        target = Path(self.tmpdir, "02_resources", "_auto.md")
        self.assertTrue(target.exists())
        chunks = OniRagLoader(data_dir=self.tmpdir).load(force=True)
        self.assertEqual([c.title for c in chunks], ["新条目"])
        self.assertEqual(chunks[0].category, "资源")
        self.assertIn("全新条目正文", chunks[0].content)

    async def test_refresh_real_not_found_removes_local_copy(self):
        """真实缺页（精确缺页 + opensearch 无候选）→ 移除自动生成的本地副本"""
        # 2026-09 安全边界：只删本工具生成的 _auto.md，人工策展文件绝不波及
        auto_file = _seed_file(self.tmpdir, CHUNK_OXYGEN, name="_auto.md")
        tool = self._make_tool()
        with (
            patch("utils.wiki_sources.fetch_page_result",
                  new=AsyncMock(return_value=_page_not_found())),
            patch("core.tools.oni_wiki.search_bwiki_page", new=AsyncMock(return_value=[])),
            # 生产默认只报告不删；本用例验证「开关打开时」的删除机制
            patch("core.tools.oni_wiki._allow_auto_delete", True),
        ):
            await tool._async_refresh("氧气")
        self.assertEqual(tool._find_chunks_by_title("氧气"), [])
        # 唯一块被删 → 文件一并移除，不留空壳
        self.assertFalse(auto_file.exists())

    async def test_refresh_not_found_keeps_curated_copy(self):
        """缺页也不动人工策展文件（上游删页不代表本地贡献作废）"""
        curated = _seed_file(self.tmpdir, CHUNK_OXYGEN)
        tool = self._make_tool()
        with (
            patch("utils.wiki_sources.fetch_page_result",
                  new=AsyncMock(return_value=_page_not_found())),
            patch("core.tools.oni_wiki.search_bwiki_page", new=AsyncMock(return_value=[])),
            patch("core.tools.oni_wiki._allow_auto_delete", True),
        ):
            await tool._async_refresh("氧气")
        self.assertTrue(tool._find_chunks_by_title("氧气"))
        self.assertTrue(curated.exists())

    async def test_refresh_upstream_error_keeps_local_copy(self):
        """API 故障 / 被拦截 / 网络不可用 → 不确定，绝不删除本地副本"""
        p = _seed_file(self.tmpdir, CHUNK_OXYGEN)
        tool = self._make_tool()
        for bad in ("Wiki API 查询失败: HTTP 503", "解析页面时发生未知错误: boom"):
            with self.subTest(bad=bad):
                with patch("utils.wiki_sources.fetch_page_result",
                           new=AsyncMock(return_value=_page_error())):
                    await tool._async_refresh("氧气")
                self.assertEqual(len(tool._find_chunks_by_title("氧气")), 1)
        self.assertTrue(p.exists())

    async def test_refresh_redirect_renames_local_copy(self):
        """Wiki 重定向（直接查旧标题返回新页名）→ 本地就地改名，不留重复"""
        _seed_file(self.tmpdir, CHUNK_OXYGEN)
        tool = self._make_tool()
        redirected_api = (
            "【液氧】\n--------------------\n【类型】: 测试\n"
            "--------------------\n液氧正文"
        )
        with (
            # 直接查"氧气"即拿到"液氧"页面（MW 已解析重定向）→ 可靠的重命名证据
            patch("utils.wiki_sources.fetch_page_result",
                  new=AsyncMock(return_value=_page_ok(redirected_api))),
        ):
            await tool._async_refresh("氧气")
        chunks = OniRagLoader(data_dir=self.tmpdir).load(force=True)
        self.assertEqual([c.title for c in chunks], ["液氧"])
        self.assertIn("液氧正文", chunks[0].content)
        self.assertNotIn("氧气是游戏中最重要的资源之一", chunks[0].content)

    async def test_refresh_opensearch_title_change_does_not_rename(self):
        """opensearch 模糊命中的标题 ≠ 重命名证据 → 不改本地条目，只新增/更新命中的词条"""
        _seed_file(self.tmpdir, CHUNK_OXYGEN)
        tool = self._make_tool()
        matched_api = (
            "【氧气面罩】\n--------------------\n【类型】: 测试\n"
            "--------------------\n氧气面罩正文"
        )
        with (
            patch("utils.wiki_sources.fetch_page_result",
                  new=AsyncMock(return_value=_page_not_found())),
            patch("core.tools.oni_wiki.parse_bwiki_page_by_api",
                  new=AsyncMock(return_value=matched_api)),
            patch("core.tools.oni_wiki.search_bwiki_page",
                  new=AsyncMock(return_value=[("氧气面罩", "https://wiki.biligame.com/oni/氧气面罩")])),
            patch("core.tools.oni_wiki.fetch_page_categories", new=AsyncMock(return_value=[])),
        ):
            await tool._async_refresh("氧气")
        titles = sorted(c.title for c in OniRagLoader(data_dir=self.tmpdir).load(force=True))
        # 本地"氧气"保持原样（模糊命中不是改名依据），并新增"氧气面罩"
        self.assertEqual(titles, ["氧气", "氧气面罩"])

    async def test_refresh_failure_no_write(self):
        tool = self._make_tool()
        with (
            patch("utils.wiki_sources.fetch_page_result",
                  new=AsyncMock(return_value=_page_not_found())),
            patch("core.tools.oni_wiki.search_bwiki_page", new=AsyncMock(return_value=[])),
        ):
            await tool._async_refresh("X")
        self.assertEqual(_md_files(self.tmpdir), [])

    async def test_opensearch_failure_keeps_local_copy(self):
        """关键防线：opensearch **请求失败**（None）≠ 无候选 → 绝不删除本地副本"""
        p = _seed_file(self.tmpdir, CHUNK_OXYGEN)
        tool = self._make_tool()
        with (
            patch("utils.wiki_sources.fetch_page_result",
                  new=AsyncMock(return_value=_page_not_found())),
            patch("core.tools.oni_wiki.search_bwiki_page", new=AsyncMock(return_value=None)),
        ):
            await tool._async_refresh("氧气")
        self.assertEqual(len(tool._find_chunks_by_title("氧气")), 1)
        self.assertTrue(p.exists())

    async def test_refresh_ambiguous_fetch_keeps_local_copy(self):
        """API 故障 / 页面未返回正文 → 不确定，保留本地副本"""
        p = _seed_file(self.tmpdir, CHUNK_OXYGEN)
        tool = self._make_tool()
        with (
            patch("utils.wiki_sources.fetch_page_result",
                  new=AsyncMock(return_value=_page_error())),
            patch("core.tools.oni_wiki.search_bwiki_page", new=AsyncMock(return_value=[])),
        ):
            await tool._async_refresh("氧气")
        self.assertEqual(len(tool._find_chunks_by_title("氧气")), 1)
        self.assertTrue(p.exists())

    async def test_refresh_rename_skipped_when_target_exists(self):
        """目标标题已在库中 → 不改名（否则会出现两个同名块，页面身份被打乱）"""
        _seed_file(self.tmpdir, CHUNK_OXYGEN)
        _seed_file(
            self.tmpdir,
            '---\ntitle: "液氧"\nsource: https://example.com/lo\n---\n\n## 液氧\n\n液氧正文\n',
            name="liquids.md",
        )
        tool = self._make_tool()
        with (
            patch("utils.wiki_sources.fetch_page_result",
                  new=AsyncMock(return_value=_page_ok("【液氧】\n--------------------\n【类型】: 测试\n--------------------\n液氧新正文"))),
        ):
            await tool._async_refresh("氧气")
        titles = sorted(c.title for c in OniRagLoader(data_dir=self.tmpdir).load(force=True))
        self.assertEqual(titles, ["氧气", "液氧"])   # 旧标题保留，不制造同名重复

    async def test_refresh_wikilink_title_sanitized(self):
        """上游标题带 [[..]] 标记 → 落库前净化，不得污染 front-matter 的 title"""
        tool = self._make_tool()
        mangled = (
            "【[[精炼金属]]】\n--------------------\n【类型】: 资源\n"
            "--------------------\n精炼金属是一种资源类型。"
        )
        with (
            patch("utils.wiki_sources.fetch_page_result",
                  new=AsyncMock(return_value=_page_ok(mangled))),
            patch("core.tools.oni_wiki.fetch_page_categories",
                  new=AsyncMock(return_value=["金属"])),
        ):
            await tool._async_refresh("精炼金属")
        chunks = OniRagLoader(data_dir=self.tmpdir).load(force=True)
        self.assertEqual([c.title for c in chunks], ["精炼金属"])
        self.assertEqual(chunks[0].category, "资源")          # 金属 → 02_resources
        self.assertNotIn("[[", _md_files(self.tmpdir)[0].read_text(encoding="utf-8"))

    async def test_refresh_wiki_category_gas_routes_to_resources(self):
        """Wiki 用"气体"分类 → 资源目录（此前会落 99_uncategorized）"""
        tool = self._make_tool()
        with (
            patch("utils.wiki_sources.fetch_page_result",
                  new=AsyncMock(return_value=_page_ok(API_NEW_ITEM))),
            patch("core.tools.oni_wiki.fetch_page_categories",
                  new=AsyncMock(return_value=["Category:气体", "Category:未找到过时信息的页面"])),
        ):
            await tool._async_refresh("新条目")
        self.assertTrue(Path(self.tmpdir, "02_resources", "_auto.md").exists())
        chunks = OniRagLoader(data_dir=self.tmpdir).load(force=True)
        self.assertEqual(chunks[0].category, "资源")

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
        with patch("utils.wiki_sources.fetch_page_result", new=AsyncMock()) as mock_api:
            await tool._async_refresh("氧气")
        mock_api.assert_not_awaited()


class TestOniWikiDataProtection(unittest.TestCase):
    """数据保护：对真实 data/oni_rag 仅读不写。

    注意：分类目录内的 _auto.md（工具使用中新增词条的落位文件）在生产环境是
    **正常存在**的，因此不做"不得存在"断言；真正的保护是执行前后的全量 mtime
    快照对比——测试不得改变任何文件。
    """

    def test_real_data_read_only(self):
        real_dir = PROJECT_ROOT / "data" / "oni_rag"
        if not real_dir.is_dir():
            self.skipTest("真实数据目录不存在")
        # 快照：记录全部文件 mtime，确保本次测试无任何写入
        before = {
            str(p): p.stat().st_mtime_ns
            for p in real_dir.rglob("*") if p.is_file()
        }

        async def _run():
            tool = OniWikiTool(data_dir=str(real_dir))
            with patch.object(tool, "_trigger_refresh"):
                return await tool.execute("氧气")

        result = asyncio.run(_run())
        self.assertIn("氧气", result)

        after = {
            str(p): p.stat().st_mtime_ns
            for p in real_dir.rglob("*") if p.is_file()
        }
        self.assertEqual(before, after, "测试不得修改任何真实数据文件")

    def test_real_data_search_mode_read_only(self):
        """真实数据 + 搜索模式（top_k>1 / 分类）只读校验"""
        real_dir = PROJECT_ROOT / "data" / "oni_rag"
        if not real_dir.is_dir():
            self.skipTest("真实数据目录不存在")
        before = {
            str(p): p.stat().st_mtime_ns
            for p in real_dir.rglob("*") if p.is_file()
        }

        async def _run():
            tool = OniWikiTool(data_dir=str(real_dir))
            with patch.object(tool, "_trigger_refresh"):
                search = await tool.execute("精炼金属", top_k=5)
                category = await tool.execute("塑料", category="建筑", top_k=5)
                return search, category

        search, category = asyncio.run(_run())
        self.assertIn("找到", search)
        self.assertIn("精炼金属", search)
        self.assertIn("找到", category)
        after = {
            str(p): p.stat().st_mtime_ns
            for p in real_dir.rglob("*") if p.is_file()
        }
        self.assertEqual(before, after, "测试不得修改任何真实数据文件")

    def test_clear_cache_invalidates_instances(self):
        with workspace_tmpdir() as tmpdir:
            _seed_file(tmpdir, CHUNK_OXYGEN)
            tool = OniWikiTool(data_dir=tmpdir)
            self.assertTrue(tool._rag_loader.load(force=True))
            tool._skip_until["氧气"] = 9999999999.0
            OniWikiTool._clear_cache()
            self.assertEqual(tool._skip_until, {})
            # loader 失效后重新加载仍正常
            self.assertEqual(len(tool._rag_loader.load()), 1)


# =============================================================================
# 搜索模式（原 oni_rag_search 能力，2026-08 并入 query_oni_wiki）
# =============================================================================

def _chunk(title: str, category: str, content: str, **kw):
    """构造测试用 RagChunk。"""
    from utils.oni_rag import RagChunk
    return RagChunk(
        title=title, category=category,
        tags=kw.pop("tags", []), source_url=kw.pop("source_url", "https://ex.com"),
        section=kw.pop("section", ""), content=content,
        file_path=kw.pop("file_path", f"{category}/x.md"),
    )


class TestOniWikiSearchMode(unittest.IsolatedAsyncioTestCase):
    """合并后的搜索语义：top_k>1 列表 / top_k=1 查找 / 分类过滤 / 离线回退"""

    def setUp(self):
        self.ctx = workspace_tmpdir()
        self.tmpdir = self.ctx.__enter__()

    def tearDown(self):
        self.ctx.__exit__(None, None, None)

    def _make_tool(self, chunks: list) -> OniWikiTool:
        from unittest.mock import MagicMock
        tool = OniWikiTool(data_dir=self.tmpdir)
        loader = MagicMock()
        loader.load.return_value = chunks
        tool._rag_loader = loader
        return tool

    async def test_search_mode_returns_ranked_list(self):
        tool = self._make_tool([
            _chunk("精炼金属", "资源", "精炼金属说明"),
            _chunk("塑料", "资源", "塑料说明"),
        ])
        with patch.object(tool, "_trigger_refresh"):
            result = await tool.execute("精炼金属", top_k=5)
        self.assertIn("找到 1 个相关结果", result)
        self.assertIn("精炼金属说明", result)

    async def test_search_mode_ranked_and_limited(self):
        chunks = [_chunk(f"物品{i}", "资源", f"内容{i}") for i in range(10)]
        for c in chunks:
            c.content += " 金属"
            c.tags = ["金属"]
        tool = self._make_tool(chunks)
        with patch.object(tool, "_trigger_refresh"):
            result = await tool.execute("金属", top_k=3)
        self.assertIn("找到 3 个相关结果", result)

    async def test_lookup_mode_default_returns_full_content(self):
        """top_k=1（默认）返回最佳条目完整内容而非列表"""
        tool = self._make_tool([_chunk("精炼金属", "资源", "精炼金属说明")])
        with patch.object(tool, "_trigger_refresh") as mock_refresh:
            result = await tool.execute("精炼金属")
        self.assertIn("精炼金属说明", result)
        self.assertNotIn("找到", result.split("\n")[0])  # 非列表格式
        mock_refresh.assert_called_once_with("精炼金属")

    async def test_category_filter(self):
        tool = self._make_tool([
            _chunk("精炼金属", "资源", "资源说明", file_path="02_resources/m.md"),
            _chunk("床铺", "建筑", "建筑说明", file_path="01_buildings/f.md"),
        ])
        with patch.object(tool, "_trigger_refresh"):
            result = await tool.execute("精炼金属", category="资源", top_k=5)
        self.assertIn("精炼金属", result)
        self.assertNotIn("床铺", result)

    async def test_category_no_match_no_api(self):
        tool = self._make_tool([_chunk("精炼金属", "资源", "资源说明")])
        with (
            patch("utils.wiki_sources.fetch_page_result", new=AsyncMock()) as mock_api,
        ):
            result = await tool.execute("精炼金属", category="小动物")
        self.assertIn("未找到相关内容", result)
        mock_api.assert_not_awaited()

    async def test_char_fallback_match(self):
        """宽松匹配兜底：CJK 单字匹配"""
        tool = self._make_tool([_chunk("火箭引擎", "建筑", "火箭引擎说明")])
        with patch.object(tool, "_trigger_refresh"):
            result = await tool.execute("火引擎")
        self.assertIn("火箭引擎说明", result)

    async def test_offline_fallback_local_hit(self):
        """网络不可用 + 本地命中 → 返回本地内容（后台刷新静默失败不影响）"""
        tool = self._make_tool([_chunk("精炼金属", "资源", "精炼金属说明")])
        with (
            patch.object(tool, "_trigger_refresh"),
            patch("utils.wiki_sources.fetch_page_result", new=AsyncMock(return_value=_page_not_found())),
            patch("core.tools.oni_wiki.search_bwiki_page", new=AsyncMock(return_value=[])),
        ):
            result = await tool.execute("精炼金属")
        self.assertIn("精炼金属说明", result)

    async def test_offline_fallback_no_local_match(self):
        """网络不可用 + 本地无匹配 → 明确提示"""
        tool = self._make_tool([_chunk("水草", "植物", "水草说明")])
        with (
            patch("utils.wiki_sources.fetch_page_result", new=AsyncMock(return_value=_page_error())),
            patch("core.tools.oni_wiki.search_bwiki_page", new=AsyncMock(return_value=[])),
        ):
            result = await tool.execute("火箭引擎")
        self.assertIn("未找到", result)
        self.assertIn("网络不可用", result)

    async def test_empty_local_db_goes_api(self):
        """本地库为空 → 直接走 API；API 失败给出提示"""
        tool = self._make_tool([])
        with (
            patch("utils.wiki_sources.fetch_page_result", new=AsyncMock(return_value=_page_not_found())),
            patch("core.tools.oni_wiki.search_bwiki_page", new=AsyncMock(return_value=[])),
        ):
            result = await tool.execute("新条目")
        self.assertIn("未找到", result)

    async def test_empty_query(self):
        tool = self._make_tool([_chunk("水草", "植物", "内容")])
        result = await tool.execute("")
        self.assertIn("请输入有效的搜索关键词", result)

    async def test_loader_exception_handled(self):
        from unittest.mock import MagicMock
        tool = OniWikiTool(data_dir=self.tmpdir)
        loader = MagicMock()
        loader.load.side_effect = Exception("模拟错误")
        tool._rag_loader = loader
        result = await tool.execute("test")
        self.assertIn("异常", result)

    async def test_top_k_clamped(self):
        tool = self._make_tool([_chunk("水草", "植物", "内容")])
        with patch.object(tool, "_trigger_refresh"):
            result = await tool.execute("水草", top_k=999)
        self.assertIn("水草", result)


if __name__ == "__main__":
    unittest.main()
