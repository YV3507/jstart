#!/usr/bin/env python3
# tests/utils/test_cache_cleaners.py
"""
测试缓存清理器注册表测试
"""

import pytest

from utils.state import cache_cleaners


@pytest.fixture(autouse=True)
def reset_cleaners():
    """每个测试前重置清理器列表"""
    cache_cleaners.reset()
    yield


class TestCacheCleaners:
    def test_register_and_get(self):
        def cleaner_a():
            pass
        def cleaner_b():
            pass
        cache_cleaners.register(cleaner_a)
        cache_cleaners.register(cleaner_b)
        cleaners = cache_cleaners.get_cleaners()
        assert cleaner_a in cleaners
        assert cleaner_b in cleaners
        assert len(cleaners) == 2

    def test_register_duplicate_no_op(self):
        def cleaner():
            pass
        cache_cleaners.register(cleaner)
        cache_cleaners.register(cleaner)
        assert len(cache_cleaners.get_cleaners()) == 1

    def test_clear_all_executes_cleaners(self):
        called = []

        def cleaner_a():
            called.append("a")

        def cleaner_b():
            called.append("b")

        cache_cleaners.register(cleaner_a)
        cache_cleaners.register(cleaner_b)
        count = cache_cleaners.clear_all()
        assert count == 2
        assert called == ["a", "b"]

    def test_clear_all_handles_exception(self):
        """单个清理器抛异常不应影响其他"""
        called = []

        def cleaner_ok():
            called.append("ok")

        def cleaner_fail():
            raise ValueError("fail")

        cache_cleaners.register(cleaner_ok)
        cache_cleaners.register(cleaner_fail)
        count = cache_cleaners.clear_all()
        assert count == 2
        assert "ok" in called

    def test_reset_returns_previous_count(self):
        def cleaner():
            pass
        cache_cleaners.register(cleaner)
        count = cache_cleaners.reset()
        assert count == 1
        assert len(cache_cleaners.get_cleaners()) == 0

    def test_empty_cleaners(self):
        assert len(cache_cleaners.get_cleaners()) == 0
        assert cache_cleaners.clear_all() == 0
        assert cache_cleaners.reset() == 0
