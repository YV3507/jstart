#!/usr/bin/env python3
# tests/utils/test_message_dedup.py
"""
测试消息去重状态模块
"""

import pytest
from cachetools import TTLCache

from utils.state import message_dedup


@pytest.fixture(autouse=True)
def reset_dedup():
    """每个测试前重置去重状态"""
    message_dedup.reset()
    yield


class TestMessageDedup:
    def test_initial_state(self):
        assert message_dedup.processed_message_ids is None
        assert message_dedup.active_handlers == 0

    def test_handlers_lock_is_asyncio_lock(self):
        import asyncio
        assert isinstance(message_dedup.handlers_lock, asyncio.Lock)

    def test_set_processed_message_ids(self):
        cache = TTLCache(maxsize=100, ttl=60)
        message_dedup.processed_message_ids = cache
        message_dedup.processed_message_ids["msg_1"] = True
        assert "msg_1" in message_dedup.processed_message_ids

    def test_active_handlers_count(self):
        message_dedup.active_handlers = 5
        assert message_dedup.active_handlers == 5

    def test_reset_without_cache(self):
        sizes = message_dedup.reset()
        assert sizes == {"processed_message_ids": 0, "active_handlers": 0}

    def test_reset_with_cache(self):
        message_dedup.processed_message_ids = TTLCache(maxsize=100, ttl=60)
        message_dedup.processed_message_ids["msg_1"] = True
        message_dedup.processed_message_ids["msg_2"] = True
        message_dedup.active_handlers = 2
        sizes = message_dedup.reset()
        assert sizes["processed_message_ids"] == 2
        assert sizes["active_handlers"] == 2
        assert message_dedup.processed_message_ids is None
        assert message_dedup.active_handlers == 0
