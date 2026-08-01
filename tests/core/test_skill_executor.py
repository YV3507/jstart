#!/usr/bin/env python3
# tests/core/test_skill_executor.py
"""
测试 core/skills/executor.py 中的 SkillProcessPool。

使用 mock 模拟子进程通信层，避免实际启动 Worker 进程。
"""
import asyncio
import platform
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestSkillProcessPoolInitialState(unittest.IsolatedAsyncioTestCase):
    """测试 SkillProcessPool 初始化状态"""

    def setUp(self):
        # 每次测试前清除模块导入缓存，确保获得全新实例
        for mod in list(sys.modules.keys()):
            if mod.startswith("core.skills.executor"):
                del sys.modules[mod]

    async def test_initial_no_workers(self):
        """初始化后没有 worker（lazy start）"""
        from core.skills.executor import SkillProcessPool

        pool = SkillProcessPool(max_workers=2)
        self.assertEqual(pool.get_worker_count(), 0)
        self.assertFalse(pool._started)

    async def test_initial_state_flags(self):
        """初始化后内部标志位正确"""
        from core.skills.executor import SkillProcessPool

        pool = SkillProcessPool(max_workers=2)
        self.assertFalse(pool._started)
        self.assertFalse(pool._spawning)
        self.assertEqual(pool._next_id, 0)

    async def test_max_workers_auto_windows(self):
        """Windows 上自动选择 max_workers=1"""
        from core.skills.executor import IS_WINDOWS, SkillProcessPool

        pool = SkillProcessPool(max_workers=0)
        expected = 1 if IS_WINDOWS else 2
        self.assertEqual(pool._max_workers, expected)

    async def test_max_workers_explicit(self):
        """显式指定 max_workers 生效"""
        from core.skills.executor import SkillProcessPool

        pool = SkillProcessPool(max_workers=4)
        self.assertEqual(pool._max_workers, 4)

    async def test_worker_timeout_default(self):
        """默认 worker_timeout 为 60 秒"""
        from core.skills.executor import SkillProcessPool

        pool = SkillProcessPool()
        self.assertEqual(pool._worker_timeout, 60)

    async def test_worker_timeout_custom(self):
        """自定义 worker_timeout 生效"""
        from core.skills.executor import SkillProcessPool

        pool = SkillProcessPool(worker_timeout=120)
        self.assertEqual(pool._worker_timeout, 120)


class TestSkillProcessPoolPlatformDetection(unittest.TestCase):
    """测试平台检测"""

    def test_is_windows_on_windows(self):
        """在 Windows 上 IS_WINDOWS 为 True"""
        from core.skills.executor import IS_WINDOWS

        self.assertEqual(IS_WINDOWS, platform.system() == "Windows")

    def test_worker_bootstrap_has_platform_check(self):
        """Worker bootstrap 代码中包含平台检测逻辑"""
        from core.skills.executor import _WORKER_BOOTSTRAP

        self.assertIn("_IS_WINDOWS = _platform.system()", _WORKER_BOOTSTRAP)
        self.assertIn("ping", _WORKER_BOOTSTRAP)
        self.assertIn("shutdown", _WORKER_BOOTSTRAP)
        self.assertIn("exec", _WORKER_BOOTSTRAP)


class TestSkillProcessPoolExecute(unittest.IsolatedAsyncioTestCase):
    """测试 SkillProcessPool 执行功能（mock 通信层）"""

    def _make_mock_process(self):
        """创建 mock 的 asyncio.subprocess.Process"""
        proc = AsyncMock()
        proc.returncode = None
        proc.pid = 12345
        proc.stdin = AsyncMock()
        proc.stdout = AsyncMock()
        proc.stderr = AsyncMock()
        return proc

    def _make_mock_worker(self, worker_id, process=None):
        """创建 mock 的 _WorkerHandle"""
        if process is None:
            process = self._make_mock_process()
        from core.skills.executor import _WorkerHandle

        handle = _WorkerHandle(worker_id, process)
        return handle

    async def test_execute_simple_code(self):
        """执行简单 python 代码返回结果"""
        from core.skills.executor import SkillProcessPool

        pool = SkillProcessPool(max_workers=1)

        # Mock _spawn_worker 和 _communicate
        mock_worker = self._make_mock_worker(0)
        mock_worker.busy = False

        async def fake_communicate(worker, cmd, timeout):
            return {"ok": True, "result": "hello world"}

        with patch.object(pool, "_spawn_worker", AsyncMock(return_value=mock_worker)):
            with patch.object(pool, "_communicate", fake_communicate):
                result = await pool.async_execute(
                    code='print("hello")', args={}, timeout=30
                )
                self.assertTrue(result["ok"])
                self.assertEqual(result["result"], "hello world")

    async def test_execute_with_args(self):
        """带参数执行"""
        from core.skills.executor import SkillProcessPool

        pool = SkillProcessPool(max_workers=1)

        mock_worker = self._make_mock_worker(0)
        mock_worker.busy = False

        captured_args = {}

        async def fake_communicate(worker, cmd, timeout):
            captured_args.update(cmd.get("args", {}))
            return {"ok": True, "result": f"input was {cmd['args'].get('input', '')}"}

        with patch.object(pool, "_spawn_worker", AsyncMock(return_value=mock_worker)):
            with patch.object(pool, "_communicate", fake_communicate):
                result = await pool.async_execute(
                    code="def main(args): return args['input']",
                    args={"input": "test_value"},
                    timeout=30,
                )
                self.assertTrue(result["ok"])
                self.assertEqual(result["result"], "input was test_value")
                self.assertEqual(captured_args.get("input"), "test_value")

    async def test_execute_timeout(self):
        """超时处理（mock 超时场景）"""
        from core.skills.executor import SkillProcessPool

        pool = SkillProcessPool(max_workers=1)

        mock_worker = self._make_mock_worker(0)
        mock_worker.busy = False

        async def fake_communicate(worker, cmd, timeout):
            raise asyncio.TimeoutError()

        # Mock _terminate_worker 和 _auto_replace 避免实际终止
        with patch.object(pool, "_spawn_worker", AsyncMock(return_value=mock_worker)):
            with patch.object(pool, "_communicate", fake_communicate):
                with patch.object(pool, "_terminate_worker", AsyncMock()):
                    with patch.object(pool, "_auto_replace", AsyncMock()):
                        result = await pool.async_execute(
                            code="", args={}, timeout=1
                        )
                        self.assertFalse(result["ok"])
                        self.assertEqual(result["error"], "TimeoutError")
                        self.assertIn("超时", result.get("stderr", ""))

    async def test_execute_pool_exhausted(self):
        """所有 Worker 不可用时返回 PoolExhausted"""
        from core.skills.executor import SkillProcessPool

        pool = SkillProcessPool(max_workers=0)
        # max_workers=0 意味着 Linux 上 2, Windows 上 1
        # 但我们可以设置为 max_workers=1 并让 acquire 返回 None

        # Mock _ensure_started 和 _acquire_worker 返回 None
        with patch.object(pool, "_ensure_started", AsyncMock()):
            with patch.object(pool, "_acquire_worker", AsyncMock(return_value=None)):
                result = await pool.async_execute("code", {})
                self.assertFalse(result["ok"])
                self.assertEqual(result["error"], "PoolExhausted")


class TestSkillProcessPoolHealthCheck(unittest.IsolatedAsyncioTestCase):
    """测试健康检查"""

    def _make_mock_process(self):
        proc = AsyncMock()
        proc.returncode = None
        proc.pid = 12345
        proc.stdin = AsyncMock()
        proc.stdout = AsyncMock()
        proc.stderr = AsyncMock()
        return proc

    async def test_health_check_healthy(self):
        """健康检查返回正常状态"""
        from core.skills.executor import SkillProcessPool

        pool = SkillProcessPool(max_workers=2)

        mock_proc = self._make_mock_process()
        from core.skills.executor import _WorkerHandle

        worker = _WorkerHandle(0, mock_proc)
        worker.busy = False
        pool._workers = [worker]
        pool._started = True

        async def fake_communicate(worker, cmd, timeout):
            return {"ok": True, "pong": True}

        with patch.object(pool, "_communicate", fake_communicate):
            with patch.object(pool, "_spawn_worker", AsyncMock()) as mock_spawn:
                results = await pool.health_check()
                self.assertEqual(len(results), 1)
                self.assertEqual(results[0]["status"], "healthy")
                self.assertEqual(results[0]["worker_id"], 0)
                # 不应创建新 Worker
                mock_spawn.assert_not_called()

    async def test_health_check_dead_worker_replaced(self):
        """健康检查替换已死亡的 Worker"""
        from core.skills.executor import SkillProcessPool

        pool = SkillProcessPool(max_workers=2)

        mock_proc = self._make_mock_process()
        from core.skills.executor import _WorkerHandle

        dead_worker = _WorkerHandle(0, mock_proc)
        dead_worker.busy = False
        pool._workers = [dead_worker]
        pool._started = True
        pool._next_id = 1

        async def fake_communicate(worker, cmd, timeout):
            raise ConnectionError("Worker dead")

        new_mock_proc = self._make_mock_process()
        new_mock_proc.pid = 54321
        new_worker = _WorkerHandle(1, new_mock_proc)

        with patch.object(pool, "_communicate", fake_communicate):
            with patch.object(pool, "_spawn_worker", AsyncMock(return_value=new_worker)):
                with patch.object(pool, "_terminate_worker", AsyncMock()):
                    results = await pool.health_check()
                    # 死亡的 Worker 状态应为 dead
                    self.assertEqual(len(results), 1)
                    self.assertEqual(results[0]["status"], "dead")


class TestSkillProcessPoolShutdown(unittest.IsolatedAsyncioTestCase):
    """测试优雅关闭"""

    def _make_mock_process(self):
        proc = AsyncMock()
        proc.returncode = None
        proc.pid = 12345
        proc.stdin = AsyncMock()
        proc.stdout = AsyncMock()
        proc.stderr = AsyncMock()
        return proc

    async def test_shutdown_clean(self):
        """优雅关闭后 Worker 列表为空"""
        from core.skills.executor import SkillProcessPool

        pool = SkillProcessPool(max_workers=2)

        mock_proc_1 = self._make_mock_process()
        mock_proc_2 = self._make_mock_process()
        from core.skills.executor import _WorkerHandle

        w1 = _WorkerHandle(0, mock_proc_1)
        w2 = _WorkerHandle(1, mock_proc_2)
        pool._workers = [w1, w2]
        pool._started = True

        async def fake_communicate(worker, cmd, timeout):
            # 模拟 shutdown 响应
            return {"ok": True}

        with patch.object(pool, "_communicate", fake_communicate):
            with patch.object(pool, "_terminate_worker", AsyncMock()):
                await pool.shutdown()
                self.assertEqual(pool.get_worker_count(), 0)
                self.assertFalse(pool._started)

    async def test_shutdown_empty_pool(self):
        """空进程池关闭不报错"""
        from core.skills.executor import SkillProcessPool

        pool = SkillProcessPool(max_workers=1)
        # 不启动任何 Worker
        await pool.shutdown()
        self.assertEqual(pool.get_worker_count(), 0)

    async def test_shutdown_multiple_calls(self):
        """多次调用 shutdown 安全"""
        from core.skills.executor import SkillProcessPool

        pool = SkillProcessPool(max_workers=1)
        mock_proc = self._make_mock_process()
        from core.skills.executor import _WorkerHandle

        worker = _WorkerHandle(0, mock_proc)
        pool._workers = [worker]
        pool._started = True

        with patch.object(pool, "_communicate", AsyncMock(return_value={"ok": True})):
            with patch.object(pool, "_terminate_worker", AsyncMock()):
                await pool.shutdown()
                await pool.shutdown()  # 第二次不应崩溃
                self.assertEqual(pool.get_worker_count(), 0)


class TestSkillProcessPoolWorkerRecovery(unittest.IsolatedAsyncioTestCase):
    """测试 Worker 自动恢复"""

    def _make_mock_process(self):
        proc = AsyncMock()
        proc.returncode = None
        proc.pid = 12345
        proc.stdin = AsyncMock()
        proc.stdout = AsyncMock()
        proc.stderr = AsyncMock()
        return proc

    async def test_auto_replace_creates_new_worker(self):
        """_auto_replace 创建新 Worker 替代已退出 Worker"""
        from core.skills.executor import SkillProcessPool

        pool = SkillProcessPool(max_workers=2)

        mock_proc = self._make_mock_process()
        from core.skills.executor import _WorkerHandle

        dead_worker = _WorkerHandle(0, mock_proc)

        new_mock_proc = self._make_mock_process()
        new_mock_proc.pid = 67890
        new_worker = _WorkerHandle(1, new_mock_proc)

        # 添加一个存活 Worker，模拟还有一个 Worker 在工作
        alive_proc = self._make_mock_process()
        alive_proc.pid = 11111
        alive_worker = _WorkerHandle(2, alive_proc)
        pool._workers = [alive_worker]
        pool._started = True

        with patch.object(pool, "_spawn_worker", AsyncMock(return_value=new_worker)):
            await pool._auto_replace(dead_worker)
            self.assertEqual(len(pool._workers), 2)
            self.assertEqual(pool._workers[-1].worker_id, 1)

    async def test_auto_replace_at_capacity(self):
        """已达 max_workers 时不创建新 Worker"""
        from core.skills.executor import SkillProcessPool

        pool = SkillProcessPool(max_workers=1)
        alive_proc = self._make_mock_process()
        from core.skills.executor import _WorkerHandle

        alive_worker = _WorkerHandle(0, alive_proc)
        pool._workers = [alive_worker]
        pool._started = True

        with patch.object(pool, "_spawn_worker", AsyncMock()) as mock_spawn:
            await pool._auto_replace(_WorkerHandle(99, self._make_mock_process()))
            mock_spawn.assert_not_called()

    async def test_execute_crashed_worker_auto_replaced(self):
        """Worker 崩溃后自动恢复"""
        from core.skills.executor import SkillProcessPool

        pool = SkillProcessPool(max_workers=1)

        mock_worker = self._make_mock_worker(0)
        mock_worker.busy = False

        call_count = 0

        async def failing_communicate(worker, cmd, timeout):
            nonlocal call_count
            call_count += 1
            raise ConnectionError("Worker crashed")

        with patch.object(pool, "_spawn_worker", AsyncMock(return_value=mock_worker)):
            with patch.object(pool, "_communicate", failing_communicate):
                with patch.object(pool, "_terminate_worker", AsyncMock()):
                    with patch.object(pool, "_auto_replace", AsyncMock()) as mock_replace:
                        result = await pool.async_execute("code", {})
                        self.assertFalse(result["ok"])
                        self.assertEqual(result["error"], "ConnectionError")
                        # _auto_replace 应该被调用
                        mock_replace.assert_called_once()

    def _make_mock_worker(self, worker_id):
        proc = self._make_mock_process()
        from core.skills.executor import _WorkerHandle
        return _WorkerHandle(worker_id, proc)


class TestSkillProcessPoolScale(unittest.IsolatedAsyncioTestCase):
    """测试扩缩容"""

    def _make_mock_process(self):
        proc = AsyncMock()
        proc.returncode = None
        proc.pid = 12345
        proc.stdin = AsyncMock()
        proc.stdout = AsyncMock()
        proc.stderr = AsyncMock()
        return proc

    async def test_scale_up_adds_workers(self):
        """scale_up 增加 Worker"""
        from core.skills.executor import SkillProcessPool

        pool = SkillProcessPool(max_workers=4)
        pool._started = True

        mock_proc = self._make_mock_process()
        from core.skills.executor import _WorkerHandle
        initial_worker = _WorkerHandle(0, mock_proc)
        pool._workers = [initial_worker]
        pool._next_id = 1

        new_proc = self._make_mock_process()
        new_worker = _WorkerHandle(1, new_proc)

        with patch.object(pool, "_spawn_worker", AsyncMock(return_value=new_worker)):
            added = await pool.scale_up(2)
            self.assertEqual(added, 2)
            self.assertEqual(len(pool._workers), 3)

    async def test_scale_up_at_capacity(self):
        """已达上限时 scale_up 返回 0"""
        from core.skills.executor import SkillProcessPool

        pool = SkillProcessPool(max_workers=1)
        pool._started = True

        mock_proc = self._make_mock_process()
        from core.skills.executor import _WorkerHandle
        worker = _WorkerHandle(0, mock_proc)
        pool._workers = [worker]

        with patch.object(pool, "_spawn_worker", AsyncMock()):
            added = await pool.scale_up(5)
            self.assertEqual(added, 0)
            self.assertEqual(len(pool._workers), 1)

    async def test_scale_down_idle_workers(self):
        """scale_down 下线空闲 Worker"""
        from core.skills.executor import SkillProcessPool

        pool = SkillProcessPool(max_workers=3)
        pool._started = True

        mock_proc = self._make_mock_process()
        from core.skills.executor import _WorkerHandle

        w1 = _WorkerHandle(0, mock_proc)
        w2 = _WorkerHandle(1, mock_proc)
        w3 = _WorkerHandle(2, mock_proc)
        w1.busy = False
        w2.busy = False
        w3.busy = False
        pool._workers = [w1, w2, w3]

        with patch.object(pool, "_terminate_worker", AsyncMock()):
            removed = await pool.scale_down(2)
            self.assertEqual(removed, 2)
            self.assertEqual(len(pool._workers), 1)

    async def test_scale_down_keeps_min_one(self):
        """scale_down 保留至少 1 个 Worker"""
        from core.skills.executor import SkillProcessPool

        pool = SkillProcessPool(max_workers=1)
        pool._started = True

        mock_proc = self._make_mock_process()
        from core.skills.executor import _WorkerHandle
        worker = _WorkerHandle(0, mock_proc)
        worker.busy = False
        pool._workers = [worker]

        with patch.object(pool, "_terminate_worker", AsyncMock()):
            removed = await pool.scale_down(10)
            self.assertEqual(removed, 0)
            self.assertEqual(len(pool._workers), 1)


class TestWorkerHandle(unittest.TestCase):
    """测试 _WorkerHandle 辅助类"""

    def test_is_alive_when_running(self):
        """进程运行中时 is_alive 为 True"""
        from core.skills.executor import _WorkerHandle

        proc = MagicMock()
        proc.returncode = None
        proc.pid = 42
        handle = _WorkerHandle(0, proc)
        self.assertTrue(handle.is_alive)

    def test_is_alive_when_exited(self):
        """进程退出后 is_alive 为 False"""
        from core.skills.executor import _WorkerHandle

        proc = MagicMock()
        proc.returncode = 0
        proc.pid = 42
        handle = _WorkerHandle(0, proc)
        self.assertFalse(handle.is_alive)

    def test_pid_property(self):
        """pid 属性返回进程 PID"""
        from core.skills.executor import _WorkerHandle

        proc = MagicMock()
        proc.returncode = None
        proc.pid = 999
        handle = _WorkerHandle(0, proc)
        self.assertEqual(handle.pid, 999)

    def test_initial_busy_false(self):
        """初始化时 busy 为 False"""
        from core.skills.executor import _WorkerHandle

        proc = MagicMock()
        proc.returncode = None
        proc.pid = 1
        handle = _WorkerHandle(0, proc)
        self.assertFalse(handle.busy)

    def test_last_active_on_init(self):
        """初始化时 last_active 是有效的时间戳"""
        import time

        from core.skills.executor import _WorkerHandle

        proc = MagicMock()
        proc.returncode = None
        proc.pid = 1
        handle = _WorkerHandle(0, proc)
        self.assertGreater(handle.last_active, 0)
        self.assertAlmostEqual(handle.last_active, time.time(), delta=5)


class TestWorkerBootstrapCode(unittest.TestCase):
    """测试 Worker 启动引导代码的完整性"""

    def test_bootstrap_contains_required_sections(self):
        """bootstrap 代码包含必要的命令处理"""
        from core.skills.executor import _WORKER_BOOTSTRAP

        # 包含主循环
        self.assertIn("while True", _WORKER_BOOTSTRAP)
        # 包含命令处理
        self.assertIn('_cmd_type == "ping"', _WORKER_BOOTSTRAP)
        self.assertIn('_cmd_type == "exec"', _WORKER_BOOTSTRAP)
        self.assertIn('_cmd_type == "shutdown"', _WORKER_BOOTSTRAP)
        # 包含超时处理
        self.assertIn("timeout_handler", _WORKER_BOOTSTRAP)
        # 包含 main(args) 调用
        self.assertIn('"main" in _exec_locals', _WORKER_BOOTSTRAP)

    def test_bootstrap_syntax_valid(self):
        """bootstrap 代码是有效的 Python 语法"""
        from core.skills.executor import _WORKER_BOOTSTRAP

        try:
            compile(_WORKER_BOOTSTRAP, "<test>", "exec")
        except SyntaxError as e:
            self.fail(f"bootstrap 代码语法错误: {e}")


if __name__ == "__main__":
    unittest.main()
