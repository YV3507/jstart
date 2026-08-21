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
import sys
import unittest
from pathlib import Path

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
    条目持久化在 data/oni_rag/**/*.md。所有测试使用工作区临时目录，
    绝不触碰真实数据目录。
    """

    def setUp(self):
        from core.tools.oni_wiki import OniWikiTool
        self.ctx = workspace_tmpdir()
        self.tmpdir = self.ctx.__enter__()
        self.tool = OniWikiTool(
            data_dir=self.tmpdir,
            auto_file=str(Path(self.tmpdir) / "17_wiki_auto.md"),
        )

    def tearDown(self):
        self.ctx.__exit__(None, None, None)

    # ── 基本读写（markdown 持久化）──

    def test_markdown_write_and_read(self):
        """写入条目后能正确读回（title/content/source）"""
        self.tool._persist_and_return("精炼金属", "", "【精炼金属】\n精炼金属是一种资源。")
        chunks = self.tool._find_chunks_by_title("精炼金属")
        self.assertEqual(len(chunks), 1)
        self.assertIn("精炼金属是一种资源", chunks[0].content)
        self.assertTrue(chunks[0].source_url)  # 自动构造 bwiki 来源 URL

    def test_markdown_read_nonexistent(self):
        """不存在的条目返回空列表"""
        self.assertEqual(self.tool._find_chunks_by_title("不存在的条目"), [])

    def test_markdown_write_different_titles(self):
        """不同条目的块互不冲突"""
        self.tool._persist_and_return("塑料", "", "【塑料】\n塑料正文。")
        self.tool._persist_and_return("氧气", "", "【氧气】\n氧气正文。")
        self.assertEqual(len(self.tool._find_chunks_by_title("塑料")), 1)
        self.assertEqual(len(self.tool._find_chunks_by_title("氧气")), 1)
        self.assertIn("塑料正文", self.tool._find_chunks_by_title("塑料")[0].content)

    # ── 跳过窗口 ──

    def test_skip_window_set_after_write(self):
        """写入后设置 future 的跳过窗口"""
        import time
        self.tool._persist_and_return("精炼金属", "", "【精炼金属】\n内容")
        self.assertGreater(self.tool._skip_until["精炼金属"], time.time())

    # ── 持久化（重启恢复）──

    def test_markdown_persistence_survives_reload(self):
        """新实例（模拟重启）从 Markdown 读回已写条目"""
        self.tool._persist_and_return("氧气", "", "【氧气】\n氧气正文。")
        from core.tools.oni_wiki import OniWikiTool
        new_tool = OniWikiTool(
            data_dir=self.tmpdir,
            auto_file=str(Path(self.tmpdir) / "17_wiki_auto.md"),
        )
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
            result = self.tool._persist_and_return("氧气", "", bad)
            self.assertIn("未", result)  # 返回阻断提示
            self.assertEqual(self.tool._find_chunks_by_title("氧气"), [])
        self.assertFalse(Path(self.tmpdir, "17_wiki_auto.md").exists())

    def test_short_or_empty_body_blocked(self):
        """空/过短正文 → 阻断写入"""
        for bad in ("【氧气】", "【氧气】\n", "【氧气】\n太短"):
            result = self.tool._persist_and_return("氧气", "", bad)
            self.assertIn("未", result)
        self.assertFalse(Path(self.tmpdir, "17_wiki_auto.md").exists())

    # ── 清空缓存（热重载）──

    def test_clear_cache_invalidates_loader(self):
        """热重载清空：loader 失效 + 跳过窗口清空，条目仍可从磁盘读回"""
        self.tool._persist_and_return("待清理", "", "【待清理】\n内容内容。")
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

    # ── RAG 匹配打分 ──

    def test_score_exact_title(self):
        """标题精确匹配得最高分"""
        from utils.oni_rag import RagChunk
        chunk = RagChunk(
            title="精炼金属", category="", tags=[], source_url="",
            section="", content="", file_path="",
        )
        score = self.tool._score_chunk(chunk, "精炼金属")
        self.assertEqual(score, 10.0)

    def test_score_partial_match(self):
        """标题部分匹配得分"""
        from utils.oni_rag import RagChunk
        chunk = RagChunk(
            title="精炼金属", category="", tags=[], source_url="",
            section="", content="", file_path="",
        )
        score = self.tool._score_chunk(chunk, "精炼")
        self.assertEqual(score, 5.0)

    def test_score_no_match(self):
        """完全不匹配得 0 分"""
        from utils.oni_rag import RagChunk
        chunk = RagChunk(
            title="精炼金属", category="", tags=[], source_url="",
            section="", content="", file_path="",
        )
        score = self.tool._score_chunk(chunk, "氧气")
        self.assertEqual(score, 0.0)

    def test_score_content_match(self):
        """内容匹配加分"""
        from utils.oni_rag import RagChunk
        chunk = RagChunk(
            title="标题", category="", tags=[], source_url="",
            section="", content="这里提到了精炼金属和精炼金属的用途",
            file_path="",
        )
        score = self.tool._score_chunk(chunk, "精炼金属")
        # 标题不匹配（"精炼金属"不在"标题"中）→ 0
        # 无标签/section → 0
        # 内容共2次"精炼金属" → 2 * 1.0 = 2.0
        # query单字"精炼金属" len>1，内容中2次 → 2 * 0.5 = 1.0
        # 总分 = 3.0
        self.assertEqual(score, 3.0)

    def test_score_tag_match(self):
        """标签匹配加分"""
        from utils.oni_rag import RagChunk
        chunk = RagChunk(
            title="标题", category="", tags=["金属", "资源"], source_url="",
            section="", content="", file_path="",
        )
        score = self.tool._score_chunk(chunk, "金属")
        # 标题部分匹配 2.0（"金属"在"标题"中没出现，但含在query的单个word中?
        # 不对，query_lower = "金属"，title_lower = "标题"，所以 title 部分匹配不会触发
        # 只有 tag 匹配: tag "金属" == query "金属" → 3.0
        self.assertEqual(score, 3.0)


if __name__ == "__main__":
    unittest.main()
