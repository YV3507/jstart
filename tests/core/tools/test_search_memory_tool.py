#!/usr/bin/env python3
# tests/core/test_search_memory_tool.py
"""
记忆搜索工具测试"""

import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.config_view import ToolConfig

_MOCK_TOOL_CFG = ToolConfig(
    enable_search_memory=True,
    long_term_memory_top_k=5,
    agent_memory_trunc_single=500,
    agent_memory_trunc_total=3000,
)


class TestSearchMemoryToolInit(unittest.TestCase):
    """测试工具初始化和元数据"""

    def setUp(self):
        from core.tools.search_memory import SearchMemoryTool
        self.tool = SearchMemoryTool()

    def test_tool_name(self):
        self.assertEqual(self.tool.name, "search_memory")

    def test_tool_description_not_empty(self):
        self.assertTrue(len(self.tool.description) > 0)

    def test_requires_conversation_id(self):
        self.assertTrue(self.tool.requires_conversation_id)

    def test_has_parameters_schema(self):
        self.assertIn("query", self.tool.parameters["properties"])
        self.assertIn("conversation_id", self.tool.parameters["properties"])
        self.assertIn("required", self.tool.parameters)
        self.assertIn("query", self.tool.parameters["required"])
        self.assertIn("conversation_id", self.tool.parameters["required"])

    def test_has_optional_params(self):
        props = self.tool.parameters["properties"]
        self.assertIn("global_search", props)
        self.assertIn("entity", props)
        self.assertIn("source_type", props)


class TestSearchMemoryToolExecute(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        from core.tools.search_memory import SearchMemoryTool
        self.tool = SearchMemoryTool()

    @patch("base.service_registry.Services.memory")
    @patch("core.tools.search_memory._get_cfg")
    async def test_no_memory_service(self, mock_get_cfg, mock_memory_svc):
        mock_memory_svc.return_value = None
        mock_get_cfg.return_value = _MOCK_TOOL_CFG

        result = await self.tool.execute(query="test", conversation_id="conv_1")
        self.assertIn("记忆服务暂不可用", result)

    @patch("base.service_registry.Services.memory")
    @patch("core.tools.search_memory._get_cfg")
    async def test_no_results_found(self, mock_get_cfg, mock_memory_svc):
        mock_memory = AsyncMock()
        mock_memory.search_adaptive.return_value = []
        mock_memory_svc.return_value = mock_memory
        mock_get_cfg.return_value = _MOCK_TOOL_CFG

        result = await self.tool.execute(query="nonexistent", conversation_id="conv_1")
        self.assertIn("未找到相关记忆", result)

    @patch("base.service_registry.Services.memory")
    @patch("core.tools.search_memory._get_cfg")
    async def test_results_found(self, mock_get_cfg, mock_memory_svc):
        mock_memory = AsyncMock()
        mock_memory.search_adaptive.return_value = [
            "这是第一条相关记忆的内容",
            "这是第二条相关记忆的内容",
        ]
        mock_memory_svc.return_value = mock_memory
        mock_get_cfg.return_value = _MOCK_TOOL_CFG

        result = await self.tool.execute(query="测试", conversation_id="conv_1")
        self.assertIn("相关记忆", result)
        self.assertIn("这是第一条", result)
        self.assertIn("这是第二条", result)

    @patch("base.service_registry.Services.memory")
    @patch("core.tools.search_memory._get_cfg")
    async def test_global_search(self, mock_get_cfg, mock_memory_svc):
        mock_memory = AsyncMock()
        mock_memory.search_adaptive.return_value = ["global result"]
        mock_memory_svc.return_value = mock_memory
        mock_get_cfg.return_value = _MOCK_TOOL_CFG

        await self.tool.execute(
            query="test", conversation_id="conv_1", global_search=True
        )
        mock_memory.search_adaptive.assert_awaited_once()
        call_kwargs = mock_memory.search_adaptive.await_args[0]
        self.assertEqual(call_kwargs[0], "*")  # effective_cid = "*"

    @patch("base.service_registry.Services.memory")
    @patch("core.tools.search_memory._get_cfg")
    async def test_entity_search(self, mock_get_cfg, mock_memory_svc):
        mock_memory = AsyncMock()
        mock_memory.search_adaptive.return_value = []
        mock_memory.search_by_entity = AsyncMock(return_value=["小明 住在 北京"])
        mock_memory_svc.return_value = mock_memory
        mock_get_cfg.return_value = _MOCK_TOOL_CFG

        result = await self.tool.execute(
            query="小明", conversation_id="conv_1", entity="小明"
        )
        mock_memory.search_by_entity.assert_awaited_once()
        self.assertIn("小明 住在 北京", result)

    @patch("base.service_registry.Services.memory")
    @patch("core.tools.search_memory._get_cfg")
    async def test_source_type_filter(self, mock_get_cfg, mock_memory_svc):
        mock_memory = AsyncMock()
        mock_memory.search = AsyncMock(return_value=["filtered result"])
        mock_memory.search_adaptive = AsyncMock(return_value=[])  # fallback
        mock_memory_svc.return_value = mock_memory
        mock_get_cfg.return_value = _MOCK_TOOL_CFG

        await self.tool.execute(
            query="test", conversation_id="conv_1", source_type="summary"
        )
        mock_memory.search.assert_awaited_once()

    @patch("base.service_registry.Services.memory")
    @patch("core.tools.search_memory._get_cfg")
    async def test_execution_error_handling(self, mock_get_cfg, mock_memory_svc):
        mock_memory = AsyncMock()
        mock_memory.search_adaptive.side_effect = Exception("DB error")
        mock_memory_svc.return_value = mock_memory
        mock_get_cfg.return_value = _MOCK_TOOL_CFG

        result = await self.tool.execute(query="test", conversation_id="conv_1")
        self.assertIn("暂时不可用", result)

    @patch("base.service_registry.Services.memory")
    @patch("core.tools.search_memory._get_cfg")
    async def test_result_truncation(self, mock_get_cfg, mock_memory_svc):
        mock_memory = AsyncMock()
        long_result = "A" * 2000
        mock_memory.search_adaptive.return_value = [long_result]
        mock_memory_svc.return_value = mock_memory
        mock_get_cfg.return_value = _MOCK_TOOL_CFG

        result = await self.tool.execute(query="test", conversation_id="conv_1")
        self.assertIn("相关记忆", result)


if __name__ == "__main__":
    unittest.main()
