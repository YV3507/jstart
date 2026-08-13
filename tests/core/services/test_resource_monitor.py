# tests/core/services/test_resource_monitor.py
"""
资源监控（内存/断线告警）测试
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.services.resource_monitor import ResourceMonitor


def _make_monitor(**kwargs) -> tuple[ResourceMonitor, list[float]]:
    """创建使用可推进假时钟的 ResourceMonitor。"""
    clock = [0.0]

    def fake_clock() -> float:
        return clock[0]

    monitor = ResourceMonitor(clock=fake_clock, **kwargs)
    return monitor, clock


class TestMemoryAlert(unittest.TestCase):
    """内存告警：阈值触发 / 去重冷却 / 恢复"""

    def setUp(self):
        self.monitor, self.clock = _make_monitor()

    @patch("core.services.resource_monitor.psutil")
    def test_memory_over_threshold_logs_error(self, mock_psutil):
        mock_psutil.virtual_memory.return_value.percent = 92.0
        mock_psutil.Process.return_value.memory_info.return_value.rss = 2 * 1024 * 1024 * 1024
        with patch("core.services.resource_monitor.logger") as mock_logger:
            self.monitor._check_memory()
            mock_logger.error.assert_called_once()
            self.assertTrue(self.monitor._memory_alerted)

    @patch("core.services.resource_monitor.psutil")
    def test_memory_alert_deduplicated_within_cooldown(self, mock_psutil):
        mock_psutil.virtual_memory.return_value.percent = 92.0
        mock_psutil.Process.return_value.memory_info.return_value.rss = 0
        with patch("core.services.resource_monitor.logger") as mock_logger:
            self.monitor._check_memory()
            # 冷却期内重复检查（时钟未推进）不重复告警
            self.monitor._check_memory()
            self.assertEqual(mock_logger.error.call_count, 1)
            # 冷却期结束后再次检查 → 再次告警
            self.clock[0] += 601.0
            self.monitor._check_memory()
            self.assertEqual(mock_logger.error.call_count, 2)

    @patch("core.services.resource_monitor.psutil")
    def test_memory_recovery_logs_info(self, mock_psutil):
        mock_psutil.virtual_memory.return_value.percent = 92.0
        mock_psutil.Process.return_value.memory_info.return_value.rss = 0
        with patch("core.services.resource_monitor.logger") as mock_logger:
            self.monitor._check_memory()
            # 回落至阈值以下 → 恢复日志 + 重置告警态
            mock_psutil.virtual_memory.return_value.percent = 50.0
            self.monitor._check_memory()
            mock_logger.info.assert_called_once()
            self.assertFalse(self.monitor._memory_alerted)

    @patch("core.services.resource_monitor.psutil")
    def test_memory_skipped_without_psutil(self, mock_psutil):
        """psutil 不可用时静默跳过，不抛异常。"""
        with patch("core.services.resource_monitor.psutil", None):
            self.monitor._check_memory()  # 不应抛异常


class TestDisconnectAlert(unittest.TestCase):
    """断线告警：超时触发 / 重连解除"""

    def setUp(self):
        self.monitor, self.clock = _make_monitor()

    def test_disconnect_under_threshold_no_alert(self):
        self.monitor.register_disconnect("bot1")
        with patch("core.services.resource_monitor.logger") as mock_logger:
            self.monitor._check_disconnects()
            mock_logger.error.assert_not_called()

    def test_disconnect_over_threshold_alerts(self):
        self.monitor.register_disconnect("bot1")
        self.clock[0] += 301.0
        with patch("core.services.resource_monitor.logger") as mock_logger:
            self.monitor._check_disconnects()
            mock_logger.error.assert_called_once()

    def test_disconnect_alert_deduplicated_within_cooldown(self):
        self.monitor.register_disconnect("bot1")
        self.clock[0] += 301.0
        with patch("core.services.resource_monitor.logger") as mock_logger:
            self.monitor._check_disconnects()
            self.monitor._check_disconnects()
            self.assertEqual(mock_logger.error.call_count, 1)
            self.clock[0] += 601.0
            self.monitor._check_disconnects()
            self.assertEqual(mock_logger.error.call_count, 2)

    def test_reconnect_clears_disconnect_state(self):
        self.monitor.register_disconnect("bot1")
        self.clock[0] += 301.0
        with patch("core.services.resource_monitor.logger") as mock_logger:
            self.monitor._check_disconnects()
            self.monitor.clear_disconnect("bot1")
            self.clock[0] += 601.0
            self.monitor._check_disconnects()
            self.assertEqual(mock_logger.error.call_count, 1)  # 重连后不再告警


class TestProcessMemoryAlert(unittest.TestCase):
    """jstart 自身 RSS 异常增长告警"""

    def setUp(self):
        self.monitor, self.clock = _make_monitor(rss_growth_alert_mb=500.0)

    @patch("core.services.resource_monitor.psutil")
    def test_first_check_records_baseline_no_alert(self, mock_psutil):
        mock_psutil.Process.return_value.memory_info.return_value.rss = 300 * 1024 * 1024
        with patch("core.services.resource_monitor.logger") as mock_logger:
            self.monitor._check_process_memory()
            mock_logger.error.assert_not_called()
            self.assertEqual(self.monitor._baseline_rss, 300.0)  # 基线以 MB 记录

    @patch("core.services.resource_monitor.psutil")
    def test_rss_growth_over_threshold_alerts(self, mock_psutil):
        rss = [300 * 1024 * 1024, 900 * 1024 * 1024]  # 基线 300MB → 增长 600MB
        mock_psutil.Process.return_value.memory_info.return_value.rss = 0

        def _side_effect():
            val = rss.pop(0)
            mock_psutil.Process.return_value.memory_info.return_value.rss = val
            return mock_psutil.Process.return_value

        mock_psutil.Process.side_effect = _side_effect
        with patch("core.services.resource_monitor.logger") as mock_logger:
            self.monitor._check_process_memory()  # 记录基线
            self.monitor._check_process_memory()  # 触发增长告警
            mock_logger.error.assert_called_once()

    @patch("core.services.resource_monitor.psutil")
    def test_rss_growth_under_threshold_no_alert(self, mock_psutil):
        rss = [300 * 1024 * 1024, 600 * 1024 * 1024]  # 增长 300MB < 500MB
        mock_psutil.Process.return_value.memory_info.return_value.rss = 0

        def _side_effect():
            val = rss.pop(0)
            mock_psutil.Process.return_value.memory_info.return_value.rss = val
            return mock_psutil.Process.return_value

        mock_psutil.Process.side_effect = _side_effect
        with patch("core.services.resource_monitor.logger") as mock_logger:
            self.monitor._check_process_memory()
            self.monitor._check_process_memory()
            mock_logger.error.assert_not_called()


class TestTopProcesses(unittest.TestCase):
    """Top 进程快照"""

    @patch("core.services.resource_monitor.psutil")
    def test_top_processes_sorted_and_limited(self, mock_psutil):
        p1 = MagicMock()
        p1.info = {"name": "napcat", "pid": 101, "memory_info": MagicMock(rss=2 * 1024 * 1024 * 1024)}
        p2 = MagicMock()
        p2.info = {"name": "python", "pid": 102, "memory_info": MagicMock(rss=300 * 1024 * 1024)}
        p3 = MagicMock()
        p3.info = {"name": "java", "pid": 103, "memory_info": MagicMock(rss=500 * 1024 * 1024)}
        mock_psutil.process_iter.return_value = [p1, p2, p3]

        monitor = ResourceMonitor()
        top = monitor._top_processes(2)
        self.assertEqual([t[0] for t in top], ["napcat", "java"])
        self.assertEqual(top[0][2], 2048.0)  # 2048MB

    @patch("core.services.resource_monitor.psutil")
    def test_top_processes_handles_iter_error(self, mock_psutil):
        mock_psutil.process_iter.side_effect = RuntimeError("denied")
        monitor = ResourceMonitor()
        self.assertEqual(monitor._top_processes(5), [])


class TestCpuAlert(unittest.TestCase):
    """CPU 告警：阈值触发 / 去重冷却 / 恢复"""

    def setUp(self):
        self.monitor, self.clock = _make_monitor()

    @patch("core.services.resource_monitor.psutil")
    def test_cpu_over_threshold_logs_error(self, mock_psutil):
        mock_psutil.cpu_percent.return_value = 99.0
        with patch("core.services.resource_monitor.logger") as mock_logger:
            self.monitor._check_cpu()
            mock_logger.error.assert_called_once()
            self.assertTrue(self.monitor._cpu_alerted)

    @patch("core.services.resource_monitor.psutil")
    def test_cpu_alert_deduplicated_within_cooldown(self, mock_psutil):
        mock_psutil.cpu_percent.return_value = 99.0
        with patch("core.services.resource_monitor.logger") as mock_logger:
            self.monitor._check_cpu()
            self.monitor._check_cpu()
            self.assertEqual(mock_logger.error.call_count, 1)
            self.clock[0] += 601.0
            self.monitor._check_cpu()
            self.assertEqual(mock_logger.error.call_count, 2)

    @patch("core.services.resource_monitor.psutil")
    def test_cpu_recovery_logs_info(self, mock_psutil):
        mock_psutil.cpu_percent.return_value = 99.0
        with patch("core.services.resource_monitor.logger") as mock_logger:
            self.monitor._check_cpu()
            mock_psutil.cpu_percent.return_value = 50.0
            self.monitor._check_cpu()
            mock_logger.info.assert_called_once()
            self.assertFalse(self.monitor._cpu_alerted)

    def test_cpu_skipped_without_psutil(self):
        with patch("core.services.resource_monitor.psutil", None):
            self.monitor._check_cpu()  # 不应抛异常


class TestDiskIoAlert(unittest.TestCase):
    """磁盘 IO 告警：首次采样基线 / 阈值触发 / 恢复"""

    def setUp(self):
        self.monitor, self.clock = _make_monitor(disk_io_alert_mbps=50.0)

    def _io_counters(self, read_gb: float, write_gb: float):
        counters = MagicMock()
        counters.read_bytes = int(read_gb * 1024 * 1024 * 1024)
        counters.write_bytes = int(write_gb * 1024 * 1024 * 1024)
        return counters

    @patch("core.services.resource_monitor.psutil")
    def test_first_sample_is_baseline_no_alert(self, mock_psutil):
        mock_psutil.disk_io_counters.return_value = self._io_counters(10, 10)
        with patch("core.services.resource_monitor.logger") as mock_logger:
            self.monitor._check_disk_io()
            mock_logger.error.assert_not_called()
            self.assertIsNotNone(self.monitor._last_io_sample)

    @patch("core.services.resource_monitor.psutil")
    def test_io_rate_over_threshold_alerts(self, mock_psutil):
        # 60s 内读+写增量 5GB ≈ 85MB/s > 50MB/s
        mock_psutil.disk_io_counters.return_value = self._io_counters(10, 10)
        self.monitor._check_disk_io()
        self.clock[0] += 60.0
        mock_psutil.disk_io_counters.return_value = self._io_counters(12.5, 12.5)
        with patch("core.services.resource_monitor.logger") as mock_logger:
            self.monitor._check_disk_io()
            mock_logger.error.assert_called_once()
            self.assertTrue(self.monitor._disk_io_alerted)

    @patch("core.services.resource_monitor.psutil")
    def test_io_rate_under_threshold_no_alert(self, mock_psutil):
        # 60s 内增量 1GB ≈ 17MB/s < 50MB/s
        mock_psutil.disk_io_counters.return_value = self._io_counters(10, 10)
        self.monitor._check_disk_io()
        self.clock[0] += 60.0
        mock_psutil.disk_io_counters.return_value = self._io_counters(10.5, 10.5)
        with patch("core.services.resource_monitor.logger") as mock_logger:
            self.monitor._check_disk_io()
            mock_logger.error.assert_not_called()

    @patch("core.services.resource_monitor.psutil")
    def test_io_recovery_logs_info(self, mock_psutil):
        mock_psutil.disk_io_counters.return_value = self._io_counters(10, 10)
        self.monitor._check_disk_io()
        self.clock[0] += 60.0
        mock_psutil.disk_io_counters.return_value = self._io_counters(12.5, 12.5)
        with patch("core.services.resource_monitor.logger") as mock_logger:
            self.monitor._check_disk_io()  # 触发告警
            mock_psutil.disk_io_counters.return_value = self._io_counters(12.6, 12.6)
            self.clock[0] += 60.0
            self.monitor._check_disk_io()  # 回落 → 恢复
            mock_logger.info.assert_called_once()
            self.assertFalse(self.monitor._disk_io_alerted)

    def test_io_skipped_without_psutil(self):
        with patch("core.services.resource_monitor.psutil", None):
            self.monitor._check_disk_io()  # 不应抛异常


class TestTopIoProcesses(unittest.TestCase):
    """Top IO 进程快照（尽力而为）"""

    @patch("core.services.resource_monitor.psutil")
    def test_top_io_sorted_and_skips_permission_error(self, mock_psutil):
        p1 = MagicMock()
        p1.info = {"name": "python", "pid": 101}
        p1.io_counters.return_value = MagicMock(read_bytes=5 * 1024**3, write_bytes=2 * 1024**3)
        p2 = MagicMock()
        p2.info = {"name": "napcat", "pid": 102}
        p2.io_counters.side_effect = PermissionError("not owned")  # 非 sudo 其他用户进程
        p3 = MagicMock()
        p3.info = {"name": "java", "pid": 103}
        p3.io_counters.return_value = MagicMock(read_bytes=1 * 1024**3, write_bytes=1 * 1024**3)
        mock_psutil.process_iter.return_value = [p1, p2, p3]

        monitor = ResourceMonitor()
        top = monitor._top_io_processes(5)
        self.assertEqual([t[0] for t in top], ["python", "java"])  # napcat 被跳过
        self.assertAlmostEqual(top[0][2], 7 * 1024)  # 7GB → 7168MB

    @patch("core.services.resource_monitor.psutil")
    def test_top_io_handles_iter_error(self, mock_psutil):
        mock_psutil.process_iter.side_effect = RuntimeError("denied")
        monitor = ResourceMonitor()
        self.assertEqual(monitor._top_io_processes(5), [])


class TestLifecycle(unittest.IsolatedAsyncioTestCase):
    """start/stop 幂等"""

    async def test_start_stop_idempotent(self):
        monitor = ResourceMonitor()
        await monitor.start()
        self.assertIsNotNone(monitor._task)
        await monitor.start()  # 重复 start 不创建新任务
        self.assertIsNotNone(monitor._task)
        await monitor.stop()
        self.assertIsNone(monitor._task)
        await monitor.stop()  # 重复 stop 不报错
