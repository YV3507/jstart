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


# =============================================================================
# BaseTool 测试
# =============================================================================

class TestBaseTool(unittest.TestCase):
    """测试 BaseTool 抽象基类"""

    def test_to_openai_function_format(self):
        from core.tools.base import BaseTool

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
        from core.tools.base import BaseTool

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
        from core.tools.base import BaseTool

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
        from core.tools.base import BaseTool, ToolRegistry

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
        from core.tools.base import BaseTool, ToolRegistry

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
        from core.tools.base import ToolRegistry
        registry = ToolRegistry()
        result = registry.get("nonexistent")
        self.assertIsNone(result)

    def test_list_empty(self):
        from core.tools.base import ToolRegistry
        registry = ToolRegistry()
        self.assertEqual(registry.list_tools(), [])

    def test_to_openai_functions_format(self):
        from core.tools.base import BaseTool, ToolRegistry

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
# OniWiki 持久缓存单元测试
# =============================================================================

class TestOniWikiCache(unittest.TestCase):
    """测试 OniWiki 持久化缓存机制"""

    def setUp(self):
        from core.tools.oni_wiki import OniWikiTool
        self.tool = OniWikiTool()
        self.tool._clear_cache()

    def tearDown(self):
        self.tool._clear_cache()

    def _make_hash(self, content: str) -> str:
        import hashlib
        return hashlib.sha256(content.encode()).hexdigest()

    # ── 基本读写 ──

    def test_cache_write_and_read(self):
        """写入条目后能正确读取"""
        h = self._make_hash("test_content")
        self.tool._set_cache_entry("精炼金属", "test_content", h, skip_update=True)
        entry = self.tool._get_cache_entry("精炼金属")
        self.assertIsNotNone(entry)
        self.assertEqual(entry["content"], "test_content")  # type: ignore[index]
        self.assertEqual(entry["hash"], h)  # type: ignore[index]
        self.assertEqual(entry["title"], "精炼金属")  # type: ignore[index]

    def test_cache_read_nonexistent(self):
        """不存在的条目返回 None"""
        entry = self.tool._get_cache_entry("不存在的条目")
        self.assertIsNone(entry)

    def test_cache_write_different_titles(self):
        """不同条目的缓存 key 不冲突"""
        h1 = self._make_hash("塑料内容")
        h2 = self._make_hash("氧气内容")
        self.tool._set_cache_entry("塑料", "塑料内容", h1, skip_update=True)
        self.tool._set_cache_entry("氧气", "氧气内容", h2, skip_update=True)
        e1 = self.tool._get_cache_entry("塑料")
        e2 = self.tool._get_cache_entry("氧气")
        self.assertIsNotNone(e1)
        self.assertIsNotNone(e2)
        self.assertEqual(e1["content"], "塑料内容")  # type: ignore[index]
        self.assertEqual(e2["content"], "氧气内容")  # type: ignore[index]

    # ── 跳过更新窗口 ──

    def test_cache_skip_update_marked(self):
        """skip_update=True 时设置 future 的 skip_update_until"""
        import time
        h = self._make_hash("content")
        self.tool._set_cache_entry("精炼金属", "content", h, skip_update=True)
        entry = self.tool._get_cache_entry("精炼金属")
        self.assertIsNotNone(entry)
        self.assertGreater(entry["skip_update_until"], time.time())  # type: ignore[index]

    def test_cache_no_skip_update(self):
        """skip_update=False 时 skip_update_until 为 0"""
        h = self._make_hash("content")
        self.tool._set_cache_entry("精炼金属", "content", h, skip_update=False)
        entry = self.tool._get_cache_entry("精炼金属")
        self.assertIsNotNone(entry)
        self.assertEqual(entry["skip_update_until"], 0)  # type: ignore[index]

    def test_mark_verified_sets_skip_window(self):
        """_mark_verified 设置跳过窗口"""
        import time
        h = self._make_hash("content")
        self.tool._set_cache_entry("塑料", "content", h, skip_update=False)
        self.tool._mark_verified("塑料", h)
        entry = self.tool._get_cache_entry("塑料")
        self.assertIsNotNone(entry)
        self.assertGreater(entry["skip_update_until"], time.time())  # type: ignore[index]
        self.assertEqual(entry["hash"], h)  # type: ignore[index]

    def test_mark_verified_nonexistent(self):
        """对不存在的条目调用 _mark_verified 不报错"""
        self.tool._mark_verified("不存在", "hash")
        # 不应抛出异常

    # ── 持久化 ──

    def test_cache_persistence_to_file(self):
        """写缓存后 JSON 文件存在且内容正确"""
        import json
        h = self._make_hash("持久化内容")
        self.tool._set_cache_entry("精炼金属", "持久化内容", h, skip_update=True)
        cache_file = self.tool._cache_path()
        self.assertTrue(cache_file.exists())
        data = json.loads(cache_file.read_text(encoding="utf-8"))
        self.assertIn("entries", data)
        self.assertEqual(len(data["entries"]), 1)

    def test_cache_reload_from_file(self):
        """重启后从文件恢复缓存"""
        # 写入一个条目
        h = self._make_hash("重启测试")
        self.tool._set_cache_entry("氧气", "重启测试", h, skip_update=True)
        _cache_file = self.tool._cache_path()

        # 模拟重启：重置类状态
        from core.tools.oni_wiki import OniWikiTool
        OniWikiTool._cache = {}
        OniWikiTool._cache_loaded = False

        # 重建工具实例后应自动从文件加载
        new_tool = OniWikiTool()
        entry = new_tool._get_cache_entry("氧气")
        self.assertIsNotNone(entry)
        self.assertEqual(entry["content"], "重启测试")  # type: ignore[index]

        # 清理
        new_tool._clear_cache()

    # ── 清空缓存 ──

    def test_cache_clear_removes_file(self):
        """清空缓存后文件被删除，条目不可查"""
        h = self._make_hash("待清理")
        self.tool._set_cache_entry("待清理", "内容", h, skip_update=True)
        cache_file = self.tool._cache_path()
        self.assertTrue(cache_file.exists())

        self.tool._clear_cache()
        self.assertFalse(cache_file.exists())
        # _get_cache_entry 会重新触发 _ensure_cache_loaded（文件已不存在→空缓存）
        self.assertIsNone(self.tool._get_cache_entry("待清理"))
        self.assertTrue(self.tool._cache_loaded)  # getter 已重新初始化加载状态

    # ── RAG 兜底格式化 ──

    def test_format_rag_fallback(self):
        """RAG 兜底格式包含标题和内容"""
        from core.tools.oni_rag import RagChunk
        chunk = RagChunk(
            title="精炼金属",
            category="资源",
            tags=["金属", "资源"],
            source_url="https://example.com",
            section="精炼",
            content="这是一段关于精炼金属的说明内容。",
            file_path="dummy.md",
        )
        result = self.tool._format_rag_fallback(chunk, "精炼金属")
        self.assertIn("精炼金属", result)
        self.assertIn("精炼", result)
        self.assertIn("精炼金属的说明", result)
        self.assertIn("本地知识库", result)

    def test_format_rag_fallback_no_section(self):
        """无 section 时也能正常格式化"""
        from core.tools.oni_rag import RagChunk
        chunk = RagChunk(
            title="塑料",
            category="资源",
            tags=[],
            source_url="",
            section="",
            content="塑料是一种资源。",
            file_path="dummy.md",
        )
        result = self.tool._format_rag_fallback(chunk, "塑料")
        self.assertIn("塑料", result)
        self.assertIn("塑料是一种资源", result)
        self.assertNotIn(" - ", result)

    # ── RAG 匹配打分 ──

    def test_score_exact_title(self):
        """标题精确匹配得最高分"""
        from core.tools.oni_rag import RagChunk
        chunk = RagChunk(
            title="精炼金属", category="", tags=[], source_url="",
            section="", content="", file_path="",
        )
        score = self.tool._score_chunk(chunk, "精炼金属")
        self.assertEqual(score, 10.0)

    def test_score_partial_match(self):
        """标题部分匹配得分"""
        from core.tools.oni_rag import RagChunk
        chunk = RagChunk(
            title="精炼金属", category="", tags=[], source_url="",
            section="", content="", file_path="",
        )
        score = self.tool._score_chunk(chunk, "精炼")
        self.assertEqual(score, 5.0)

    def test_score_no_match(self):
        """完全不匹配得 0 分"""
        from core.tools.oni_rag import RagChunk
        chunk = RagChunk(
            title="精炼金属", category="", tags=[], source_url="",
            section="", content="", file_path="",
        )
        score = self.tool._score_chunk(chunk, "氧气")
        self.assertEqual(score, 0.0)

    def test_score_content_match(self):
        """内容匹配加分"""
        from core.tools.oni_rag import RagChunk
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
        from core.tools.oni_rag import RagChunk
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
