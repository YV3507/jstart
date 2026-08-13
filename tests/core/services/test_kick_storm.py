# tests/core/services/test_kick_storm.py
"""群踢人风暴检测测试"""
import itertools
import unittest
from unittest.mock import patch

from core.services import kick_storm


class TestKickStorm(unittest.TestCase):

    def setUp(self):
        kick_storm.reset()
        self.times = iter([
            1000.0, 1001.0, 1002.0, 1003.0, 1004.0,
            1005.0, 1006.0, 1007.0, 1008.0, 1009.0,
        ])

    def _clock(self):
        return next(self.times)

    def test_below_threshold_no_alert(self):
        kick_storm.KICK_STORM_THRESHOLD = 10
        with patch("core.services.kick_storm.time.time", side_effect=self._clock), \
             patch("core.services.kick_storm.logger") as mock_logger:
            for _ in range(5):
                kick_storm.record_kick(100)
            mock_logger.warning.assert_not_called()

    def test_reaching_threshold_alerts_once(self):
        kick_storm.KICK_STORM_THRESHOLD = 10
        clock_values = [1000.0] * 14  # 10 次触发 + 4 次冷却期内
        with patch("core.services.kick_storm.time.time", side_effect=iter(clock_values)), \
             patch("core.services.kick_storm.logger") as mock_logger:
            for _ in range(10):
                kick_storm.record_kick(100)
            mock_logger.warning.assert_called_once()
            # 冷却期内继续踢人不再告警
            kick_storm.record_kick(100)
            kick_storm.record_kick(100)
            mock_logger.warning.assert_called_once()

    def test_alert_after_cooldown(self):
        kick_storm.KICK_STORM_THRESHOLD = 10
        kick_storm.KICK_STORM_COOLDOWN = 600.0
        clock_values = [1000.0] * 10 + [1600.0] * 10
        with patch("core.services.kick_storm.time.time", side_effect=iter(clock_values)), \
             patch("core.services.kick_storm.logger") as mock_logger:
            for _ in range(10):
                kick_storm.record_kick(100)  # t=1000，触发首次告警
            for _ in range(10):
                kick_storm.record_kick(100)  # t=1600，冷却已过，再次告警
            self.assertEqual(mock_logger.warning.call_count, 2)

    def test_old_events_pruned_outside_window(self):
        kick_storm.KICK_STORM_THRESHOLD = 10
        kick_storm.KICK_STORM_WINDOW = 60.0
        # 9 条在窗口外（t=0），2 条在窗口内（t=100）
        clock_values = [0.0] * 9 + [100.0] * 2 + [120.0] * 9
        with patch("core.services.kick_storm.time.time", side_effect=iter(clock_values)), \
             patch("core.services.kick_storm.logger") as mock_logger:
            for _ in range(11):
                kick_storm.record_kick(100)  # 前 9 条 t=0，后 2 条 t=100
            # 此刻窗口内 2 条，不告警
            mock_logger.warning.assert_not_called()
            for _ in range(9):
                kick_storm.record_kick(100)  # t=120，窗口内累计 11 条
            mock_logger.warning.assert_called_once()

    def test_groups_counted_independently(self):
        kick_storm.KICK_STORM_THRESHOLD = 10
        clock_values = [1000.0] * 15  # 10 次群A + 5 次群B
        with patch("core.services.kick_storm.time.time", side_effect=iter(clock_values)), \
             patch("core.services.kick_storm.logger") as mock_logger:
            for _ in range(10):
                kick_storm.record_kick(100)  # 群 A 触发风暴
            for _ in range(5):
                kick_storm.record_kick(200)  # 群 B 独立计数，不告警
            mock_logger.warning.assert_called_once()

    def test_first_alert_not_blocked_by_cooldown_before_startup_window(self):
        """进程启动初期（now < cooldown）首次风暴告警不应被冷却逻辑吞掉。"""
        kick_storm.KICK_STORM_THRESHOLD = 10
        kick_storm.KICK_STORM_COOLDOWN = 600.0
        clock_values = [100.0] * 10  # 进程启动仅 100s，远小于冷却期
        with patch("core.services.kick_storm.time.time", side_effect=iter(clock_values)), \
             patch("core.services.kick_storm.logger") as mock_logger:
            for _ in range(10):
                kick_storm.record_kick(100)
            mock_logger.warning.assert_called_once()

    def test_reset_clears_state(self):
        kick_storm.KICK_STORM_THRESHOLD = 10
        # 注意：patch kick_storm.time.time 实际替换的是全局 time 模块的 time 属性，
        # 真实 logging 记录日志时也会调用 time.time()；因此必须同时 patch logger
        # 并用无限时钟，避免 side_effect 被日志路径消耗而 StopIteration。
        with patch("core.services.kick_storm.time.time", side_effect=itertools.count(1000.0)), \
             patch("core.services.kick_storm.logger"):
            for _ in range(10):
                kick_storm.record_kick(100)
        kick_storm.reset()
        self.assertEqual(kick_storm._kick_event_times, {})
        self.assertEqual(kick_storm._kick_alerted_at, {})


if __name__ == "__main__":
    unittest.main()
