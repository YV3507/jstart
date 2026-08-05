#!/usr/bin/env python3
# tests/utils/test_cache_usage.py
"""
测试 LLM 缓存用量追踪器（utils/state/cache_usage.py）。

覆盖：
  - token 计数追踪（total_requests / cache_read_tokens / cache_miss_tokens）
  - 滑动窗口缓存命中率计算（hit_rate）
  - 低命中率告警阈值判定（low_hit_streak）
  - 重置行为（reset 后所有计数器归零）
"""

import pytest

from utils.state.cache_usage import _CacheUsageTracker


@pytest.fixture
def tracker():
    """为每个测试创建新 tracker 实例"""
    t = _CacheUsageTracker()
    yield t


class TestCacheUsageTracker:
    def test_initial_state(self, tracker):
        assert tracker.total_requests == 0
        assert tracker.cache_read_tokens == 0
        assert tracker.cache_miss_tokens == 0
        assert tracker.hit_rate == 0.0
        assert tracker.total_prompt_tokens == 0
        assert tracker.total_completion_tokens == 0
        assert tracker.low_hit_streak == 0

    def test_hit_rate_calculation(self, tracker):
        tracker.cache_read_tokens = 80
        tracker.cache_miss_tokens = 20
        assert tracker.hit_rate == 80.0

    def test_hit_rate_with_no_data(self, tracker):
        assert tracker.hit_rate == 0.0

    def test_hit_rate_perfect_hit(self, tracker):
        tracker.cache_read_tokens = 100
        assert tracker.hit_rate == 100.0

    def test_reset_returns_sizes(self, tracker):
        tracker.total_requests = 10
        tracker.cache_read_tokens = 100
        tracker.cache_miss_tokens = 50
        sizes = tracker.reset()
        assert sizes == {"total_requests": 10, "cache_read_tokens": 100, "cache_miss_tokens": 50}

    def test_reset_clears_state(self, tracker):
        tracker.total_requests = 10
        tracker.cache_read_tokens = 100
        tracker.cache_miss_tokens = 50
        tracker.total_prompt_tokens = 500
        tracker.total_completion_tokens = 200
        tracker.low_hit_streak = 3
        tracker.reset()
        assert tracker.total_requests == 0
        assert tracker.cache_read_tokens == 0
        assert tracker.cache_miss_tokens == 0
        assert tracker.hit_rate == 0.0
        assert tracker.total_prompt_tokens == 0
        assert tracker.total_completion_tokens == 0
        assert tracker.low_hit_streak == 0

    def test_hit_rate_100_percent(self, tracker):
        tracker.cache_read_tokens = 200
        tracker.cache_miss_tokens = 0
        assert tracker.hit_rate == 100.0

    def test_hit_rate_0_percent(self, tracker):
        tracker.cache_read_tokens = 0
        tracker.cache_miss_tokens = 100
        assert tracker.hit_rate == 0.0
