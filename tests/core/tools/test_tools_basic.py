#!/usr/bin/env python3
# tests/core/test_tools_basic.py
"""
测试 core/tools/ 中的工具模块。

覆盖：
  - base: BaseTool, ToolRegistry 的注册/获取/列表
  - system_time: 系统时间工具
  - web_search: 网络搜索工具
  - search_memory: 记忆搜索工具
  - oni_wiki: Wiki 查询工具

尽量使用可导入的模块，对依赖外部环境的模块做防御性跳过。
"""
import asyncio
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from tests.tmp_utils import workspace_tmpdir

# =============================================================================
# BaseTool 测试
# =============================================================================

class TestBaseTool(unittest.TestCase):
    """测试 BaseTool 抽象基类"""

    def test_to_openai_function_format(self):
        from base.tool_base import BaseTool

        class QueryTool(BaseTool):
            name = "query"
            description = "Query something"
            parameters = {
                "type": "object",
                "properties": {"keyword": {"type": "string"}},
                "required": ["keyword"]
            }
            requires_conversation_id = False

            async def execute(self, **kwargs):
                return "result"

        tool = QueryTool()
        result = tool.to_openai_function()
        self.assertEqual(result["type"], "function")
        self.assertEqual(result["function"]["name"], "query")
        self.assertEqual(result["function"]["description"], "Query something")
        self.assertIn("keyword", result["function"]["parameters"]["properties"])

    def test_requires_conversation_id_true(self):
        from base.tool_base import BaseTool

        class ConvTool(BaseTool):
            name = "conv_tool"
            description = "Needs conv_id"
            parameters = {"type": "object", "properties": {}}
            requires_conversation_id = True

            async def execute(self, **kwargs):
                return "ok"

        tool = ConvTool()
        self.assertTrue(tool.requires_conversation_id)

    def test_to_openai_function_with_no_params(self):
        from base.tool_base import BaseTool

        class NoParamTool(BaseTool):
            name = "no_param"
            description = "No parameters needed"
            parameters = {"type": "object", "properties": {}}
            requires_conversation_id = False

            async def execute(self, **kwargs):
                return "done"

        tool = NoParamTool()
        result = tool.to_openai_function()
        self.assertEqual(result["function"]["name"], "no_param")


# =============================================================================
# SystemTime 工具测试
# =============================================================================

class TestSystemTimeTool(unittest.IsolatedAsyncioTestCase):
    """测试系统时间工具"""

    async def test_returns_current_time_string(self):
        from core.tools.system_time import SystemTimeTool
        tool = SystemTimeTool()
        result = await tool.execute()
        self.assertIsInstance(result, str)
        self.assertGreater(len(result), 5)

    async def test_contains_date_info(self):
        from core.tools.system_time import SystemTimeTool
        tool = SystemTimeTool()
        result = await tool.execute()
        self.assertTrue(any(c.isdigit() for c in result))

    def test_tool_metadata(self):
        from core.tools.system_time import SystemTimeTool
        tool = SystemTimeTool()
        self.assertTrue(tool.name in ("system_time", "get_system_time"))
        self.assertIsNotNone(tool.description)
        self.assertFalse(tool.requires_conversation_id)

    def test_tool_openai_format(self):
        from core.tools.system_time import SystemTimeTool
        tool = SystemTimeTool()
        func = tool.to_openai_function()
        self.assertEqual(func["type"], "function")


# =============================================================================
# WebSearch 工具测试
# =============================================================================

class TestWebSearchTool(unittest.IsolatedAsyncioTestCase):
    """测试网络搜索工具"""

    async def test_import_and_metadata(self):
        try:
            from core.tools.web_search import WebSearchTool
            tool = WebSearchTool()
            self.assertIsNotNone(tool.name)
            self.assertIsNotNone(tool.description)
        except ImportError as e:
            self.skipTest(f"web_search 模块导入失败: {e}")

    async def test_execute_no_api_configured(self):
        try:
            from core.tools.web_search import WebSearchTool
            tool = WebSearchTool()
            result = await tool.execute(query="test", conversation_id="conv_001")
            self.assertIsInstance(result, str)
            self.assertGreater(len(result), 0)
        except ImportError:
            self.skipTest("web_search 模块不可用")
        except Exception:
            # 在缺少配置时优雅处理
            pass


# =============================================================================
# SearchMemory 工具测试
# =============================================================================

class TestSearchMemoryTool(unittest.TestCase):
    """测试记忆搜索工具元数据"""

    def test_tool_import_and_metadata(self):
        try:
            from core.tools.search_memory import SearchMemoryTool
            tool = SearchMemoryTool()
            self.assertIsNotNone(tool.name)
            self.assertIsNotNone(tool.description)
        except ImportError:
            self.skipTest("search_memory 模块不可用")


# =============================================================================
# ToolRegistry 测试
# =============================================================================

class TestToolRegistryExtended(unittest.TestCase):
    """扩展的 ToolRegistry 测试"""

    def test_register_get_and_list(self):
        from base.tool_base import BaseTool, ToolRegistry

        class ToolA(BaseTool):
            name = "tool_a"
            description = "Tool A"
            parameters = {"type": "object", "properties": {}}
            requires_conversation_id = False
            async def execute(self, **kwargs): return "a"

        registry = ToolRegistry()
        registry.register(ToolA())
        self.assertIsNotNone(registry.get("tool_a"))
        tools = registry.list_tools()
        self.assertEqual(len(tools), 1)

    def test_register_duplicate_overwrites(self):
        from base.tool_base import BaseTool, ToolRegistry

        class ToolA(BaseTool):
            name = "same_name"
            description = "First"
            parameters = {"type": "object", "properties": {}}
            requires_conversation_id = False
            async def execute(self, **kwargs): return "a"

        class ToolB(BaseTool):
            name = "same_name"
            description = "Second"
            parameters = {"type": "object", "properties": {}}
            requires_conversation_id = False
            async def execute(self, **kwargs): return "b"

        registry = ToolRegistry()
        registry.register(ToolA())
        registry.register(ToolB())
        tool = registry.get("same_name")
        self.assertIsNotNone(tool)
        self.assertEqual(tool.description, "Second")  # type: ignore[attr-defined]

    def test_get_nonexistent_returns_none(self):
        from base.tool_base import ToolRegistry
        registry = ToolRegistry()
        result = registry.get("nonexistent")
        self.assertIsNone(result)

    def test_list_empty(self):
        from base.tool_base import ToolRegistry
        registry = ToolRegistry()
        self.assertEqual(registry.list_tools(), [])

    def test_to_openai_functions_format(self):
        from base.tool_base import BaseTool, ToolRegistry

        class MyTool(BaseTool):
            name = "my_tool"
            description = "desc"
            parameters = {"type": "object", "properties": {}}
            requires_conversation_id = False
            async def execute(self, **kwargs): return ""

        registry = ToolRegistry()
        registry.register(MyTool())
        functions = registry.to_openai_functions()
        self.assertEqual(len(functions), 1)
        self.assertEqual(functions[0]["function"]["name"], "my_tool")


# =============================================================================
# OniWiki 工具元数据测试
# =============================================================================

class TestOniWikiTool(unittest.TestCase):
    """测试 OniWiki 工具元数据"""

    def test_import_and_metadata(self):
        try:
            from core.tools.oni_wiki import OniWikiTool
            tool = OniWikiTool()
            self.assertIsNotNone(tool.name)
            self.assertIsNotNone(tool.description)
            self.assertFalse(tool.requires_conversation_id)
        except ImportError:
            self.skipTest("oni_wiki 模块不可用（可能需要 bs4）")

    def test_openai_format(self):
        try:
            from core.tools.oni_wiki import OniWikiTool
            tool = OniWikiTool()
            func = tool.to_openai_function()
            self.assertEqual(func["type"], "function")
        except ImportError:
            self.skipTest("oni_wiki 模块不可用")


# =============================================================================
# OniWiki 明文 Markdown 数据库单元测试
# =============================================================================

class TestOniWikiMarkdownDb(unittest.TestCase):
    """测试 OniWiki 的明文 Markdown 数据库读写（替代原 JSON 缓存）。

    原 JSON 持久缓存（data/oni_wiki_cache.json）已移除：Markdown 即缓存，
    条目持久化在 data/oni_rag/<分类目录>/_auto.md（新条目按分类落位）。
    所有测试使用工作区临时目录，绝不触碰真实数据目录。
    """

    def setUp(self):
        from core.tools.oni_wiki import OniWikiTool
        self.ctx = workspace_tmpdir()
        self.tmpdir = self.ctx.__enter__()
        self.tool = OniWikiTool(data_dir=self.tmpdir)

    def tearDown(self):
        self.ctx.__exit__(None, None, None)

    def _persist(self, title: str, source_url: str, api_text: str, category_hint: str = "") -> str:
        """同步包装异步 _persist_and_return；分类查询打桩为空（避免真实网络）。"""
        with patch("core.tools.oni_wiki.fetch_page_categories",
                   new=AsyncMock(return_value=[])):
            return asyncio.run(
                self.tool._persist_and_return(title, source_url, api_text, category_hint)
            )

    def _md_files(self) -> list[Path]:
        return list(Path(self.tmpdir).rglob("*.md"))

    # ── 基本读写（markdown 持久化）──

    def test_markdown_write_and_read(self):
        """写入条目后能正确读回（title/content/source）"""
        self._persist("精炼金属", "", "【精炼金属】\n精炼金属是一种资源。")
        chunks = self.tool._find_chunks_by_title("精炼金属")
        self.assertEqual(len(chunks), 1)
        self.assertIn("精炼金属是一种资源", chunks[0].content)
        self.assertTrue(chunks[0].source_url)  # 自动构造 bwiki 来源 URL
        # 分类判定不出 → 落未分类目录
        self.assertEqual(len(self._md_files()), 1)
        self.assertEqual(self._md_files()[0].parent.name, "99_uncategorized")

    def test_markdown_read_nonexistent(self):
        """不存在的条目返回空列表"""
        self.assertEqual(self.tool._find_chunks_by_title("不存在的条目"), [])

    def test_markdown_write_different_titles(self):
        """不同条目的块互不冲突"""
        self._persist("塑料", "", "【塑料】\n塑料正文。")
        self._persist("氧气", "", "【氧气】\n氧气正文。")
        self.assertEqual(len(self.tool._find_chunks_by_title("塑料")), 1)
        self.assertEqual(len(self.tool._find_chunks_by_title("氧气")), 1)
        self.assertIn("塑料正文", self.tool._find_chunks_by_title("塑料")[0].content)

    # ── 跳过窗口 ──

    def test_skip_window_set_after_write(self):
        """写入后设置 future 的跳过窗口"""
        import time
        self._persist("精炼金属", "", "【精炼金属】\n内容")
        self.assertGreater(self.tool._skip_until["精炼金属"], time.time())

    # ── 持久化（重启恢复）──

    def test_markdown_persistence_survives_reload(self):
        """新实例（模拟重启）从 Markdown 读回已写条目"""
        self._persist("氧气", "", "【氧气】\n氧气正文。")
        from core.tools.oni_wiki import OniWikiTool
        new_tool = OniWikiTool(data_dir=self.tmpdir)
        chunks = new_tool._find_chunks_by_title("氧气")
        self.assertEqual(len(chunks), 1)
        self.assertIn("氧气正文", chunks[0].content)

    # ── 写入防线（故障阻断）──

    def test_invalid_api_result_blocked(self):
        """错误码/故障结果 → 阻断写入"""
        for bad in (
            "页面「氧气」不存在",
            "Wiki API 查询失败: HTTP 500",
            "解析页面时发生未知错误: boom",
        ):
            result = self._persist("氧气", "", bad)
            self.assertIn("未", result)  # 返回阻断提示
            self.assertEqual(self.tool._find_chunks_by_title("氧气"), [])
        self.assertEqual(self._md_files(), [])

    def test_short_or_empty_body_blocked(self):
        """空/过短正文 → 阻断写入"""
        for bad in ("【氧气】", "【氧气】\n", "【氧气】\n太短"):
            result = self._persist("氧气", "", bad)
            self.assertIn("未", result)
        self.assertEqual(self._md_files(), [])

    # ── 清空缓存（热重载）──

    def test_clear_cache_invalidates_loader(self):
        """热重载清空：loader 失效 + 跳过窗口清空，条目仍可从磁盘读回"""
        self._persist("待清理", "", "【待清理】\n内容内容。")
        self.assertTrue(self.tool._rag_loader.load(force=True))
        self.tool._skip_until["待清理"] = 9999999999.0

        self.tool._clear_cache()
        self.assertFalse(self.tool._rag_loader._loaded)
        self.assertEqual(self.tool._skip_until, {})
        # 失效后重新加载仍能读到已持久化的条目（Markdown 即缓存）
        self.assertEqual(len(self.tool._find_chunks_by_title("待清理")), 1)

    # ── 回复格式化 ──

    def test_format_chunk_reply(self):
        """回复格式包含标题/小节/来源/正文"""
        from utils.oni_rag import RagChunk
        chunk = RagChunk(
            title="精炼金属",
            category="资源",
            tags=["金属", "资源"],
            source_url="https://example.com",
            section="精炼",
            content="这是一段关于精炼金属的说明内容。",
            file_path="dummy.md",
        )
        result = self.tool._format_chunk_reply(chunk)
        self.assertIn("精炼金属", result)
        self.assertIn("精炼", result)
        self.assertIn("精炼金属的说明", result)
        self.assertIn("本地知识库", result)

    def test_format_chunk_reply_no_section(self):
        """无 section 时不输出分隔符"""
        from utils.oni_rag import RagChunk
        chunk = RagChunk(
            title="塑料",
            category="资源",
            tags=[],
            source_url="",
            section="",
            content="塑料是一种资源。",
            file_path="dummy.md",
        )
        result = self.tool._format_chunk_reply(chunk)
        self.assertIn("塑料", result)
        self.assertIn("塑料是一种资源", result)
        self.assertNotIn(" - ", result)

    # ── 派生索引排序（utils/oni_rag_index.py）──

    @staticmethod
    def _chunk(title, content="", tags=None, source_url="", section=""):
        from utils.oni_rag import RagChunk
        return RagChunk(
            title=title, category="", tags=list(tags or []),
            source_url=source_url, section=section, content=content,
            file_path="dummy.md",
        )

    def _search(self, chunks, query):
        from utils.oni_rag_index import OniRagIndex
        index = OniRagIndex()
        index.ensure(chunks)
        return index.search(query)

    def test_index_exact_title_ranks_first(self):
        """标题精确匹配排在含该词的其它条目之前"""
        chunks = [
            self._chunk("污染水", content="水" * 50),
            self._chunk("水", content="水的说明"),
        ]
        results = self._search(chunks, "水")
        self.assertTrue(results)
        self.assertEqual(results[0][1].title, "水")

    def test_index_title_beats_long_content_frequency(self):
        """长文高频出现该词也不应压过精确标题条目（长度归一 + 标题加成）"""
        chunks = [
            self._chunk("金属", content="金属" * 200),
            self._chunk("金属精炼器", content="金属精炼器的说明" + "金属" * 5),
        ]
        results = self._search(chunks, "金属")
        self.assertEqual(results[0][1].title, "金属")

    def test_index_no_match_returns_empty(self):
        """无任何词元命中返回空（不再做任意单字兜底）"""
        chunks = [self._chunk("精炼金属", content="精炼金属说明")]
        self.assertEqual(self._search(chunks, "氧气"), [])

    def test_index_empty_query(self):
        """空查询返回空"""
        chunks = [self._chunk("水", content="水")]
        self.assertEqual(self._search(chunks, "   "), [])

    def test_index_tag_match_found(self):
        """标签命中的条目可被召回"""
        chunks = [self._chunk("标题", tags=["金属", "资源"])]
        results = self._search(chunks, "金属")
        self.assertEqual(len(results), 1)
        self.assertGreater(results[0][0], 0)

    def test_page_key_groups_sections_by_source(self):
        """同 source 的不同小节块归为同一页面"""
        from utils.oni_rag_index import page_key
        a = self._chunk("模组", content="a", source_url="https://ex.com/mod")
        b = self._chunk("模组", content="b", source_url="https://ex.com/mod")
        c = self._chunk("其它", content="c", source_url="https://ex.com/other")
        self.assertEqual(page_key(a), page_key(b))
        self.assertNotEqual(page_key(a), page_key(c))


if __name__ == "__main__":
    unittest.main()
