#!/usr/bin/env python3
# tests/utils/test_compact_guard.py
"""
测试 Compact Guard 状态机与紧急处理（utils/state/compaction.py 中的新增功能）

覆盖：
  - CompactState 初始状态与转换
  - 紧急事件计数
  - compact_emergency 卸载逻辑
  - 向后兼容性
"""

import pytest

from utils.state import compaction
from utils.state.compaction import (
    COMPACTION_BACKOFF_LIMIT,
    CompactionHistoryEntry,
    CompactState,
)


@pytest.fixture(autouse=True)
def reset_compact():
    """每个测试前重置全部状态"""
    compaction.reset()
    yield


class TestCompactGuard:
    def test_compact_state_normal(self):
        """初始状态为 NORMAL"""
        assert compaction.get_state() == CompactState.NORMAL

    def test_compact_state_backing_off(self):
        """连续失败超过阈值进入 BACKING_OFF"""
        for _i in range(COMPACTION_BACKOFF_LIMIT):
            compaction.record(CompactionHistoryEntry(kind="session_compress"))
        assert compaction.get_state() == CompactState.BACKING_OFF

    def test_compact_state_emergency(self):
        """连续失败持续超过阈值进入 EMERGENCY"""
        for _i in range(COMPACTION_BACKOFF_LIMIT * 2):
            compaction.record(CompactionHistoryEntry(kind="session_compress"))
        assert compaction.get_state() == CompactState.EMERGENCY

    def test_compact_state_transitions(self):
        """状态转换逻辑"""
        assert compaction.get_state() == CompactState.NORMAL

        # NORMAL → BACKING_OFF
        for _i in range(COMPACTION_BACKOFF_LIMIT):
            compaction.record(CompactionHistoryEntry(kind="session_compress"))
        assert compaction.get_state() == CompactState.BACKING_OFF

        # BACKING_OFF → EMERGENCY
        for _i in range(COMPACTION_BACKOFF_LIMIT):
            compaction.record(CompactionHistoryEntry(kind="session_compress"))
        assert compaction.get_state() == CompactState.EMERGENCY

    def test_compact_emergency_empty(self):
        """空消息列表不报错"""
        result = compaction.compact_emergency([], 1000)
        assert result == []

    def test_compact_emergency_offload_largest(self):
        """从最大的 tool result 开始卸载"""
        messages = [
            {"role": "user", "content": "hello"},
            {"role": "tool", "content": "small", "tool_call_id": "t1"},
            {"role": "tool", "content": "x" * 1000, "tool_call_id": "t2"},
            {"role": "tool", "content": "medium", "tool_call_id": "t3"},
            {"role": "assistant", "content": "ok"},
        ]
        result = compaction.compact_emergency(messages, 200)
        # 最大的 tool result（1000 chars）应被 offload
        for msg in result:
            if msg.get("tool_call_id") == "t2":
                assert msg["content"] == "[compact_emergency: offloaded]"
                break
        else:
            pytest.fail("最大的 tool result 未被 offload")

    def test_compact_emergency_reduces_size(self):
        """紧急处理后总大小降低到阈值以下"""
        messages = [
            {"role": "system", "content": "sys"},
            {"role": "tool", "content": "x" * 500, "tool_call_id": "t1"},
            {"role": "tool", "content": "y" * 500, "tool_call_id": "t2"},
            {"role": "tool", "content": "z" * 500, "tool_call_id": "t3"},
        ]
        result = compaction.compact_emergency(messages, 600)
        total_chars = sum(len(str(m.get("content", ""))) for m in result)
        assert total_chars <= 600

    def test_compact_emergency_preserve_untouched(self):
        """非 tool result 不受影响"""
        messages = [
            {"role": "system", "content": "system prompt here"},
            {"role": "user", "content": "user question"},
            {"role": "assistant", "content": "assistant response"},
            {"role": "tool", "content": "x" * 1000, "tool_call_id": "t1"},
        ]
        result = compaction.compact_emergency(messages, 200)
        # system/user/assistant 消息应保持不变
        for msg in result:
            if msg["role"] == "system":
                assert msg["content"] == "system prompt here"
            elif msg["role"] == "user":
                assert msg["content"] == "user question"
            elif msg["role"] == "assistant":
                assert msg["content"] == "assistant response"

    def test_compact_emergency_offload_multiple(self):
        """需要时卸载多个 tool result"""
        messages = [
            {"role": "tool", "content": "x" * 300, "tool_call_id": "t1"},
            {"role": "tool", "content": "y" * 300, "tool_call_id": "t2"},
            {"role": "tool", "content": "z" * 300, "tool_call_id": "t3"},
        ]
        result = compaction.compact_emergency(messages, 400)
        offloaded = sum(
            1 for m in result
            if m["content"] == "[compact_emergency: offloaded]"
        )
        # 300*3=900 > 400, 至少需要卸载 2 个
        assert offloaded >= 2

    def test_compact_emergency_returns_emergency_state(self):
        """紧急处理后状态变为 EMERGENCY"""
        messages = [
            {"role": "tool", "content": "x" * 1000, "tool_call_id": "t1"},
        ]
        compaction.compact_emergency(messages, 200)
        assert compaction.get_state() == CompactState.EMERGENCY

    def test_compact_emergency_increments_count(self):
        """紧急处理后计数递增"""
        count_before = compaction.get_emergency_count()
        messages = [
            {"role": "tool", "content": "x" * 1000, "tool_call_id": "t1"},
        ]
        compaction.compact_emergency(messages, 200)
        assert compaction.get_emergency_count() == count_before + 1

    def test_emergency_count(self):
        """紧急事件计数"""
        assert compaction.get_emergency_count() == 0
        compaction.record_emergency()
        assert compaction.get_emergency_count() == 1
        compaction.record_emergency()
        assert compaction.get_emergency_count() == 2
        compaction.reset()
        assert compaction.get_emergency_count() == 0

    def test_backward_compatibility(self):
        """现有接口不变"""
        # 原有的 record / get_backoff_count / reset_backoff / get_latest / get_history
        compaction.record(CompactionHistoryEntry(kind="session_compress"))
        assert compaction.get_backoff_count() == 1
        assert compaction.get_latest() is not None
        assert len(compaction.get_history()) == 1
        compaction.reset_backoff()
        assert compaction.get_backoff_count() == 0

    def test_state_setter(self):
        """set_state 手动设置状态"""
        compaction.set_state(CompactState.EMERGENCY)
        assert compaction.get_state() == CompactState.EMERGENCY
        compaction.set_state(CompactState.NORMAL)
        assert compaction.get_state() == CompactState.NORMAL
