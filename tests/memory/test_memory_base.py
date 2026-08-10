#!/usr/bin/env python3
# tests/memory/test_memory_base.py
"""
测试记忆后端抽象层共享函数

覆盖：
  - generate_summary()          : LLM 文本摘要
  - generate_narrative_summary(): 叙事摘要生成
  - rewrite_query()             : FTS 查询改写
"""

import sys
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from base.service_registry import Services, registry
from core.config_view import MemoryServiceConfig

_BASE_CFG_KWARGS: dict[str, Any] = {
    "enable_long_term_memory": True,
    "file_memory_query_rewrite_enable": True,
    "file_memory_query_rewrite_variants": 3,
    "file_memory_query_rewrite_prompt": "改写查询：{query}，生成{n}个变体",
    "file_memory_query_rewrite_model": "gpt-3.5-turbo",
    "file_memory_query_rewrite_temperature": 0.3,
    "file_memory_query_rewrite_max_tokens": 100,
    "memory_summary_prompt": "请总结以下对话：\n{conversation}",
    "memory_summary_model": "gpt-3.5-turbo",
    "memory_summary_temperature": 0.5,
    "memory_narrative_summary_enable": True,
    "memory_narrative_summary_prompt": "总消息数：{total}，会话数：{conversations}，用户：{users}，样例：{samples}，人格：{persona}",
}

_MOCK_CFG = MemoryServiceConfig(**_BASE_CFG_KWARGS)

_MOCK_CFG_NARRATIVE_DISABLED_KWARGS: dict[str, Any] = dict(_BASE_CFG_KWARGS)  # type: ignore[arg-type]
_MOCK_CFG_NARRATIVE_DISABLED_KWARGS["memory_narrative_summary_enable"] = False  # type: ignore[index]
_MOCK_CFG_NARRATIVE_DISABLED = MemoryServiceConfig(**_MOCK_CFG_NARRATIVE_DISABLED_KWARGS)  # type: ignore[arg-type]

# ── 辅助函数 ────────────────────────────────────────────────

def _register_mock_llm(response: str):
    """向全局 registry 注册一个返回固定响应的 mock LLM 服务"""
    mock_llm = AsyncMock()
    mock_llm.call = AsyncMock(return_value=response)
    registry.register(Services.LLM, mock_llm)
    return mock_llm


# ════════════════════════════════════════════════════════════
# generate_summary 测试
# ════════════════════════════════════════════════════════════

class TestGenerateSummary(unittest.IsolatedAsyncioTestCase):
    """测试 LLM 文本摘要生成"""

    def setUp(self):
        self._mock_llm = _register_mock_llm("这是一个摘要内容。")

    def tearDown(self):
        registry._services.pop(Services.LLM, None)

    async def test_generate_summary_returns_content(self):
        from memory.summary_utils import generate_summary
        result = await generate_summary(["消息1", "消息2", "消息3"], _MOCK_CFG)
        self.assertEqual(result, "这是一个摘要内容。")
        self._mock_llm.call.assert_called_once()

    async def test_generate_summary_empty_texts_returns_empty(self):
        from memory.summary_utils import generate_summary
        result = await generate_summary([], _MOCK_CFG)
        self.assertEqual(result, "")

    async def test_generate_summary_passes_correct_prompt(self):
        from memory.summary_utils import generate_summary
        texts = ["你好世界", "今天天气不错"]
        await generate_summary(texts, _MOCK_CFG)
        call_kwargs = self._mock_llm.call.call_args[1]
        expected_prompt = _MOCK_CFG.memory_summary_prompt.format(
            conversation="\n".join(texts)
        )
        self.assertEqual(call_kwargs["messages"][0]["content"], expected_prompt)
        self.assertEqual(call_kwargs["model"], _MOCK_CFG.memory_summary_model)
        self.assertEqual(call_kwargs["temperature"], _MOCK_CFG.memory_summary_temperature)

    async def test_generate_summary_llm_error_returns_empty(self):
        from memory.summary_utils import generate_summary
        Services.require_llm().call.side_effect = Exception("API error")  # type: ignore[assignment]
        result = await generate_summary(["测试"], _MOCK_CFG)
        self.assertEqual(result, "")

    async def test_generate_summary_strips_whitespace(self):
        from memory.summary_utils import generate_summary
        Services.require_llm().call.return_value = "  带空格的摘要  \n"  # type: ignore[assignment]
        result = await generate_summary(["测试"], _MOCK_CFG)
        self.assertEqual(result, "带空格的摘要")


# ════════════════════════════════════════════════════════════
# generate_narrative_summary 测试
# ════════════════════════════════════════════════════════════

class TestGenerateNarrativeSummary(unittest.IsolatedAsyncioTestCase):
    """测试叙事摘要生成"""

    def setUp(self):
        self._mock_llm = _register_mock_llm("这是小叽的叙事记忆摘要。")

    def tearDown(self):
        registry._services.pop(Services.LLM, None)

    async def test_narrative_summary_enabled_returns_content(self):
        from memory.summary_utils import generate_narrative_summary
        result = await generate_narrative_summary(
            total=100, conversations=5, users="用户A(50条), 用户B(30条)",
            samples="[user] 你好\n[assistant] 你好呀",
            persona="友善的助手", cfg=_MOCK_CFG,
        )
        self.assertEqual(result, "这是小叽的叙事记忆摘要。")
        self._mock_llm.call.assert_called_once()

    async def test_narrative_summary_disabled_returns_empty(self):
        from memory.summary_utils import generate_narrative_summary
        result = await generate_narrative_summary(
            total=100, conversations=5, users="用户A",
            samples="测试", cfg=_MOCK_CFG_NARRATIVE_DISABLED,
        )
        self.assertEqual(result, "")
        self._mock_llm.call.assert_not_called()

    async def test_narrative_summary_passes_correct_params(self):
        from memory.summary_utils import generate_narrative_summary
        total = 50
        conversations = 3
        users = "用户X"
        samples = "[user] 你好"
        persona = "测试助手"
        await generate_narrative_summary(
            total=total, conversations=conversations, users=users,
            samples=samples, persona=persona, cfg=_MOCK_CFG,
        )
        call_kwargs = self._mock_llm.call.call_args[1]
        expected_prompt = _MOCK_CFG.memory_narrative_summary_prompt.format(
            total=total, conversations=conversations, users=users,
            samples=samples, persona=persona,
        )
        self.assertEqual(call_kwargs["messages"][0]["content"], expected_prompt)
        self.assertEqual(call_kwargs["temperature"], 0.5)

    async def test_narrative_summary_default_persona(self):
        from memory.summary_utils import generate_narrative_summary
        await generate_narrative_summary(
            total=10, conversations=1, users="用户A",
            samples="测试", cfg=_MOCK_CFG,
        )
        call_kwargs = self._mock_llm.call.call_args[1]
        prompt = call_kwargs["messages"][0]["content"]
        self.assertIn("(未提供角色设定)", prompt)

    async def test_narrative_summary_rate_limit_returns_empty(self):
        from memory.summary_utils import generate_narrative_summary
        from utils.infra.errors import RateLimitExceeded
        Services.require_llm().call.side_effect = RateLimitExceeded("限流")  # type: ignore[assignment]
        result = await generate_narrative_summary(
            total=10, conversations=1, users="用户A",
            samples="测试", cfg=_MOCK_CFG,
        )
        self.assertEqual(result, "")

    async def test_narrative_summary_llm_error_returns_empty(self):
        from memory.summary_utils import generate_narrative_summary
        Services.require_llm().call.side_effect = Exception("API error")  # type: ignore[assignment]
        result = await generate_narrative_summary(
            total=10, conversations=1, users="用户A",
            samples="测试", cfg=_MOCK_CFG,
        )
        self.assertEqual(result, "")


# ════════════════════════════════════════════════════════════
# rewrite_query 测试
# ════════════════════════════════════════════════════════════

class TestRewriteQuery(unittest.IsolatedAsyncioTestCase):
    """测试 FTS 查询改写"""

    def setUp(self):
        self._mock_llm = _register_mock_llm("改写版本A\n改写版本B\n改写版本C")

    def tearDown(self):
        registry._services.pop(Services.LLM, None)

    async def test_rewrite_query_returns_variants(self):
        from memory.summary_utils import rewrite_query
        result = await rewrite_query("原始查询", _MOCK_CFG)
        self.assertIn("原始查询", result)
        self.assertIn("改写版本A", result)
        self.assertIn("改写版本B", result)
        self.assertGreater(len(result), 1)

    async def test_rewrite_query_empty_returns_original(self):
        from memory.summary_utils import rewrite_query
        result = await rewrite_query("", _MOCK_CFG)
        self.assertEqual(result, [""])

    async def test_rewrite_query_whitespace_returns_original(self):
        from memory.summary_utils import rewrite_query
        result = await rewrite_query("   ", _MOCK_CFG)
        self.assertEqual(result, ["   "])

    async def test_rewrite_query_no_duplicates(self):
        from memory.summary_utils import rewrite_query
        mock_llm = Services.require_llm()
        mock_llm.call.return_value = "查询\n查询\n重复\n重复"  # type: ignore[assignment]
        result = await rewrite_query("查询", _MOCK_CFG)
        self.assertLessEqual(len(result), 3)

    async def test_rewrite_query_passes_correct_prompt(self):
        from memory.summary_utils import rewrite_query
        query = "测试查询"
        await rewrite_query(query, _MOCK_CFG)
        call_kwargs = self._mock_llm.call.call_args[1]
        expected_prompt = _MOCK_CFG.file_memory_query_rewrite_prompt.format(
            n=_MOCK_CFG.file_memory_query_rewrite_variants, query=query,
        )
        self.assertEqual(call_kwargs["messages"][0]["content"], expected_prompt)
        self.assertEqual(call_kwargs["model"], _MOCK_CFG.file_memory_query_rewrite_model)

    async def test_rewrite_query_rate_limit_returns_original(self):
        from memory.summary_utils import rewrite_query
        from utils.infra.errors import RateLimitExceeded
        Services.require_llm().call.side_effect = RateLimitExceeded("限流")  # type: ignore[assignment]
        result = await rewrite_query("测试查询", _MOCK_CFG)
        self.assertEqual(result, ["测试查询"])

    async def test_rewrite_query_llm_error_returns_original(self):
        from memory.summary_utils import rewrite_query
        Services.require_llm().call.side_effect = Exception("API error")  # type: ignore[assignment]
        result = await rewrite_query("测试查询", _MOCK_CFG)
        self.assertEqual(result, ["测试查询"])

    async def test_rewrite_query_default_prompt(self):
        from memory.summary_utils import rewrite_query
        cfg_no_prompt_kwargs = dict(_BASE_CFG_KWARGS)  # type: ignore[arg-type]
        cfg_no_prompt_kwargs["file_memory_query_rewrite_prompt"] = None  # type: ignore[index]
        cfg_no_prompt = MemoryServiceConfig(**cfg_no_prompt_kwargs)  # type: ignore[arg-type]
        Services.require_llm().call.return_value = "变体一\n变体二"  # type: ignore[assignment]
        result = await rewrite_query("测试查询", cfg_no_prompt)
        self.assertIn("测试查询", result)
        self.assertIn("变体一", result)


if __name__ == "__main__":
    unittest.main()
