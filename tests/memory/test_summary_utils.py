#!/usr/bin/env python3
# tests/memory/test_summary_utils.py
"""
记忆摘要工具函数测试
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import ANY, AsyncMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.config_view import MemoryServiceConfig

_MOCK_SUMMARY_CFG = MemoryServiceConfig(
    memory_summary_model="gpt-4o-mini",
    memory_summary_temperature=0.3,
    memory_summary_prompt="请对以下对话进行摘要：\n{conversation}",
    memory_narrative_summary_enable=True,
    memory_narrative_summary_prompt=(
        "总消息数: {total}, 会话数: {conversations}, "
        "用户: {users}\n样例: {samples}\n角色: {persona}"
    ),
    file_memory_query_rewrite_variants=3,
    file_memory_query_rewrite_prompt="将查询改写成{n}个版本:\n{query}",
    file_memory_query_rewrite_model="gpt-4o-mini",
    file_memory_query_rewrite_temperature=0.3,
    file_memory_query_rewrite_max_tokens=200,
)


class TestGenerateSummary(unittest.IsolatedAsyncioTestCase):

    def _mock_llm_service(self, return_value: str):
        mock_llm = AsyncMock()
        mock_llm.call.return_value = return_value
        return mock_llm

    @patch("base.service_registry.Services.require_llm")
    async def test_empty_texts_returns_empty(self, _mock_llm):  # type: ignore[unused-argument]
        from memory.summary_utils import generate_summary
        result = await generate_summary([], cfg=_MOCK_SUMMARY_CFG)
        self.assertEqual(result, "")

    @patch("base.service_registry.Services.require_llm")
    async def test_successful_summary(self, mock_require_llm):
        mock_llm = self._mock_llm_service("这是一个摘要")
        mock_require_llm.return_value = mock_llm

        from memory.summary_utils import generate_summary
        result = await generate_summary(["消息1", "消息2"], cfg=_MOCK_SUMMARY_CFG)
        self.assertEqual(result, "这是一个摘要")
        mock_llm.call.assert_awaited_once()

    @patch("base.service_registry.Services.require_llm")
    async def test_llm_error_returns_empty(self, mock_require_llm):
        mock_llm = AsyncMock()
        mock_llm.call.side_effect = Exception("API error")
        mock_require_llm.return_value = mock_llm

        from memory.summary_utils import generate_summary
        result = await generate_summary(["测试消息"], cfg=_MOCK_SUMMARY_CFG)
        self.assertEqual(result, "")

    @patch("base.service_registry.Services.require_llm")
    async def test_rate_limit_raised(self, mock_require_llm):
        from utils.infra.errors import RateLimitExceeded
        mock_llm = AsyncMock()
        mock_llm.call.side_effect = RateLimitExceeded()
        mock_require_llm.return_value = mock_llm

        from memory.summary_utils import generate_summary
        with self.assertRaises(RateLimitExceeded):
            await generate_summary(["测试"], cfg=_MOCK_SUMMARY_CFG)

    @patch("base.service_registry.Services.require_llm")
    async def test_uses_correct_model_and_params(self, mock_require_llm):
        mock_llm = self._mock_llm_service("摘要")
        mock_require_llm.return_value = mock_llm

        from memory.summary_utils import generate_summary
        await generate_summary(["内容"], cfg=_MOCK_SUMMARY_CFG)
        mock_llm.call.assert_awaited_once_with(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": ANY}],
            temperature=0.3,
            max_tokens=500,
        )


class TestGenerateNarrativeSummary(unittest.IsolatedAsyncioTestCase):

    @patch("base.service_registry.Services.require_llm")
    async def test_disabled_returns_empty(self, _mock_llm):  # type: ignore[unused-argument]
        cfg = MemoryServiceConfig(memory_narrative_summary_enable=False)

        from memory.summary_utils import generate_narrative_summary
        result = await generate_narrative_summary(
            total=100, conversations=5, users="user1", samples="sample",
            cfg=cfg,
        )
        self.assertEqual(result, "")

    @patch("base.service_registry.Services.require_llm")
    async def test_successful_narrative(self, mock_require_llm):
        mock_llm = AsyncMock()
        mock_llm.call.return_value = "叙事摘要内容"
        mock_require_llm.return_value = mock_llm

        from memory.summary_utils import generate_narrative_summary
        result = await generate_narrative_summary(
            total=100, conversations=5, users="user1,user2",
            samples="sample1\nsample2", cfg=_MOCK_SUMMARY_CFG,
        )
        self.assertEqual(result, "叙事摘要内容")
        mock_llm.call.assert_awaited_once()

    @patch("base.service_registry.Services.require_llm")
    async def test_rate_limit_returns_empty(self, mock_require_llm):
        from utils.infra.errors import RateLimitExceeded
        mock_llm = AsyncMock()
        mock_llm.call.side_effect = RateLimitExceeded()
        mock_require_llm.return_value = mock_llm

        from memory.summary_utils import generate_narrative_summary
        result = await generate_narrative_summary(
            total=50, conversations=3, users="user1", samples="s",
            cfg=_MOCK_SUMMARY_CFG,
        )
        self.assertEqual(result, "")

    @patch("base.service_registry.Services.require_llm")
    async def test_persona_default_when_empty(self, mock_require_llm):
        mock_llm = AsyncMock()
        mock_llm.call.return_value = "叙事摘要"
        mock_require_llm.return_value = mock_llm

        from memory.summary_utils import generate_narrative_summary
        await generate_narrative_summary(
            total=10, conversations=2, users="u", samples="s",
            persona="", cfg=_MOCK_SUMMARY_CFG,
        )
        call_kwargs = mock_llm.call.await_args[1]
        prompt = call_kwargs["messages"][0]["content"]
        self.assertIn("未提供角色设定", prompt)


class TestRewriteQuery(unittest.IsolatedAsyncioTestCase):

    @patch("base.service_registry.Services.require_llm")
    async def test_empty_query_returns_original(self, _mock_llm):  # type: ignore[unused-argument]
        from memory.summary_utils import rewrite_query
        result = await rewrite_query("", cfg=_MOCK_SUMMARY_CFG)
        self.assertEqual(result, [""])

    @patch("base.service_registry.Services.require_llm")
    async def test_whitespace_query_returns_original(self, _mock_llm):  # type: ignore[unused-argument]
        from memory.summary_utils import rewrite_query
        result = await rewrite_query("   ", cfg=_MOCK_SUMMARY_CFG)
        self.assertEqual(result, ["   "])

    @patch("base.service_registry.Services.require_llm")
    async def test_successful_rewrite(self, mock_require_llm):
        mock_llm = AsyncMock()
        mock_llm.call.return_value = "如何做番茄炒蛋\n番茄炒蛋的做法"
        mock_require_llm.return_value = mock_llm

        from memory.summary_utils import rewrite_query
        result = await rewrite_query("番茄炒蛋怎么做", cfg=_MOCK_SUMMARY_CFG)
        self.assertIn("番茄炒蛋怎么做", result)  # original preserved
        self.assertIn("如何做番茄炒蛋", result)
        self.assertIn("番茄炒蛋的做法", result)

    @patch("base.service_registry.Services.require_llm")
    async def test_no_duplicates(self, mock_require_llm):
        mock_llm = AsyncMock()
        mock_llm.call.return_value = "番茄炒蛋怎么做\n番茄炒蛋怎么做"
        mock_require_llm.return_value = mock_llm

        from memory.summary_utils import rewrite_query
        result = await rewrite_query("番茄炒蛋怎么做", cfg=_MOCK_SUMMARY_CFG)
        self.assertEqual(len(result), 1)

    @patch("base.service_registry.Services.require_llm")
    async def test_llm_error_falls_back_to_original(self, mock_require_llm):
        mock_llm = AsyncMock()
        mock_llm.call.side_effect = Exception("API error")
        mock_require_llm.return_value = mock_llm

        from memory.summary_utils import rewrite_query
        result = await rewrite_query("测试查询", cfg=_MOCK_SUMMARY_CFG)
        self.assertEqual(result, ["测试查询"])

    @patch("base.service_registry.Services.require_llm")
    async def test_rate_limit_falls_back(self, mock_require_llm):
        from utils.infra.errors import RateLimitExceeded
        mock_llm = AsyncMock()
        mock_llm.call.side_effect = RateLimitExceeded()
        mock_require_llm.return_value = mock_llm

        from memory.summary_utils import rewrite_query
        result = await rewrite_query("测试", cfg=_MOCK_SUMMARY_CFG)
        self.assertEqual(result, ["测试"])


if __name__ == "__main__":
    unittest.main()
