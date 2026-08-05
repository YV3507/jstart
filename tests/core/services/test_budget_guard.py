#!/usr/bin/env python3
# tests/core/test_budget_guard.py
"""Budget Guard 测试（llm.py _apply_budget_guard）"""

import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# 确保 core.services.llm 被加载，@patch('core.services.llm.AsyncOpenAI') 依赖它
from core.config_view import LLMServiceConfig

# 用于构造 OpenAIService 实例的基础配置（保证 httpx.AsyncClient 参数为实际值）
_BASE_CFG = LLMServiceConfig(
    llm_api_key="test-key",
    llm_http_max_connections=10,
    llm_http_max_keepalive_connections=5,
    llm_http_keepalive_expiry=30,
)


class TestBudgetGuard(unittest.TestCase):
    """_apply_budget_guard 上下文预算保护测试"""

    def setUp(self):
        self.cfg_patcher = patch("core.services.llm.AsyncOpenAI")
        self.mock_async_openai = self.cfg_patcher.start()
        self.addCleanup(self.cfg_patcher.stop)

        from core.services.llm import OpenAIService
        self.service = OpenAIService(cfg=_BASE_CFG)

        # 覆盖 _get_cfg 以返回可控的 mock 配置（含 context_window_size）
        self.mock_cfg = MagicMock()
        self.mock_cfg.context_window_size = 8000
        self.mock_cfg.agent_tool_model = "gpt-4o-mini"
        self.service._get_cfg = MagicMock(return_value=self.mock_cfg)

        self.messages = [{"role": "user", "content": "hello"}]

    def test_budget_guard_no_context_window(self):
        """无上下文窗口配置时跳过"""
        self.mock_cfg.context_window_size = 0
        kwargs = {"max_tokens": 2000}
        result = self.service._apply_budget_guard(self.messages, kwargs)
        self.assertEqual(result["max_tokens"], 2000)

    def test_budget_guard_under_budget(self):
        """预算充足时不裁剪 max_tokens"""
        kwargs = {"max_tokens": 2000}
        with patch("core.services.llm.estimate_messages_tokens", return_value=100):
            result = self.service._apply_budget_guard(self.messages, kwargs)
        self.assertEqual(result["max_tokens"], 2000)

    def test_budget_guard_crop_max_tokens(self):
        """超过预算时裁剪 max_tokens"""
        kwargs = {"max_tokens": 2000}
        # remaining = 8000 - 7000 = 1000, max_allowed = max(300, 256) = 300
        with patch("core.services.llm.estimate_messages_tokens", return_value=7000):
            result = self.service._apply_budget_guard(self.messages, kwargs)
        self.assertEqual(result["max_tokens"], 300)

    def test_budget_guard_minimum_floor(self):
        """max_tokens 不低于 256 下限"""
        kwargs = {"max_tokens": 2000}
        # remaining = 8000 - 7900 = 100, max_allowed = max(30, 256) = 256
        with patch("core.services.llm.estimate_messages_tokens", return_value=7900):
            result = self.service._apply_budget_guard(self.messages, kwargs)
        self.assertEqual(result["max_tokens"], 256)

    @patch("core.services.llm.logger")
    def test_budget_guard_low_budget_warning(self, mock_logger):
        """剩余低于 10% 时记录警告"""
        kwargs = {"max_tokens": 2000}
        # remaining = 8000 - 7500 = 500, 500 < 800(10%) → warning
        with patch("core.services.llm.estimate_messages_tokens", return_value=7500):
            self.service._apply_budget_guard(self.messages, kwargs)
        mock_logger.warning.assert_called_once()
        self.assertIn("Budget Guard", mock_logger.warning.call_args[0][0])

    def test_budget_guard_zero_max_tokens(self):
        """max_tokens 为 0 时不做裁剪"""
        kwargs = {"max_tokens": 0}
        with patch("core.services.llm.estimate_messages_tokens", return_value=5000):
            result = self.service._apply_budget_guard(self.messages, kwargs)
        self.assertEqual(result["max_tokens"], 0)

    def test_budget_guard_negative_remaining(self):
        """已超预算时的兜底处理"""
        kwargs = {"max_tokens": 2000}
        # remaining = 8000 - 10000 = -2000, max_allowed = max(-600, 256) = 256
        with patch("core.services.llm.estimate_messages_tokens", return_value=10000):
            result = self.service._apply_budget_guard(self.messages, kwargs)
        self.assertEqual(result["max_tokens"], 256)


if __name__ == "__main__":
    unittest.main()
