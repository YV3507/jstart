#!/usr/bin/env python3
# tests/utils/test_conversation_store.py
"""
测试会话上下文存储测试
"""

import pytest
import pytest_asyncio

from utils.state import conversation_store


@pytest_asyncio.fixture(autouse=True)
async def reset_store():
    """每个测试前清理上下文"""
    await conversation_store.clear()
    yield


class TestConversationStore:
    def test_get_context_returns_dict(self):
        ctx = conversation_store.get_context()
        assert isinstance(ctx, dict)
        assert len(ctx) == 0

    def test_store_and_retrieve(self):
        ctx = conversation_store.get_context()
        ctx["conv_123"] = {"messages": ["hello"], "last_time": 1000.0}
        assert conversation_store.get_context()["conv_123"]["messages"] == ["hello"]

    def test_get_lock_is_asyncio_lock(self):
        lock = conversation_store.get_lock()
        import asyncio
        assert isinstance(lock, asyncio.Lock)

    @pytest.mark.asyncio
    async def test_clear_returns_count(self):
        ctx = conversation_store.get_context()
        ctx["conv_1"] = {}
        ctx["conv_2"] = {}
        count = await conversation_store.clear()
        assert count == 2
        assert len(conversation_store.get_context()) == 0

    def test_get_lock_singleton(self):
        lock1 = conversation_store.get_lock()
        lock2 = conversation_store.get_lock()
        assert lock1 is lock2

    def test_get_context_singleton(self):
        ctx1 = conversation_store.get_context()
        ctx2 = conversation_store.get_context()
        assert ctx1 is ctx2
