#!/usr/bin/env python3
# tests/memory/test_file_maintenance.py
"""
文件记忆后台维护循环测试
"""

import asyncio
import contextlib
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestBackupDatabase(unittest.IsolatedAsyncioTestCase):
    """测试数据库备份逻辑"""

    def _make_mock_path(self):
        """创建一个可用的 mock Path，避免 WindowsPath 的 __truediv__ 只读问题"""
        path = MagicMock(spec=Path)
        path.parent = MagicMock(spec=Path)
        path.parent.__truediv__ = MagicMock(return_value=MagicMock())
        return path

    async def test_backup_uses_shutil_copy2(self):
        from memory.file_maintenance import FileMaintenanceMixin

        host = MagicMock()
        host._db_path = self._make_mock_path()
        host._get_cfg.return_value.file_memory_backup_count = 5
        backup_dir = MagicMock()
        backup_dir.glob.return_value = []
        backup_dir.__truediv__ = MagicMock(return_value=Path("/tmp/backups/some_file"))
        host._db_path.parent.__truediv__ = MagicMock(return_value=backup_dir)

        with patch("shutil.copy2") as mock_copy2:
            await FileMaintenanceMixin._backup_database(host)
            mock_copy2.assert_called_once()

    async def test_backup_limits_old_backups(self):
        from memory.file_maintenance import FileMaintenanceMixin

        cfg = MagicMock()
        cfg.file_memory_backup_count = 3
        host = MagicMock()
        host._db_path = self._make_mock_path()
        host._get_cfg.return_value = cfg
        backup_dir = MagicMock()
        existing = []
        for i in range(10):
            p = MagicMock()
            p.name = f"memory_index_{i}.db"
            p.unlink = MagicMock()
            # Make them sortable by name
            p.__lt__ = lambda self, other, _p=p, _i=i: _p.name < other.name
            p.__gt__ = lambda self, other, _p=p, _i=i: _p.name > other.name
            existing.append(p)
        backup_dir.__truediv__ = MagicMock(return_value=backup_dir)
        backup_dir.glob.return_value = existing
        host._db_path.parent.__truediv__ = MagicMock(return_value=backup_dir)

        with patch("shutil.copy2"):
            await FileMaintenanceMixin._backup_database(host)
            # 应删除最旧的 7 个（10 - 3），保留最新的 3 个
            deleted = sum(1 for p in existing if p.unlink.called)
            self.assertGreaterEqual(deleted, 7)


class TestMaintainDatabase(unittest.IsolatedAsyncioTestCase):

    async def test_maintain_runs_pragmas(self):
        from memory.file_maintenance import FileMaintenanceMixin

        conn = AsyncMock()
        conn.execute = AsyncMock()
        conn.__aenter__.return_value = conn
        host = MagicMock()
        host._get_conn = AsyncMock(return_value=conn)

        await FileMaintenanceMixin._maintain_database(host, conn=conn)
        self.assertGreaterEqual(conn.execute.await_count, 1)


class TestCleanupLogs(unittest.IsolatedAsyncioTestCase):

    def _make_host(self, retention_weeks=4):
        cfg = MagicMock()
        cfg.file_memory_log_retention_weeks = retention_weeks
        host = MagicMock()
        host._log_dir = Path("/tmp/logs")
        host._get_cfg.return_value = cfg
        return host

    async def test_does_not_delete_recent_logs(self):
        from memory.file_maintenance import FileMaintenanceMixin
        host = self._make_host()
        mock_file = MagicMock(spec=Path)
        mock_file.name = "recent.jsonl"
        mock_file.stat.return_value.st_mtime = time.time()
        mock_file.unlink = MagicMock()

        with patch.object(Path, "glob", return_value=[mock_file]):
            await FileMaintenanceMixin._cleanup_logs(host)
            mock_file.unlink.assert_not_called()

    async def test_deletes_old_logs(self):
        from memory.file_maintenance import FileMaintenanceMixin
        host = self._make_host()
        mock_file = MagicMock(spec=Path)
        mock_file.name = "old.jsonl"
        mock_file.stat.return_value.st_mtime = time.time() - 365 * 86400
        mock_file.unlink = MagicMock()

        with patch.object(Path, "glob", return_value=[mock_file]):
            await FileMaintenanceMixin._cleanup_logs(host)
            mock_file.unlink.assert_called_once()

    async def test_skipped_when_retention_zero(self):
        from memory.file_maintenance import FileMaintenanceMixin
        host = self._make_host(retention_weeks=0)

        with patch.object(Path, "glob") as mock_glob:
            await FileMaintenanceMixin._cleanup_logs(host)
            mock_glob.assert_not_called()

    async def test_unlink_exception_handled(self):
        from memory.file_maintenance import FileMaintenanceMixin
        host = self._make_host()
        mock_file = MagicMock(spec=Path)
        mock_file.name = "bad.jsonl"
        mock_file.stat.return_value.st_mtime = time.time() - 365 * 86400
        mock_file.unlink.side_effect = OSError("permission denied")

        with patch.object(Path, "glob", return_value=[mock_file]):
            # Should not raise
            await FileMaintenanceMixin._cleanup_logs(host)


class TestMemorySummaryLoop(unittest.IsolatedAsyncioTestCase):

    def _make_host(self, rows=None):
        """构造带可配置过期消息行的 mock host。"""
        cfg = MagicMock()
        cfg.memory_summary_interval = 3600
        cfg.memory_summary_max_age = 604800
        cfg.memory_summary_batch_size = 50
        cfg.file_memory_personality_retention_days = 90
        cfg.file_memory_sqlite_maintenance_enable = False
        host = MagicMock()
        host._get_cfg.return_value = cfg
        host._load_all_records = AsyncMock(return_value=[])
        host._update_personality_file = AsyncMock()
        host._maintain_database = AsyncMock()
        conn = AsyncMock()
        conn.execute.return_value.fetchall.return_value = rows if rows is not None else []
        host._get_conn = AsyncMock(return_value=conn)
        return host

    async def test_loop_cancelled_gracefully(self):
        from memory.file_maintenance import FileMaintenanceMixin

        host = MagicMock()
        host._get_cfg.return_value.memory_summary_interval = 300

        with patch("memory.file_maintenance.asyncio.sleep", side_effect=asyncio.CancelledError):
            await FileMaintenanceMixin._memory_summary_loop(host)

    async def test_loop_exception_then_cancel(self):
        from memory.file_maintenance import FileMaintenanceMixin

        host = MagicMock()
        host._get_cfg.return_value.memory_summary_interval = 300
        # First sleep raises an exception, second sleep (in except handler) raises CancelledError
        sleep_mock = AsyncMock()
        sleep_mock.side_effect = [Exception("test error"), asyncio.CancelledError]

        with (
            patch("memory.file_maintenance.asyncio.sleep", sleep_mock),
            # The CancelledError from the second sleep should be caught by the outer loop
            contextlib.suppress(asyncio.CancelledError),
        ):
            await FileMaintenanceMixin._memory_summary_loop(host)

    async def test_consecutive_failures_early_exit_and_backoff(self):
        """连续 3 会话摘要失败 → 提前退出跳过人格更新，并按 4 倍基准退避。"""
        from memory.file_maintenance import FileMaintenanceMixin
        rows = [
            (1, "c1", "user", "text1", 1000.0),
            (2, "c2", "user", "text2", 1000.0),
            (3, "c3", "user", "text3", 1000.0),
        ]
        host = self._make_host(rows)
        sleep_calls: list[float] = []

        async def fake_sleep(interval):
            sleep_calls.append(interval)
            if len(sleep_calls) >= 2:
                raise asyncio.CancelledError()

        with (
            patch("memory.file_maintenance.asyncio.sleep", fake_sleep),
            patch("memory.file_maintenance.generate_summary", new=AsyncMock(return_value="")),
        ):
            await FileMaintenanceMixin._memory_summary_loop(host)

        # LLM 不可用 → 提前退出，跳过人格更新/数据库维护
        host._update_personality_file.assert_not_called()
        # 退避：第一次 sleep 为基准间隔，第二次为 2^3 倍（上限 4 倍）
        self.assertEqual(sleep_calls[0], 3600)
        self.assertEqual(sleep_calls[1], 3600 * 4)

    async def test_success_resets_backoff_interval(self):
        """失败轮退避后，下一轮无消息（正常）应恢复到基准间隔。"""
        from memory.file_maintenance import FileMaintenanceMixin
        rows_seq = [
            [(1, "c1", "user", "t", 1000.0), (2, "c2", "user", "t", 1000.0), (3, "c3", "user", "t", 1000.0)],
            [],  # 第二轮无过期消息 → 正常周期
        ]
        host = self._make_host()
        host._get_conn.return_value.execute.return_value.fetchall.side_effect = rows_seq
        sleep_calls: list[float] = []

        async def fake_sleep(interval):
            sleep_calls.append(interval)
            if len(sleep_calls) >= 3:
                raise asyncio.CancelledError()

        with (
            patch("memory.file_maintenance.asyncio.sleep", fake_sleep),
            patch("memory.file_maintenance.generate_summary", new=AsyncMock(return_value="")),
        ):
            await FileMaintenanceMixin._memory_summary_loop(host)

        # 第一轮失败 → 退避 4 倍；第二轮正常 → 恢复基准间隔
        self.assertEqual(sleep_calls, [3600, 3600 * 4, 3600])

    async def test_backup_loop_cancelled_gracefully(self):
        from memory.file_maintenance import FileMaintenanceMixin

        host = MagicMock()
        host._get_cfg.return_value.file_memory_backup_interval = 3600

        with patch("memory.file_maintenance.asyncio.sleep", side_effect=asyncio.CancelledError):
            await FileMaintenanceMixin._backup_loop(host)


if __name__ == "__main__":
    unittest.main()
