#!/usr/bin/env python3
# tests/core/test_agent_compaction_ext.py
"""Agent 压缩扩展功能测试（Batch Budget + MicroCompact）"""

import sys
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.config_view import AgentServiceConfig

_MOCK_EXT_CFG = AgentServiceConfig(
    cumulative_offload_threshold=50000,
    context_window_size=10000,
    auto_compact_pct=80,
    water_level_yellow_ratio=0.6,
    compaction_keep_msgs=10,
    compaction_backoff_limit=5,
    compression_summary_model="gpt-4o-mini",
    compression_summary_temperature=0.3,
    default_max_result_chars=500,
    agent_tool_model="gpt-4o-mini",
)


class TestBatchBudget(unittest.IsolatedAsyncioTestCase):
    """_enforce_batch_budget 贪心批次预算控制测试"""

    def setUp(self):
        from core.services.agent_compaction import AgentCompactionMixin
        self.mixin = AgentCompactionMixin.__new__(AgentCompactionMixin)
        self.mixin.last_prompt_tokens = 0
        self.mixin._get_cfg = lambda: _MOCK_EXT_CFG  # type: ignore[attr-defined]
        self.mixin._offload_result = AsyncMock(return_value="[offloaded]")
        self.conversation_id = "test_conv"

    @property
    def _offload_mock(self) -> AsyncMock:
        """基于 pyright 的类型辅助，Mock 属性访问的别名"""
        return self.mixin._offload_result  # type: ignore[return-value]

    async def test_enforce_batch_budget_below_threshold(self):
        """总大小低于阈值不触发卸载"""
        tool_responses = [
            {"content": "small result", "tool_call_id": "call_1"},
            {"content": "another result", "tool_call_id": "call_2"},
        ]
        result = await self.mixin._enforce_batch_budget(
            tool_responses, self.conversation_id, _MOCK_EXT_CFG
        )
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["content"], "small result")
        self._offload_mock.assert_not_called()

    async def test_enforce_batch_budget_greedy_offload(self):
        """超过阈值时贪心卸载最大结果"""
        tool_responses = [
            {"content": "A" * 30000, "tool_call_id": "call_medium"},
            {"content": "A" * 60000, "tool_call_id": "call_large"},
            {"content": "small", "tool_call_id": "call_small"},
        ]
        result = await self.mixin._enforce_batch_budget(
            tool_responses, self.conversation_id, _MOCK_EXT_CFG
        )
        # call_large (60k) 是最大结果，应优先卸载；卸载后总额回到预算内
        self._offload_mock.assert_awaited_once()
        args, _ = self._offload_mock.call_args
        self.assertIn("call_large", args)

    async def test_enforce_batch_budget_already_offloaded(self):
        """已卸载的结果免于重复卸载"""
        tool_responses = [
            {"content": "【工具结果已卸载到本地文件】\n路径: /tmp/result.json", "tool_call_id": "call_offloaded"},
            {"content": "A" * 50000, "tool_call_id": "call_big"},
        ]
        result = await self.mixin._enforce_batch_budget(
            tool_responses, self.conversation_id, _MOCK_EXT_CFG
        )
        self._offload_mock.assert_awaited_once()
        args, _ = self._offload_mock.call_args
        self.assertEqual(args[1], "call_big")

    async def test_enforce_batch_budget_small_result_exempt(self):
        """小于 min_block 的结果豁免"""
        tool_responses = [
            {"content": "A" * 50000, "tool_call_id": "call_big"},
            {"content": "small", "tool_call_id": "call_small"},
        ]
        result = await self.mixin._enforce_batch_budget(
            tool_responses, self.conversation_id, _MOCK_EXT_CFG
        )
        # call_small（5 chars < 4096）被豁免，仅 call_big 被卸载
        self._offload_mock.assert_awaited_once()
        args, _ = self._offload_mock.call_args
        self.assertEqual(args[1], "call_big")

    async def test_enforce_batch_budget_status_tool_exempt(self):
        """状态性工具结果豁免"""
        tool_responses = [
            {"content": "A" * 50000, "tool_call_id": "adjust_effort_1"},
            {"content": "A" * 50000, "tool_call_id": "adjust_effort_2"},
        ]
        result = await self.mixin._enforce_batch_budget(
            tool_responses, self.conversation_id, _MOCK_EXT_CFG
        )
        # 两个结果都是状态性工具，无候选可卸载
        self._offload_mock.assert_not_called()
        self.assertEqual(len(result), 2)

    async def test_enforce_batch_budget_compressed_exempt(self):
        """已压缩的结果豁免"""
        tool_responses = [
            {"content": "A" * 50000, "tool_call_id": "call_raw"},
            {"content": "some <compressed: abc123> text", "tool_call_id": "call_compressed"},
        ]
        result = await self.mixin._enforce_batch_budget(
            tool_responses, self.conversation_id, _MOCK_EXT_CFG
        )
        # call_compressed 包含 "<compressed:" 标记，豁免；仅 call_raw 被卸载
        self._offload_mock.assert_awaited_once()
        args, _ = self._offload_mock.call_args
        self.assertEqual(args[1], "call_raw")


class TestMicroCompact(unittest.TestCase):
    """_micro_compact 消息清理测试"""

    def setUp(self):
        from core.services.agent_compaction import AgentCompactionMixin
        self.mixin = AgentCompactionMixin.__new__(AgentCompactionMixin)
        self.mixin.last_prompt_tokens = 0
        # basedpyright: 动态属性赋值，运行时有效
        self.mixin._get_cfg = lambda: _MOCK_EXT_CFG  # type: ignore[attr-defined]

    def test_micro_compact_all_expired(self):
        """超过 TTL 的旧工具结果被替换为占位符"""
        stale_ts = time.time() - 1000  # 远超 CACHE_TTL_SECONDS=300
        messages = [
            {"role": "assistant", "tool_calls": [{"id": "call_latest", "function": {"name": "search"}}]},
            {"role": "tool", "content": "A" * 500, "tool_call_id": "call_old_1", "_created_at": stale_ts},
            {"role": "tool", "content": "B" * 300, "tool_call_id": "call_old_2", "_created_at": stale_ts},
        ]
        result = self.mixin._micro_compact(messages, "conv_test", _MOCK_EXT_CFG)
        self.assertEqual(len(result), 3)
        for i, msg in enumerate(result):
            if msg.get("role") == "tool":
                self.assertTrue(
                    msg["content"].startswith("[tool_result expired"),
                    f"tool message at index {i} should be expired"
                )

    def test_micro_compact_fresh_result_kept(self):
        """TTL 内的新鲜工具结果不被替换（回归：旧实现无年龄判断，
        刚产生几秒的结果也被当作过期替换，破坏上下文与 prefix cache）"""
        fresh_ts = time.time() - 1  # 1 秒前创建，远在 TTL 内
        messages = [
            {"role": "assistant", "tool_calls": [{"id": "call_old", "function": {"name": "search"}}]},
            {"role": "tool", "content": "A" * 500, "tool_call_id": "call_old", "_created_at": fresh_ts},
            {"role": "assistant", "tool_calls": [{"id": "call_latest", "function": {"name": "wiki"}}]},
            {"role": "tool", "content": "B" * 300, "tool_call_id": "call_latest", "_created_at": fresh_ts},
        ]
        result = self.mixin._micro_compact(messages, "conv_test", _MOCK_EXT_CFG)
        # 两条工具结果都新鲜（且 call_old 也仅在 TTL 内），均不得替换
        self.assertEqual(result[1]["content"], "A" * 500)
        self.assertEqual(result[3]["content"], "B" * 300)

    def test_micro_compact_keep_last_round(self):
        """保留最后一轮 assistant 的 tool result"""
        stale_ts = time.time() - 1000
        messages = [
            {"role": "assistant", "tool_calls": [{"id": "call_old", "function": {"name": "search"}}]},
            {"role": "tool", "content": "old result", "tool_call_id": "call_old", "_created_at": stale_ts},
            {"role": "assistant", "content": "thinking"},
            {"role": "assistant", "tool_calls": [{"id": "call_last", "function": {"name": "wiki"}}]},
            {"role": "tool", "content": "last result", "tool_call_id": "call_last", "_created_at": stale_ts},
        ]
        result = self.mixin._micro_compact(messages, "conv_test", _MOCK_EXT_CFG)
        # call_old（index 1）过期，call_last（index 4）为最后一轮应保留
        self.assertTrue(result[1]["content"].startswith("[tool_result expired"))
        self.assertEqual(result[4]["content"], "last result")

    def test_micro_compact_status_tool_untouched(self):
        """状态性工具结果不被清理"""
        messages = [
            {"role": "assistant", "tool_calls": [{"id": "call_1", "function": {"name": "adjust_effort"}}]},
            {"role": "tool", "content": "status data", "tool_call_id": "adjust_effort_1"},
        ]
        result = self.mixin._micro_compact(messages, "conv_test", _MOCK_EXT_CFG)
        self.assertEqual(result[1]["content"], "status data")

    def test_micro_compact_empty(self):
        """空消息列表不报错"""
        result = self.mixin._micro_compact([], "conv_test", _MOCK_EXT_CFG)
        self.assertEqual(result, [])

    def test_micro_compact_no_expired(self):
        """无过期消息不做清理"""
        messages = [
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "world"},
        ]
        result = self.mixin._micro_compact(messages, "conv_test", _MOCK_EXT_CFG)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["content"], "hello")
        self.assertEqual(result[1]["content"], "world")


if __name__ == "__main__":
    unittest.main()
