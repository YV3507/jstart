#!/usr/bin/env python3
# tests/core/test_agent_compaction.py
"""Agent 压缩与资源管理测试"""

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.config_view import AgentServiceConfig

_MOCK_COMPACTION_CFG = AgentServiceConfig(
    context_window_size=10000,
    auto_compact_pct=80,
    water_level_yellow_ratio=0.6,
    compaction_keep_msgs=10,
    compaction_backoff_limit=5,
    compression_summary_model="gpt-4o-mini",
    compression_summary_temperature=0.3,
    default_max_result_chars=500,
    cumulative_offload_threshold=50000,
    agent_tool_model="gpt-4o-mini",
)

class TestWaterLevel(unittest.TestCase):

    def setUp(self):
        from core.services.agent_compaction import AgentCompactionMixin
        self.mixin = AgentCompactionMixin.__new__(AgentCompactionMixin)
        self.mixin.last_prompt_tokens = 0
        self.mixin._get_cfg = lambda: _MOCK_COMPACTION_CFG  # type: ignore[attr-defined]

        # 清理 compaction 状态
        from utils.state import compaction
        compaction.reset()

    def test_green_water_level(self):
        self.mixin.last_prompt_tokens = 500
        level, score = self.mixin._calc_water_level(_MOCK_COMPACTION_CFG)
        self.assertEqual(level, "green")
        self.assertAlmostEqual(score, 0.05)

    def test_yellow_water_level(self):
        self.mixin.last_prompt_tokens = 6500
        level, score = self.mixin._calc_water_level(_MOCK_COMPACTION_CFG)
        self.assertEqual(level, "yellow")
        self.assertAlmostEqual(score, 0.65)

    def test_red_water_level(self):
        self.mixin.last_prompt_tokens = 9000
        level, score = self.mixin._calc_water_level(_MOCK_COMPACTION_CFG)
        self.assertEqual(level, "red")
        self.assertAlmostEqual(score, 0.9)

    def test_zero_window_returns_green(self):
        cfg = AgentServiceConfig(context_window_size=0)
        self.mixin.last_prompt_tokens = 99999
        level, score = self.mixin._calc_water_level(cfg)
        self.assertEqual(level, "green")
        self.assertEqual(score, 0.0)


class TestSyncMessages(unittest.TestCase):

    def setUp(self):
        from core.services.agent_compaction import AgentCompactionMixin

        class _TestHost(AgentCompactionMixin):
            def __init__(self2):  # type: ignore[no-self-argument]
                self2.last_prompt_tokens = 0
                self2._cfg = _MOCK_COMPACTION_CFG
            def _get_cfg(self2):  # type: ignore[no-self-argument]
                return self2._cfg

        self.host = _TestHost()

    def test_ordered_properly(self):
        messages = [
            {"role": "system", "content": "sys1"},
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi"},
        ]
        result = self.host._sync_messages(messages, "conv_test")
        self.assertEqual(result[0]["role"], "system")
        self.assertEqual(result[0]["content"], "sys1")
        self.assertEqual(result[-1]["content"], "hi")

    def test_empty_messages(self):
        result = self.host._sync_messages([], "conv_test")
        self.assertEqual(result, [])

    def test_multiple_system_msgs_first(self):
        messages = [
            {"role": "user", "content": "a"},
            {"role": "system", "content": "sys1"},
            {"role": "assistant", "content": "b"},
            {"role": "system", "content": "sys2"},
        ]
        result = self.host._sync_messages(messages, "conv_test")
        roles = [m["role"] for m in result]
        self.assertEqual(roles[:2], ["system", "system"])


class TestFindRecyclablePairs(unittest.TestCase):

    def setUp(self):
        from core.services.agent_compaction import AgentCompactionMixin

        class _TestHost(AgentCompactionMixin):
            def __init__(self2):  # type: ignore[no-self-argument]
                self2.last_prompt_tokens = 0
                self2._cfg = _MOCK_COMPACTION_CFG
            def _get_cfg(self2):  # type: ignore[no-self-argument]
                return self2._cfg

        self.host = _TestHost()

    def test_finds_single_pair(self):
        messages = [
            {"role": "user", "content": "search for x"},
            {"role": "assistant", "tool_calls": [{"id": "call_1", "function": {"name": "search"}}]},
            {"role": "tool", "content": "result", "tool_call_id": "call_1"},
            {"role": "assistant", "content": "final answer"},
        ]
        pairs = self.host._find_recyclable_pairs(messages)
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0]["indices"], [1, 2])

    def test_no_tool_calls_returns_empty(self):
        messages = [
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi"},
        ]
        pairs = self.host._find_recyclable_pairs(messages)
        self.assertEqual(pairs, [])

    def test_orphan_tool_call_ignored(self):
        """assistant 有 tool_calls 但无后续 tool 消息，应被跳过"""
        messages = [
            {"role": "assistant", "tool_calls": [{"id": "call_1", "function": {"name": "search"}}]},
            # no corresponding tool message follows
            {"role": "assistant", "content": "done"},
        ]
        pairs = self.host._find_recyclable_pairs(messages)
        self.assertEqual(len(pairs), 0)

    def test_stateful_tool_result_exempt(self):
        """状态性工具结果（_adjust_effort）所在对不可回收"""
        messages = [
            {"role": "assistant", "tool_calls": [{"id": "call_1", "function": {"name": "adjust_effort"}}]},
            {"role": "tool", "content": "effort 已调整为: high", "tool_call_id": "call_1"},
            {"role": "assistant", "content": "好的"},
        ]
        pairs = self.host._find_recyclable_pairs(messages)
        self.assertEqual(pairs, [])

    def test_plugin_meta_pair_exempt(self):
        """带 _plugin_meta 标记的助手消息所在对不可回收"""
        messages = [
            {"role": "assistant", "_plugin_meta": {"name": "x"}, "tool_calls": [{"id": "call_1"}]},
            {"role": "tool", "content": "result", "tool_call_id": "call_1"},
            {"role": "assistant", "content": "好的"},
        ]
        pairs = self.host._find_recyclable_pairs(messages)
        self.assertEqual(pairs, [])

    def test_stateful_pair_skipped_but_other_pair_found(self):
        """状态性对跳过时不影响后续普通对的回收"""
        messages = [
            {"role": "assistant", "tool_calls": [{"id": "eff_1", "function": {"name": "adjust_effort"}}]},
            {"role": "tool", "content": "effort 已调整为: high", "tool_call_id": "eff_1"},
            {"role": "assistant", "tool_calls": [{"id": "call_2", "function": {"name": "search"}}]},
            {"role": "tool", "content": "result", "tool_call_id": "call_2"},
            {"role": "assistant", "content": "done"},
        ]
        pairs = self.host._find_recyclable_pairs(messages)
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0]["indices"], [2, 3])


class TestSanitizeMessages(unittest.TestCase):

    def setUp(self):
        from core.services.agent_compaction import AgentCompactionMixin
        self.mixin = AgentCompactionMixin

    def test_orphan_tool_converted(self):
        messages = [
            {"role": "user", "content": "hi"},
            {"role": "tool", "content": "large result", "tool_call_id": "call_orphan"},
        ]
        result = self.mixin._sanitize_messages(messages)
        self.assertEqual(result[1]["role"], "assistant")
        self.assertIn("工具结果摘要", result[1]["content"])

    def test_valid_tool_pair_preserved(self):
        messages = [
            {"role": "assistant", "tool_calls": [{"id": "call_1"}]},
            {"role": "tool", "content": "result", "tool_call_id": "call_1"},
        ]
        result = self.mixin._sanitize_messages(messages)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[1]["role"], "tool")

    def test_tool_call_id_with_object_format(self):
        """支持 tool_calls 中元素为对象的格式"""
        class _ToolCall:
            def __init__(self, id_val):
                self.id = id_val

        messages = [
            {"role": "assistant", "tool_calls": [_ToolCall("call_1")]},
            {"role": "tool", "content": "result", "tool_call_id": "call_1"},
        ]
        result = self.mixin._sanitize_messages(messages)
        self.assertEqual(len(result), 2)

    def test_empty_input(self):
        result = self.mixin._sanitize_messages([])
        self.assertEqual(result, [])


class TestBuildInlinePreview(unittest.TestCase):

    def setUp(self):
        from core.services.agent_compaction import AgentCompactionMixin

        class _TestHost(AgentCompactionMixin):
            def __init__(self2):  # type: ignore[no-self-argument]
                self2.last_prompt_tokens = 0
                self2._cfg = _MOCK_COMPACTION_CFG
            def _get_cfg(self2):  # type: ignore[no-self-argument]
                return self2._cfg

        self.host = _TestHost()

    def test_short_content_returned_as_is(self):
        result = self.host._build_inline_preview("short", max_chars=500)
        self.assertEqual(result, "short")

    def test_long_content_truncated(self):
        long_text = "A" * 1000
        result = self.host._build_inline_preview(long_text, max_chars=100)
        self.assertEqual(len(result), 100 + len("\n... (已截断 900 字符)"))
        self.assertIn("已截断", result)

    def test_default_max_chars_used(self):
        long_text = "A" * 5000
        result = self.host._build_inline_preview(long_text)
        self.assertIn("已截断", result)


class TestBuildToolPairSummary(unittest.TestCase):

    def setUp(self):
        from core.services.agent_compaction import AgentCompactionMixin

        class _TestHost(AgentCompactionMixin):
            def __init__(self2):  # type: ignore[no-self-argument]
                self2.last_prompt_tokens = 0
                self2._cfg = _MOCK_COMPACTION_CFG
            def _get_cfg(self2):  # type: ignore[no-self-argument]
                return self2._cfg

        self.host = _TestHost()

    def test_single_pair(self):
        pairs = [{
            "indices": [1, 2],
            "assistant": {"tool_calls": [{"function": {"name": "web_search"}}]},
            "tools": [{"content": "搜索结果"}],
        }]
        result = self.host._build_tool_pair_summary(pairs)
        self.assertIn("web_search", result)
        self.assertIn("搜索结果", result)

    def test_tool_call_as_object(self):
        """兼容 tool_calls 中元素为对象的格式"""
        class _Fn:
            name = "search_tool"

        class _ToolCall:
            function = _Fn()

        pairs = [{
            "indices": [1, 2],
            "assistant": {"tool_calls": [_ToolCall()]},
            "tools": [{"content": "data"}],
        }]
        result = self.host._build_tool_pair_summary(pairs)
        self.assertIn("search_tool", result)

    def test_multiple_pairs(self):
        pairs = [
            {"indices": [1], "assistant": {"tool_calls": [{"function": {"name": "search"}}]}, "tools": [{"content": "r1"}]},
            {"indices": [3], "assistant": {"tool_calls": [{"function": {"name": "wiki"}}]}, "tools": [{"content": "r2"}]},
        ]
        result = self.host._build_tool_pair_summary(pairs)
        self.assertIn("[1]", result)
        self.assertIn("[2]", result)

    def test_empty_pair_list(self):
        result = self.host._build_tool_pair_summary([])
        self.assertEqual(result, "")


class TestSanitizeMessagesEdgeCases(unittest.TestCase):

    def setUp(self):
        from core.services.agent_compaction import AgentCompactionMixin
        self.mixin_cls = AgentCompactionMixin

    def test_consecutive_tool_calls(self):
        """多个连续 tool_call→tool 对"""
        messages = [
            {"role": "assistant", "tool_calls": [{"id": "c1"}]},
            {"role": "tool", "content": "r1", "tool_call_id": "c1"},
            {"role": "assistant", "tool_calls": [{"id": "c2"}]},
            {"role": "tool", "content": "r2", "tool_call_id": "c2"},
            {"role": "assistant", "content": "final"},
        ]
        result = self.mixin_cls._sanitize_messages(messages)
        self.assertEqual(len(result), 5)
        self.assertEqual(result[0]["role"], "assistant")
        self.assertEqual(result[-1]["role"], "assistant")

    def test_mixed_valid_and_orphan_tools(self):
        messages = [
            {"role": "assistant", "tool_calls": [{"id": "c1"}]},
            {"role": "tool", "content": "r1", "tool_call_id": "c1"},
            {"role": "tool", "content": "orphan", "tool_call_id": "c_ghost"},
        ]
        result = self.mixin_cls._sanitize_messages(messages)
        self.assertEqual(result[2]["role"], "assistant")


class TestBuildCompressPrompt(unittest.TestCase):

    def setUp(self):
        from core.services.agent_compaction import AgentCompactionMixin

        class _TestHost(AgentCompactionMixin):
            def __init__(self2):  # type: ignore[no-self-argument]
                self2.last_prompt_tokens = 0
                self2._cfg = _MOCK_COMPACTION_CFG
            def _get_cfg(self2):  # type: ignore[no-self-argument]
                return self2._cfg

        self.host = _TestHost()

    def test_without_existing_summary(self):
        prompt = self.host._build_compress_prompt([], [
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "world"},
        ])
        self.assertIn("【待压缩消息】", prompt)
        self.assertIn("hello", prompt)
        self.assertIn("world", prompt)

    def test_with_existing_summary(self):
        existing = [{"role": "assistant", "content": "previous summary"}]
        prompt = self.host._build_compress_prompt(existing, [
            {"role": "user", "content": "new msg"},
        ])
        self.assertIn("【已有压缩摘要】", prompt)
        self.assertIn("previous summary", prompt)

    def test_tool_call_in_content(self):
        prompt = self.host._build_compress_prompt([], [
            {"role": "user", "content": ""},
            {"role": "assistant", "tool_calls": [{"function": {"name": "search"}}]},
        ])
        self.assertIn("[调用工具: search]", prompt)


if __name__ == "__main__":
    unittest.main()
