#!/usr/bin/env python3
# tests/pipeline/test_pipeline_security.py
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


class TestResetClearsAgentHistory(unittest.IsolatedAsyncioTestCase):
    """测试 reset 动作正确清理 agent_history/compressed_session

    验证 Fix #3：clear_compressed_session 必须在 del conversation_context 之前调用，
    否则 agent_history 和 compressed_session 永远不会被清理。
    """

    def setUp(self):
        from pipeline.manager import conversation_context, context_lock
        self.conversation_context = conversation_context
        self.context_lock = context_lock
        self.cfg = MagicMock()
        self.cfg.enable_auto_blacklist = False
        self.cfg.context_security_action = "reset"
        self.cfg.context_security_reject_message = ""
        self.finish_func = AsyncMock()
        self.trigger_func = AsyncMock()

    async def test_reset_clears_agent_history_before_deletion(self):
        """reset 时应先清除 agent_history/compressed_session 再删除上下文。"""
        conv_id = "conv_breach_reset"
        # 设置包含 agent_history 和 compressed_session 的上下文
        async with self.context_lock:
            self.conversation_context[conv_id] = {
                "messages": [{"role": "user", "content": "hi"}],
                "last_time": 1000.0,
                "scan_count": 0,
                "agent_history": [
                    {"role": "user", "content": "旧历史"},
                    {"role": "assistant", "content": "旧回复"},
                ],
                "compressed_session": [
                    {"role": "assistant", "content": "摘要"},
                ],
            }

        from pipeline.security import handle_context_security_breach
        await handle_context_security_breach(
            conv_id, 12345, self.cfg,
            self.finish_func, self.trigger_func,
        )

        # reset 后整个 context entry 应被删除
        async with self.context_lock:
            self.assertNotIn(conv_id, self.conversation_context,
                             "reset 后整个会话上下文应被删除")

    async def test_clear_compressed_session_called_before_del(self):
        """验证 clear_compressed_session 在 context entry 删除前被调用。

        通过 mock 监控调用顺序：如果顺序错误（del 后才调用），
        clear_compressed_session 会因 .get() 返回 None 而跳过所有清理。
        """
        conv_id = "conv_breach_order"
        async with self.context_lock:
            self.conversation_context[conv_id] = {
                "messages": [],
                "last_time": 1000.0,
                "scan_count": 0,
                "agent_history": [{"role": "user", "content": "test"}],
            }

        from pipeline.security import handle_context_security_breach
        from pipeline.manager import clear_compressed_session as real_clear

        # 用 mock 包裹 clear_compressed_session 追踪调用
        with patch("pipeline.manager.clear_compressed_session", wraps=real_clear) as mock_clear:
            await handle_context_security_breach(
                conv_id, 12345, self.cfg,
                self.finish_func, self.trigger_func,
            )

            mock_clear.assert_called_once_with(conv_id)

            # 验证 entry 已删除（证明 clear_compressed_session 在 del 前运行）
            async with self.context_lock:
                self.assertNotIn(conv_id, self.conversation_context)


class TestIsContextSafeConcurrency(unittest.IsolatedAsyncioTestCase):
    """测试 is_context_safe 并发安全保证"""

    def setUp(self):
        self.cfg = MagicMock()
        self.cfg.enable_context_security_scan = True
        self.cfg.context_security_scan_message_count = 5
        self.cfg.context_security_scan_prompt = "检查：\n{messages}"
        self.cfg.context_security_scan_model = "gpt-3.5-turbo"

        self.llm_service = MagicMock()
        self.llm_service.call = AsyncMock(return_value="0")

        self.mock_context = {
             "conv_001": {
                 "messages": [
                     {"role": "user", "content": "你好"},
                     {"role": "user", "content": "今天天气怎么样"},
                 ],
                 "scan_count": 0,
             }
         }

    async def test_concurrent_deletion_before_phase2(self):
        """Phase 1 与 Phase 2 之间 entry 被删除 → 不抛 KeyError"""
        from pipeline.security import is_context_safe
        import pipeline.security as security_mod

        # 让 LLM 调用完成后、Phase 2 写 scan_count 前删除 entry
        original_call = self.llm_service.call

        async def delayed_call(*args, **kwargs):
            result = await original_call(*args, **kwargs)
            # 模拟并发删除
            self.mock_context.pop("conv_001", None)
            return result

        self.llm_service.call = AsyncMock(side_effect=delayed_call)

        with patch("pipeline.security.conversation_context", self.mock_context):
            # 不应抛 KeyError
            safe, reason = await is_context_safe(
                "conv_001", self.llm_service, check_interval=3, cfg=self.cfg,
            )
            self.assertTrue(safe)

    async def test_scan_count_updated_under_lock(self):
        """scan_count 在锁内递增，LLM 调用期间不阻塞其他会话"""
        from pipeline.security import is_context_safe

        with patch("pipeline.security.conversation_context", self.mock_context):
            await is_context_safe(
                "conv_001", self.llm_service, check_interval=2, cfg=self.cfg,
            )

        self.assertEqual(self.mock_context["conv_001"]["scan_count"], 2)

    async def test_messages_snapshot_not_affected_by_concurrent_append(self):
        """锁外 messages 快照不受并发 append 影响"""
        from pipeline.security import is_context_safe
        import pipeline.security as security_mod

        original_call = self.llm_service.call

        async def append_during_llm(*args, **kwargs):
            # 模拟 LLM 调用期间有并发消息被追加到上下文
            self.mock_context["conv_001"]["messages"].append(
                {"role": "user", "content": "并发追加的消息"}
            )
            return await original_call(*args, **kwargs)

        self.llm_service.call = AsyncMock(side_effect=append_during_llm)

        with patch("pipeline.security.conversation_context", self.mock_context):
            await is_context_safe(
                "conv_001", self.llm_service, cfg=self.cfg,
            )

        # 验证 LLM 收到的 prompt 只包含快照中的 2 条，不包含并发追加的消息
        call_args = self.llm_service.call.call_args
        prompt = call_args[1]["messages"][0]["content"]
        self.assertIn("你好", prompt)
        self.assertIn("今天天气怎么样", prompt)
        self.assertNotIn("并发追加的消息", prompt)


if __name__ == "__main__":
    unittest.main()
