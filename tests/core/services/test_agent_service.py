#!/usr/bin/env python3
# tests/core/test_agent_service.py
"""
测试 Agent 服务核心功能（core/services/agent.py）。

覆盖范围：
  - ToolRegistry 工具注册/获取/列表
  - AgentService 工具启用/禁用过滤
  - 工具执行（execute_tool）
  - Agent 运行循环（run）
  - 并发安全（异步锁、历史提交）

配置依赖：
  通过 AgentServiceConfig 和 ToolConfig 构造器注入，不依赖全局配置。
  Agent OpenAI 客户端通过 @patch('core.services.agent.AsyncOpenAI') 模拟。
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.config_view import AgentServiceConfig

try:
    import bs4  # noqa: F401 — 确保 bs4 可用，agent 依赖的 oni_wiki 工具需要它
    _HAS_BS4 = True
except ImportError:
    _HAS_BS4 = False


_MOCK_AGENT_CFG = AgentServiceConfig(
    agent_max_iterations=5,
    agent_timeout=30,
    agent_tool_timeout=10,
)


class TestToolRegistry(unittest.TestCase):

    def setUp(self):
        from base.tool_base import ToolRegistry
        self.registry = ToolRegistry()

    def test_register_and_get_tool(self):
        from base.tool_base import BaseTool, ToolRegistry

        class SimpleTool(BaseTool):
            name = "test_tool"
            description = "A test tool"
            parameters = {"type": "object", "properties": {}}
            requires_conversation_id = False

            async def execute(self, **kwargs):
                return "done"

        registry = ToolRegistry()
        tool = SimpleTool()
        registry.register(tool)
        self.assertIs(registry.get("test_tool"), tool)

    def test_get_nonexistent_tool_returns_none(self):
        from base.tool_base import ToolRegistry
        registry = ToolRegistry()
        result = registry.get("nonexistent")
        self.assertIsNone(result)

    def test_list_tools(self):
        from base.tool_base import BaseTool, ToolRegistry

        class ToolA(BaseTool):
            name = "tool_a"
            description = "Tool A"
            parameters = {"type": "object", "properties": {}}
            requires_conversation_id = False

            async def execute(self, **kwargs):
                return "a"

        class ToolB(BaseTool):
            name = "tool_b"
            description = "Tool B"
            parameters = {"type": "object", "properties": {}}
            requires_conversation_id = False

            async def execute(self, **kwargs):
                return "b"

        registry = ToolRegistry()
        registry.register(ToolA())
        registry.register(ToolB())
        tools = registry.list_tools()
        self.assertEqual(len(tools), 2)

    def test_to_openai_functions_format(self):
        from base.tool_base import BaseTool, ToolRegistry

        class SearchTool(BaseTool):
            name = "search"
            description = "Search tool"
            parameters = {"type": "object", "properties": {"q": {"type": "string"}}}
            requires_conversation_id = False

            async def execute(self, **kwargs):
                return "result"

        registry = ToolRegistry()
        registry.register(SearchTool())
        functions = registry.to_openai_functions()
        self.assertEqual(len(functions), 1)
        func = functions[0]
        self.assertEqual(func["type"], "function")
        self.assertEqual(func["function"]["name"], "search")


class TestBaseTool(unittest.TestCase):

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


class TestAgentService(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self._patchers = []
        self._mock_registry = MagicMock()
        self._mock_tool = MagicMock()
        self._mock_tool.name = "test_tool"
        self._mock_tool.requires_conversation_id = False
        self._mock_tool.execute = AsyncMock(return_value="工具执行结果")
        self._mock_registry.get.return_value = self._mock_tool

        p = patch("core.services.agent._tool_registry", self._mock_registry)
        p.start()
        self._patchers.append(p)

    def tearDown(self):
        for p in self._patchers:
            p.stop()

    async def test_agent_executes_tool_and_returns_result(self):
        from core.services.agent import AgentService
        service = AgentService(cfg=_MOCK_AGENT_CFG)
        result = await service.execute_tool("test_tool", {"arg": "val"}, "conv_001")
        self.assertEqual(result, "工具执行结果")
        self._mock_tool.execute.assert_awaited_once()

    async def test_agent_execute_tool_not_found(self):
        self._mock_registry.get.return_value = None

        from core.services.agent import AgentService
        service = AgentService(cfg=_MOCK_AGENT_CFG)
        result = await service.execute_tool("nonexistent", {}, "conv_001")
        self.assertIn("未找到", result)

    async def test_execute_tool_exception(self):
        self._mock_tool.execute = AsyncMock(side_effect=ValueError("something broke"))

        from core.services.agent import AgentService
        service = AgentService(cfg=_MOCK_AGENT_CFG)
        result = await service.execute_tool("broken_tool", {}, "conv_001")
        self.assertIn("失败", result)

    async def test_get_tools(self):
        from core.services.agent import AgentService
        service = AgentService(cfg=_MOCK_AGENT_CFG)
        service.get_tools()
        self._mock_registry.to_openai_functions.assert_called_once()


class TestToolImageHelpers(unittest.TestCase):
    """工具返回图片的多模态消息构造。"""

    def test_mime_detection(self):
        from core.services.agent import _image_mime_type

        self.assertEqual(_image_mime_type(b"\x89PNG\r\n\x1a\nrest"), "image/png")
        self.assertEqual(_image_mime_type(b"GIF89a..."), "image/gif")
        self.assertEqual(_image_mime_type(b"RIFF\x00\x00\x00\x00WEBP...."), "image/webp")
        self.assertEqual(_image_mime_type(b"\xff\xd8\xff\xe0"), "image/jpeg")

    def test_build_message_contains_base64_image(self):
        from core.services.agent import _build_tool_image_message

        msg = _build_tool_image_message([b"\x89PNG\r\n\x1a\nfake"])
        self.assertEqual(msg["role"], "user")
        parts = msg["content"]
        self.assertEqual(parts[0]["type"], "text")
        self.assertEqual(parts[1]["type"], "image_url")
        self.assertTrue(parts[1]["image_url"]["url"].startswith("data:image/png;base64,"))

    def test_build_message_limits_count_and_size(self):
        from core.services.agent import (
            _TOOL_IMAGE_MAX_BYTES,
            _TOOL_IMAGE_MAX_COUNT,
            _build_tool_image_message,
        )

        images = [b"a"] * (_TOOL_IMAGE_MAX_COUNT + 2)
        images.append(b"x" * (_TOOL_IMAGE_MAX_BYTES + 1))
        msg = _build_tool_image_message(images)
        image_parts = [p for p in msg["content"] if p["type"] == "image_url"]
        self.assertEqual(len(image_parts), _TOOL_IMAGE_MAX_COUNT)

    def test_emit_outside_collect_is_ignored(self):
        from base.tool_base import emit_tool_image

        emit_tool_image(b"not-collected")  # 不应抛异常


if __name__ == "__main__":
    unittest.main()
