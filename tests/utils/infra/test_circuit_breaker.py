#!/usr/bin/env python3
# tests/utils/test_circuit_breaker.py
"""
测试断路器状态机（utils/infra/circuit_breaker.py）。

覆盖状态转换的完整路径：
  CLOSED → OPEN（连续失败达到阈值）
  OPEN → HALF_OPEN（冷却期后自动尝试）
  HALF_OPEN → CLOSED（探测成功）
  HALF_OPEN → OPEN（探测失败）
  旧失败记录的自动过期（滑动窗口裁剪）

同时测试：
  - 全局断路器注册表（register_cb / get_all_cb_stats）
  - async_call 在熔断时抛出 CircuitBreakerOpenError
"""
import sys
import time
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from utils.infra.circuit_breaker import (
    CircuitBreaker,
    CircuitBreakerOpenError,
    State,
    get_all_cb_stats,
    get_breakers,
    register_cb,
)


class TestCircuitBreakerStateMachine(unittest.TestCase):

    def setUp(self):
        get_breakers().clear()

    def test_initial_state_is_closed(self):
        cb = CircuitBreaker("test")
        self.assertEqual(cb.state, State.CLOSED)
        self.assertFalse(cb.is_open)

    def test_single_failure_does_not_open(self):
        cb = CircuitBreaker("test", threshold=3, window=60.0)
        cb._record_failure()
        self.assertEqual(cb.state, State.CLOSED)

    def test_threshold_reached_opens_circuit(self):
        cb = CircuitBreaker("test", threshold=3, window=60.0)
        cb._record_failure()
        cb._record_failure()
        cb._record_failure()
        self.assertEqual(cb.state, State.OPEN)
        self.assertTrue(cb.is_open)

    def test_open_circuit_rejects_requests(self):
        cb = CircuitBreaker("test", threshold=1, window=60.0)
        cb._record_failure()
        self.assertFalse(cb._try_enter())

    def test_success_in_half_open_closes_circuit(self):
        cb = CircuitBreaker("test", threshold=1, window=60.0, cooldown=0.01)
        cb._record_failure()
        self.assertEqual(cb.state, State.OPEN)
        cb._opened_at = time.time() - 1.0
        self.assertTrue(cb._try_enter())
        self.assertEqual(cb.state, State.HALF_OPEN)
        cb._record_success()
        self.assertEqual(cb.state, State.CLOSED)

    def test_failure_in_half_open_reopens(self):
        cb = CircuitBreaker("test", threshold=1, window=60.0, cooldown=0.01)
        cb._record_failure()
        cb._opened_at = time.time() - 1.0
        cb._try_enter()
        self.assertEqual(cb.state, State.HALF_OPEN)
        cb._record_failure()
        self.assertEqual(cb.state, State.OPEN)

    def test_old_failures_pruned(self):
        cb = CircuitBreaker("test", threshold=2, window=0.1)
        cb._record_failure()
        time.sleep(0.15)
        cb._record_failure()
        self.assertEqual(cb.state, State.CLOSED)
        cb._record_failure()
        self.assertEqual(cb.state, State.OPEN)

    def test_open_circuit_raises_error_via_async_call(self):
        cb = CircuitBreaker("test", threshold=1, window=60.0)
        cb._record_failure()

        async def failing_call():
            return "should not reach"

        with self.assertRaises(CircuitBreakerOpenError):
            import asyncio
            asyncio.run(cb.async_call(lambda: failing_call()))


class TestCircuitBreakerStats(unittest.TestCase):

    def setUp(self):
        get_breakers().clear()

    def test_get_stats_returns_correct_counts(self):
        cb = CircuitBreaker("stats_test", threshold=2, window=60.0)
        cb._record_failure()
        cb._record_failure()
        stats = cb.get_stats()
        self.assertEqual(stats["state"], State.OPEN.value)
        self.assertEqual(stats["total_failures"], 2)
        self.assertEqual(stats["total_successes"], 0)

    def test_success_increments_success_count(self):
        cb = CircuitBreaker("succ_test", threshold=5, window=60.0)
        cb._record_success()
        self.assertEqual(cb.get_stats()["total_successes"], 1)
        self.assertEqual(cb.get_stats()["total_failures"], 0)


class TestCircuitBreakerRegistry(unittest.TestCase):

    def setUp(self):
        get_breakers().clear()

    def test_register_cb(self):
        cb = CircuitBreaker("my_svc")
        register_cb("my_svc", cb)
        self.assertIn("my_svc", get_breakers())
        self.assertIs(get_breakers()["my_svc"], cb)

    def test_register_duplicate_name_overwrites(self):
        cb1 = CircuitBreaker("svc")
        cb2 = CircuitBreaker("svc")
        register_cb("svc", cb1)
        register_cb("svc", cb2)
        self.assertIs(get_breakers()["svc"], cb2)

    def test_get_all_cb_stats(self):
        cb = CircuitBreaker("stats_test", threshold=2, window=60.0)
        register_cb("stats_test", cb)
        cb._record_failure()
        cb._record_failure()
        stats = get_all_cb_stats()
        self.assertIn("stats_test", stats)
        self.assertEqual(stats["stats_test"]["state"], State.OPEN.value)
        self.assertEqual(stats["stats_test"]["total_failures"], 2)


if __name__ == "__main__":
    unittest.main()
