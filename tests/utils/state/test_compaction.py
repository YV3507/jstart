#!/usr/bin/env python3
# tests/utils/test_compaction.py
"""
测试上下文压缩追踪测试
"""

import pytest

from utils.state import compaction


@pytest.fixture(autouse=True)
def reset_compaction():
    """每个测试前重置压缩状态"""
    compaction.reset()
    yield


class TestCompaction:
    def test_initial_state(self):
        assert compaction.get_backoff_count() == 0
        assert compaction.get_latest() is None
        assert compaction.get_history() == []

    def test_record_entry(self):
        entry = compaction.CompactionHistoryEntry(
            kind="session_compress",
            tokens_before=1000,
            tokens_after=500,
            token_saved=500,
            item_count=10,
        )
        compaction.record(entry)
        assert compaction.get_backoff_count() == 1
        latest = compaction.get_latest()
        assert latest is not None
        assert latest.kind == "session_compress"
        assert latest.token_saved == 500

    def test_backoff_count_increments(self):
        for _i in range(5):
            compaction.record(compaction.CompactionHistoryEntry())
        assert compaction.get_backoff_count() == 5

    def test_reset_backoff(self):
        compaction.record(compaction.CompactionHistoryEntry())
        compaction.record(compaction.CompactionHistoryEntry())
        assert compaction.get_backoff_count() == 2
        compaction.reset_backoff()
        assert compaction.get_backoff_count() == 0

    def test_history_limit(self):
        for i in range(150):
            compaction.record(compaction.CompactionHistoryEntry(
                timestamp_ms=i * 1000,
                kind="session_compress",
                tokens_before=i * 100,
                tokens_after=i * 50,
                token_saved=i * 50,
                item_count=i,
            ))
        assert len(compaction.get_history()) == 100

    def test_reset_returns_count(self):
        for _i in range(3):
            compaction.record(compaction.CompactionHistoryEntry())
        count = compaction.reset()
        assert count == 3
        assert compaction.get_history() == []
        assert compaction.get_backoff_count() == 0

    def test_get_latest_none_when_empty(self):
        assert compaction.get_latest() is None

    def test_get_lock_is_asyncio_lock(self):
        import asyncio
        lock = compaction.get_lock()
        assert isinstance(lock, asyncio.Lock)

    def test_compaction_history_entry_defaults(self):
        entry = compaction.CompactionHistoryEntry()
        assert entry.timestamp_ms == 0
        assert entry.kind == "session_compress"
        assert entry.tokens_before == 0
        assert entry.tokens_after == 0
        assert entry.token_saved == 0
        assert entry.item_count == 0
