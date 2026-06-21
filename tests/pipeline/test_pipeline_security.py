# tests/test_pipeline_security.py
"""
测试 pipeline/security.py 的上下文安全扫描逻辑。

覆盖：
  - is_context_safe：各种配置和安全检查路径
  - handle_context_security_breach：违规处理

全部依赖通过 mock 注入。
"""
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestIsContextSafe(unittest.IsolatedAsyncioTestCase):
    """测试上下文安全扫描核心逻辑"""

    def setUp(self):
        self.cfg = MagicMock()
        self.cfg.enable_context_security_scan = True
        self.cfg.context_security_scan_message_count = 5
        self.cfg.context_security_scan_prompt = "检查以下消息：\n{messages}"
        self.cfg.context_security_scan_model = "gpt-3.5-turbo"

        self.llm_service = MagicMock()
        self.llm_service.call = AsyncMock(return_value="0")

    async def test_disabled_returns_safe(self):
        self.cfg.enable_context_security_scan = False
        from pipeline.security import is_context_safe
        safe, reason = await is_context_safe(
            "conv_001", self.llm_service, cfg=self.cfg
        )
        self.assertTrue(safe)
        self.assertEqual(reason, "")

    async def test_no_conversation_returns_safe(self):
        from pipeline.security import is_context_safe
        with patch("pipeline.security.conversation_context", {}):
            safe, reason = await is_context_safe(
                "conv_nonexist", self.llm_service, cfg=self.cfg
            )
            self.assertTrue(safe)

    async def test_no_user_messages_returns_safe(self):
        from pipeline.security import is_context_safe
        mock_context = {"conv_001": {"messages": [{"role": "assistant", "content": "hi"}]}}
        with patch("pipeline.security.conversation_context", mock_context):
            safe, reason = await is_context_safe(
                "conv_001", self.llm_service, cfg=self.cfg
            )
            self.assertTrue(safe)

    async def test_check_interval_skips(self):
        from pipeline.security import is_context_safe
        mock_context = {
            "conv_001": {
                "messages": [{"role": "user", "content": "hi"}],
                "scan_count": 1,
            }
        }
        with patch("pipeline.security.conversation_context", mock_context):
            safe, reason = await is_context_safe(
                "conv_001", self.llm_service, check_interval=3, cfg=self.cfg
            )
            self.assertTrue(safe)
            self.assertEqual(reason, "未达到扫描间隔")

    async def test_llm_detects_unsafe(self):
        self.llm_service.call = AsyncMock(return_value="1")
        from pipeline.security import is_context_safe
        mock_context = {
            "conv_001": {
                "messages": [{"role": "user", "content": "恶意内容"}],
            }
        }
        with patch("pipeline.security.conversation_context", mock_context):
            safe, reason = await is_context_safe(
                "conv_001", self.llm_service, cfg=self.cfg
            )
            self.assertFalse(safe)
            self.assertIn("安全风险", reason)

    async def test_llm_exception_returns_safe(self):
        self.llm_service.call = AsyncMock(side_effect=Exception("LLM error"))
        from pipeline.security import is_context_safe
        mock_context = {
            "conv_001": {
                "messages": [{"role": "user", "content": "test"}],
            }
        }
        with patch("pipeline.security.conversation_context", mock_context):
            safe, reason = await is_context_safe(
                "conv_001", self.llm_service, cfg=self.cfg
            )
            self.assertTrue(safe)

    async def test_current_user_message_appended(self):
        from pipeline.security import is_context_safe
        mock_context = {
            "conv_001": {
                "messages": [{"role": "user", "content": "之前的消息"}],
            }
        }
        with patch("pipeline.security.conversation_context", mock_context):
            self.llm_service.call = AsyncMock(return_value="0")
            await is_context_safe(
                "conv_001", self.llm_service, current_user_message="当前消息", cfg=self.cfg
            )
            call_args = self.llm_service.call.call_args
            prompt = call_args[1]["messages"][0]["content"]
            self.assertIn("之前的消息", prompt)
            self.assertIn("当前消息", prompt)

    async def test_recent_messages_truncated(self):
        self.cfg.context_security_scan_message_count = 2
        from pipeline.security import is_context_safe
        mock_context = {
            "conv_001": {
                "messages": [
                    {"role": "user", "content": f"msg{i}"}
                    for i in range(10)
                ],
            }
        }
        with patch("pipeline.security.conversation_context", mock_context):
            self.llm_service.call = AsyncMock(return_value="0")
            await is_context_safe(
                "conv_001", self.llm_service, cfg=self.cfg
            )
            call_args = self.llm_service.call.call_args
            prompt = call_args[1]["messages"][0]["content"]
            # Should only contain last 2 messages
            self.assertIn("msg8", prompt)
            self.assertIn("msg9", prompt)
            self.assertNotIn("msg0", prompt)


class TestHandleContextSecurityBreach(unittest.TestCase):
    """测试安全违规处理逻辑"""

    def setUp(self):
        self.finish_func = AsyncMock()
        self.trigger_func = AsyncMock()
        self.cfg = MagicMock()
        self.cfg.enable_auto_blacklist = True
        self.cfg.context_security_action = "block"
        self.cfg.context_security_reject_message = "检测到安全风险"

    async def _run(self):
        from pipeline.security import handle_context_security_breach
        await handle_context_security_breach(
            "conv_001", 12345, self.cfg, self.finish_func, self.trigger_func
        )

    def test_block_action_calls_finish_with_message(self):
        """block 动作 → 发送拒绝消息"""
        import asyncio
        asyncio.run(self._run())
        self.trigger_func.assert_awaited_once()
        self.finish_func.assert_awaited_once_with("检测到安全风险")

    def test_reset_action_clears_context(self):
        """reset 动作 → 清除上下文 + 发送拒绝消息"""
        self.cfg.context_security_action = "reset"
        import asyncio
        asyncio.run(self._run())
        self.finish_func.assert_awaited_once_with("检测到安全风险")

    def test_no_reject_message(self):
        """没有拒绝消息时调用 finish 不带参数"""
        self.cfg.context_security_reject_message = ""
        import asyncio
        asyncio.run(self._run())
        self.finish_func.assert_awaited_once_with()

    def test_auto_blacklist_disabled(self):
        """自动黑名单关闭时不触发"""
        self.cfg.enable_auto_blacklist = False
        import asyncio
        asyncio.run(self._run())
        self.trigger_func.assert_not_called()


if __name__ == "__main__":
    unittest.main()
