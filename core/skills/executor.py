"""
SkillProcessPool — 轻量级进程池，用于安全执行 Skills。

核心原则：永不信任，永远在子进程执行。

JSON over stdin/stdout 通信协议：
    ▶ 主进程 → Worker: {"cmd": "exec", "code": "...", "args": {...}, "timeout": 30}
    ◀ Worker → 主进程: {"ok": True, "result": "..."}
    ◀ Worker → 主进程: {"ok": False, "error": "TimeoutError", "stderr": "..."}

平台策略：
    - Linux: fork 模式，利用 COW 共享主进程内存，默认 2 个 worker
    - Windows: spawn 模式，每个 worker 独立进程，默认 1 个 worker

设计文档：docs/TODO.md 1.2 节
"""

from __future__ import annotations

import asyncio
import json
import platform
import sys
import time
from typing import Any

from utils.infra.logger import logger

# ── 平台检测 ──────────────────────────────────────────────────────────

IS_WINDOWS: bool = platform.system() == "Windows"
"""当前是否为 Windows 系统。"""


# ── Worker 启动引导代码 ────────────────────────────────────────────────
# 此代码被序列化为字符串，通过 `sys.executable -c <code>` 的方式
# 在子进程中启动 Worker 主循环。
# 不能依赖任何外部导入（除了标准库），因此是一份自包含的副本。

_WORKER_BOOTSTRAP = r'''"""Worker process - auto-generated bootstrap."""
import sys as _sys
import json as _json
import os as _os
import platform as _platform
import signal as _signal
import threading as _threading
import asyncio as _asyncio
import inspect as _inspect
import subprocess as _subprocess
from typing import Any as _Any

_IS_WINDOWS = _platform.system() == "Windows"
_stdin = _sys.stdin.buffer if hasattr(_sys.stdin, "buffer") else _sys.stdin


def _write_json(data: dict) -> None:
    """向 stdout 写入一行 JSON。"""
    line = _json.dumps(data, ensure_ascii=False, default=str)
    _sys.stdout.write(line + "\n")
    _sys.stdout.flush()


def _execute_main(_fn, _args):
    """执行 main 函数。

    此前直接 `_fn(_args)` 调用：对 async def main 只创建协程不执行，
    结果被序列化为 "<coroutine object ...>" 且触发 never-awaited 告警。
    此处按函数类型分派：async main 用 asyncio.run 真正执行。
    """
    if _inspect.iscoroutinefunction(_fn):
        return _asyncio.run(_fn(_args))
    return _fn(_args)


def _execute_shell(code: str, args: dict, timeout: int) -> None:
    """执行 Shell 脚本，带超时控制。

    Shell Skill（language="shell"）不能走 Python exec()（会 SyntaxError）。
    在 Worker 进程内用 subprocess 以 sh -c 执行，复用 Worker 池的
    超时/进程隔离/自动恢复能力。
    """
    try:
        if _IS_WINDOWS:
            # Windows 无 POSIX sh：退化为默认 shell（cmd.exe）
            _proc = _subprocess.run(
                code, shell=True, capture_output=True, text=True, timeout=timeout
            )
        else:
            _proc = _subprocess.run(
                ["sh", "-c", code],
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        _write_json({
            "ok": _proc.returncode == 0,
            "result": _proc.stdout,
            "error": "" if _proc.returncode == 0 else f"exit code {_proc.returncode}",
            "stderr": _proc.stderr,
        })
    except _subprocess.TimeoutExpired:
        _write_json({
            "ok": False,
            "error": "TimeoutError",
            "stderr": f"执行超时（{timeout} 秒）",
        })
    except Exception as _e:
        _write_json({
            "ok": False,
            "error": type(_e).__name__,
            "stderr": str(_e),
        })


def _execute_code(code: str, args: dict, timeout: int) -> None:
    """执行 Python 代码，带超时控制。"""
    _timer = None
    _orig_stdout = _sys.stdout

    def _timeout_handler():
        _write_json({
            "ok": False,
            "error": "TimeoutError",
            "stderr": f"执行超时（{timeout} 秒）",
        })
        _os._exit(1)

    try:
        # ── 设置超时 ──────────────────────────────────────────
        if _IS_WINDOWS:
            _timer = _threading.Timer(timeout, _timeout_handler)
            _timer.daemon = True
            _timer.start()
        else:
            _signal.signal(_signal.SIGALRM, lambda _sig, _frame: _timeout_handler())
            _signal.alarm(timeout)

        # ── 执行代码 ──────────────────────────────────────────
        # 重定向 stdout → stderr，防止用户代码的 print() 污染 JSON 协议
        _sys.stdout = _sys.stderr

        _exec_globals: dict = {"__builtins__": __builtins__, "args": args}
        _exec_locals: dict = {}

        exec(code, _exec_globals, _exec_locals)

        # 恢复 stdout
        _sys.stdout = _orig_stdout

        # 查找 main(args) 函数；若不存在则返回局部变量
        if "main" in _exec_locals and callable(_exec_locals["main"]):
            _result = _execute_main(_exec_locals["main"], args)
        elif "main" in _exec_globals and callable(_exec_globals["main"]):
            _result = _execute_main(_exec_globals["main"], args)
        else:
            _result = {k: v for k, v in _exec_locals.items() if not k.startswith("_")}

        # ── 取消超时 ──────────────────────────────────────────
        if _timer is not None:
            _timer.cancel()
        if not _IS_WINDOWS:
            _signal.alarm(0)

        _write_json({"ok": True, "result": _result})

    except Exception as _e:
        # 恢复 stdout
        _sys.stdout = _orig_stdout
        if _timer is not None:
            _timer.cancel()
        if not _IS_WINDOWS:
            _signal.alarm(0)
        _write_json({
            "ok": False,
            "error": type(_e).__name__,
            "stderr": str(_e),
        })


# ── 主循环 ──────────────────────────────────────────────────────────

while True:
    try:
        _raw = _stdin.readline()
        if not _raw:
            break
        _raw = _raw.strip()
        if not _raw:
            continue
        _cmd: dict = _json.loads(_raw)
    except Exception:
        continue

    _cmd_type = _cmd.get("cmd", "")

    if _cmd_type == "ping":
        _write_json({"ok": True, "pong": True})

    elif _cmd_type == "exec":
        _execute_code(
            code=_cmd.get("code", ""),
            args=_cmd.get("args", {}),
            timeout=_cmd.get("timeout", 30),
        )

    elif _cmd_type == "exec_shell":
        _execute_shell(
            code=_cmd.get("code", ""),
            args=_cmd.get("args", {}),
            timeout=_cmd.get("timeout", 30),
        )

    elif _cmd_type == "shutdown":
        break

_sys.exit(0)
'''


# ── Worker 句柄 ──────────────────────────────────────────────────────


class _WorkerHandle:
    """Worker 进程句柄，封装子进程及其通信管道。

    Attributes:
        worker_id: 唯一标识符
        process: asyncio.subprocess.Process 实例
        busy: 当前是否正在执行任务
        last_active: 最近活跃时间戳
    """

    def __init__(self, worker_id: int, process: asyncio.subprocess.Process) -> None:
        self.worker_id = worker_id
        self.process = process
        self.busy: bool = False
        self.last_active: float = time.time()

    @property
    def is_alive(self) -> bool:
        """Worker 进程是否仍在运行。"""
        return self.process.returncode is None

    @property
    def pid(self) -> int:
        """Worker 进程 PID。"""
        return self.process.pid or 0


# ── SkillProcessPool ────────────────────────────────────────────────


class SkillProcessPool:
    """轻量级进程池 — 安全执行 Skills。

    核心设计：
    - **Lazy start**：首次请求时才派生 Worker，不自启动
    - **平台自适应**：Linux fork / Windows spawn
    - **JSON over stdin/stdout**：所有通信序列化为 JSON
    - **超时硬限**：asyncio.wait_for + Worker 侧双重保障
    - **自动恢复**：Worker 异常退出后自动重新派生

    使用方式：
        pool = SkillProcessPool()
        result = await pool.async_execute("print('hello')", {}, timeout=30)

    Attributes:
        max_workers: 最大 Worker 进程数
        worker_timeout: 单次 Skill 执行的默认超时秒数
    """

    def __init__(self, max_workers: int = 0, worker_timeout: int = 60) -> None:
        """初始化进程池。

        Args:
            max_workers: 最大 Worker 数。0 表示自动选择
                （Linux=2, Windows=1）。Windows 无 COW 优势，
                每个 Worker 独立进程内存开销 ~30-50MB。
            worker_timeout: 单次 Skill 执行的默认超时秒数。
        """
        if max_workers <= 0:
            self._max_workers: int = 1 if IS_WINDOWS else 2
        else:
            self._max_workers = max_workers

        self._worker_timeout: int = worker_timeout

        # 内部状态
        self._workers: list[_WorkerHandle] = []
        self._next_id: int = 0
        self._lock = asyncio.Lock()
        self._started: bool = False
        self._spawning: bool = False  # 防止并发派生

        # 多 Worker 调度状态
        self._dispatch_index: int = 0       # 轮询分发索引
        self._busy_workers: set[_WorkerHandle] = set()
        self._worker_freed: asyncio.Event = asyncio.Event()
        self._worker_freed.set()            # 初始状态：有可用 Worker

        # 后台自动恢复任务追踪，防止 GC 回收
        self._bg_tasks: set[asyncio.Task] = set()

        logger.info(
            f"SkillProcessPool 初始化 "
            f"(max_workers={self._max_workers}, "
            f"platform={'Windows' if IS_WINDOWS else 'Linux'}, "
            f"timeout={worker_timeout}s)"
        )

    # ── 公开接口 ──────────────────────────────────────────────────

    def apply_config(self, max_workers: int = 0) -> None:
        """应用运行时配置（仅池未启动时生效，启动后需重启进程）。

        SKILL_MAX_WORKERS 属需重启字段：Worker 池 lazy start，
        首次 async_execute 前调用可调整 worker 数；池启动后更改不生效。
        """
        if self._started:
            return
        if max_workers and max_workers > 0:
            self._max_workers = max_workers
            logger.info(
                f"SkillProcessPool: 按配置设置 max_workers={max_workers}"
            )

    async def async_execute(
        self,
        code: str,
        args: dict[str, Any] | None = None,
        timeout: int | None = None,
        cmd_type: str = "exec",
    ) -> dict[str, Any]:
        """异步执行一段 Skill 代码。

        选择一个空闲 Worker 执行，若所有 Worker 忙碌则排队等待。
        支持多 Worker 轮询分发和并发执行。

        Args:
            code: 要执行的源码（Python 或 Shell 脚本）
            args: 注入代码命名空间的参数
            timeout: 执行超时秒数，默认使用 worker_timeout
            cmd_type: "exec"（Python exec）或 "exec_shell"（sh -c 执行）
                Shell Skill 不能走 Python exec()，否则 SyntaxError。

        Returns:
            格式：{"ok": True, "result": ...} 或
                  {"ok": False, "error": "...", "stderr": "..."}
        """
        await self._ensure_started()

        if timeout is None:
            timeout = self._worker_timeout

        worker = await self._acquire_worker()
        if worker is None:
            return {
                "ok": False,
                "error": "PoolExhausted",
                "stderr": "所有 Worker 不可用且无法创建新 Worker",
            }

        cmd: dict[str, Any] = {
            "cmd": cmd_type,
            "code": code,
            "args": args or {},
            "timeout": timeout,
        }

        try:
            result = await self._communicate(worker, cmd, timeout)
            return result
        except asyncio.TimeoutError:
            # 主进程侧超时
            logger.warning(f"Worker-{worker.worker_id} 执行超时（{timeout}s），终止进程")
            await self._terminate_worker(worker)
            async with self._lock:
                self._workers.remove(worker)
                self._busy_workers.discard(worker)
            # 自动恢复：派生新 Worker 替代
            task = asyncio.ensure_future(self._auto_replace(worker))
            self._bg_tasks.add(task)
            task.add_done_callback(self._bg_tasks.discard)
            return {
                "ok": False,
                "error": "TimeoutError",
                "stderr": f"主进程侧超时（{timeout} 秒）",
            }
        except asyncio.CancelledError:
            # 外部取消（如 Agent 超时触发 task.cancel()）：Worker 可能仍在执行旧命令，
            # 其响应残留 stdout 管道。若仅 _release_worker 后复用，下次 _communicate 的
            # readline() 会读到旧响应，造成结果错位。因此取消时必须终止并替换 Worker。
            logger.warning(
                f"Worker-{worker.worker_id} 任务被取消，终止进程以防响应错位"
            )
            await self._terminate_worker(worker)
            async with self._lock:
                self._workers.remove(worker)
                self._busy_workers.discard(worker)
            task = asyncio.ensure_future(self._auto_replace(worker))
            self._bg_tasks.add(task)
            task.add_done_callback(self._bg_tasks.discard)
            # 重新抛出 CancelledError，保持任务取消状态
            raise
        except Exception as e:
            logger.error(f"Worker-{worker.worker_id} 通信异常: {e}")
            await self._terminate_worker(worker)
            async with self._lock:
                self._workers.remove(worker)
                self._busy_workers.discard(worker)
            task = asyncio.ensure_future(self._auto_replace(worker))
            self._bg_tasks.add(task)
            task.add_done_callback(self._bg_tasks.discard)
            return {
                "ok": False,
                "error": type(e).__name__,
                "stderr": str(e),
            }
        finally:
            await self._release_worker(worker)

    async def health_check(self) -> list[dict[str, Any]]:
        """检测所有 Worker 的就绪状态。

        每个 Worker 发送 ping 命令，不存活的自动替换。
        空闲 Worker 定期 ping 保持存活检测。

        Returns:
            每个 Worker 的状态字典列表
        """
        await self._ensure_started()

        results: list[dict[str, Any]] = []
        healthy_workers: list[_WorkerHandle] = []

        for worker in list(self._workers):
            # 繁忙 Worker 正在执行 _communicate（readline 挂起），
            # 此时并发 ping 会触发 StreamReader 并发读取 RuntimeError，
            # 导致健康 Worker 被误判 dead 并连带杀死正在执行的任务。
            # 繁忙视为存活（其 liveness 由执行超时与执行后的替换机制保障）。
            if worker.busy:
                results.append({
                    "worker_id": worker.worker_id,
                    "pid": worker.pid,
                    "status": "busy",
                    "busy": True,
                    "idle_seconds": time.time() - worker.last_active,
                })
                healthy_workers.append(worker)
                continue
            try:
                resp = await self._communicate(
                    worker, {"cmd": "ping"}, timeout=5.0
                )
                if resp.get("pong"):
                    results.append({
                        "worker_id": worker.worker_id,
                        "pid": worker.pid,
                        "status": "healthy",
                        "busy": worker.busy,
                        "idle_seconds": time.time() - worker.last_active,
                    })
                    healthy_workers.append(worker)
                else:
                    results.append({
                        "worker_id": worker.worker_id,
                        "pid": worker.pid,
                        "status": "unhealthy",
                    })
                    await self._terminate_worker(worker)
            except Exception:
                results.append({
                    "worker_id": worker.worker_id,
                    "pid": worker.pid,
                    "status": "dead",
                })
                await self._terminate_worker(worker)

        # 替换不可用的 Worker
        async with self._lock:
            dead_count = len(self._workers) - len(healthy_workers)
            self._workers = healthy_workers
            self._busy_workers = {w for w in healthy_workers if w.busy}

            for _ in range(dead_count):
                if len(self._workers) < self._max_workers:
                    new_worker = await self._spawn_worker()
                    self._workers.append(new_worker)

        logger.info(
            f"health_check: {len(healthy_workers)} 健康, "
            f"{dead_count} 已替换, "
            f"总计 {len(self._workers)} Workers"
        )

        return results

    async def shutdown(self) -> None:
        """优雅关闭所有 Worker。

        发送 shutdown 命令给所有 Worker，等待正常退出。
        超时后强制 terminate 所有残留进程。
        """
        logger.info("SkillProcessPool: 正在关闭所有 Worker")

        # 取消在途的自动替换任务，防止关停竞态下在 _workers.clear()
        # 之后派生出无人终止的孤儿 Worker
        for task in list(self._bg_tasks):
            task.cancel()
        if self._bg_tasks:
            await asyncio.gather(*self._bg_tasks, return_exceptions=True)

        # 并发发送 shutdown
        shutdown_tasks = []
        for worker in list(self._workers):
            task = asyncio.create_task(
                self._graceful_shutdown_worker(worker)
            )
            shutdown_tasks.append(task)

        if shutdown_tasks:
            done, pending = await asyncio.wait(shutdown_tasks, timeout=10.0)
            for task in pending:
                task.cancel()

        # 强制终止仍有残留的 Worker
        for worker in list(self._workers):
            if worker.is_alive:
                logger.warning(
                    f"Worker-{worker.worker_id} (PID={worker.pid}) "
                    f"未响应 shutdown，强制终止"
                )
                await self._terminate_worker(worker)

        try:
            async with self._lock:
                self._workers.clear()
                self._busy_workers.clear()
                self._worker_freed.set()
                self._started = False
        except RuntimeError:
            # 跨事件循环（启动时创建的事件循环已关闭，Application.shutdown
            # 在 asyncio.run() 的新循环中执行）：asyncio.Lock/Event 绑定旧循环
            # 不可用。Worker 进程此时已被强制终止，直接清理状态即可。
            self._workers.clear()
            self._busy_workers.clear()
            self._started = False

        logger.info("SkillProcessPool: 已关闭")

    # ── 扩缩容接口 ────────────────────────────────────────────────

    async def scale_up(self, n: int = 1) -> int:
        """增加 n 个 Worker（上限 max_workers）。

        Args:
            n: 要增加的 Worker 数量

        Returns:
            实际增加的 Worker 数量
        """
        added = 0
        async with self._lock:
            current = len(self._workers)
            can_add = min(n, self._max_workers - current)
            if can_add <= 0:
                logger.info(
                    f"scale_up: 已达上限 ({current}/{self._max_workers})，跳过"
                )
                return 0

            tasks = [self._spawn_worker() for _ in range(can_add)]
            new_workers = await asyncio.gather(*tasks)
            self._workers.extend(new_workers)
            added = len(new_workers)

        logger.info(
            f"scale_up: 新增 {added} 个 Worker "
            f"（当前 {len(self._workers)}/{self._max_workers}）"
        )
        return added

    async def scale_down(self, n: int = 1) -> int:
        """减少 n 个 Worker（下线空闲 Worker，下限 1）。

        Args:
            n: 要减少的 Worker 数量

        Returns:
            实际减少的 Worker 数量
        """
        removed = 0
        async with self._lock:
            # 找出空闲 Worker
            idle = [w for w in self._workers if not w.busy and w.is_alive]
            # 保留至少 1 个 Worker
            can_remove = min(n, len(idle), len(self._workers) - 1)
            if can_remove <= 0:
                logger.info("scale_down: 无可下线空闲 Worker")
                return 0

            to_remove = idle[:can_remove]
            for w in to_remove:
                await self._terminate_worker(w)
                self._workers.remove(w)
                self._busy_workers.discard(w)
            removed = len(to_remove)

        logger.info(
            f"scale_down: 下线 {removed} 个 Worker "
            f"（当前 {len(self._workers)}/{self._max_workers}）"
        )
        return removed

    def get_worker_count(self) -> int:
        """当前活跃 Worker 数。

        Returns:
            Worker 总数（含繁忙和空闲）
        """
        return len(self._workers)

    def get_idle_worker_count(self) -> int:
        """当前空闲 Worker 数。

        Returns:
            空闲（不繁忙且存活）的 Worker 数
        """
        return sum(1 for w in self._workers if not w.busy and w.is_alive)

    # ── 内部方法 ──────────────────────────────────────────────────

    async def _graceful_shutdown_worker(self, worker: _WorkerHandle) -> None:
        """优雅关闭单个 Worker。

        发送 shutdown 命令，等待进程自然退出。
        超时后由上层调用 terminate。

        Args:
            worker: 要关闭的 Worker 句柄
        """
        try:
            await self._communicate(worker, {"cmd": "shutdown"}, timeout=5.0)
        except Exception:
            pass
        if worker.is_alive:
            try:
                await asyncio.wait_for(worker.process.wait(), timeout=3.0)
            except asyncio.TimeoutError:
                pass

    # ── 内部方法 ──────────────────────────────────────────────────

    async def _ensure_started(self) -> None:
        """Lazy start：首次请求时派生 Worker。"""
        if self._started:
            return

        async with self._lock:
            if self._started:
                return

            logger.debug(
                f"SkillProcessPool: 首次请求，启动 {self._max_workers} 个 Worker"
            )

            tasks = [self._spawn_worker() for _ in range(self._max_workers)]
            self._workers = await asyncio.gather(*tasks)
            self._started = True

            logger.info(
                f"SkillProcessPool: 已就绪 ({len(self._workers)} Workers)"
            )

    async def _spawn_worker(self) -> _WorkerHandle:
        """派生一个新的 Worker 进程。

        Returns:
            新 Worker 的句柄
        """
        worker_id = self._next_id
        self._next_id += 1

        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-c",
            _WORKER_BOOTSTRAP,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        handle = _WorkerHandle(worker_id, proc)
        logger.debug(f"Worker-{worker_id} 已启动 (PID={proc.pid})")
        return handle

    async def _acquire_worker(self) -> _WorkerHandle | None:
        """获取一个可用的 Worker（轮询分发 + 排队等待）。

        策略：
        1. 轮询选择第一个存活且空闲的 Worker
        2. 若全忙且未达上限，创建新 Worker
        3. 若全忙且已达上限，等待空闲 Worker

        Returns:
            Worker 句柄，无可用 Worker 时返回 None
        """
        while True:
            async with self._lock:
                # 每轮扫描前先清除唤醒事件：_release_worker 先置 busy=False 再 set()，
                # 因此若 set() 已发生，下面的扫描必能看到空闲 Worker；
                # 若扫描全忙，之后到达的 set() 不会被误清（missed-wakeup 防护）
                self._worker_freed.clear()
                # 清理已退出的非繁忙 Worker
                self._workers = [w for w in self._workers if w.is_alive or w.busy]

                # 轮询选择空闲 Worker
                for _ in range(len(self._workers)):
                    if not self._workers:
                        break
                    idx = self._dispatch_index % len(self._workers)
                    self._dispatch_index += 1
                    worker = self._workers[idx]
                    if worker.is_alive and not worker.busy:
                        worker.busy = True
                        self._busy_workers.add(worker)
                        worker.last_active = time.time()
                        return worker

                # 全忙但未达上限 → 创建新 Worker
                if len(self._workers) < self._max_workers:
                    try:
                        new_worker = await self._spawn_worker()
                        new_worker.busy = True
                        self._busy_workers.add(new_worker)
                        self._workers.append(new_worker)
                        return new_worker
                    except Exception as e:
                        logger.error(f"创建新 Worker 失败: {e}")
                        return None

                # 检查是否所有 Worker 都已退出
                alive = [w for w in self._workers if w.is_alive]
                if not alive:
                    logger.warning("所有 Worker 不可用，尝试重新创建")
                    for w in list(self._workers):
                        await self._terminate_worker(w)
                    self._workers.clear()
                    self._busy_workers.clear()
                    try:
                        new_worker = await self._spawn_worker()
                        new_worker.busy = True
                        self._busy_workers.add(new_worker)
                        self._workers.append(new_worker)
                        return new_worker
                    except Exception as e:
                        logger.error(f"创建新 Worker 失败: {e}")
                        return None

            # 全忙且已达上限 → 等待空闲（事件已在锁内清除，不会丢失唤醒）
            try:
                await asyncio.wait_for(self._worker_freed.wait(), timeout=30.0)
            except asyncio.TimeoutError:
                logger.warning("等待空闲 Worker 超时")
                return None

    async def _release_worker(self, worker: _WorkerHandle) -> None:
        """释放一个 Worker，标记为空闲。

        Args:
            worker: 要释放的 Worker 句柄
        """
        worker.busy = False
        worker.last_active = time.time()
        self._busy_workers.discard(worker)
        self._worker_freed.set()

    async def _communicate(
        self,
        worker: _WorkerHandle,
        cmd: dict[str, Any],
        timeout: float,
    ) -> dict[str, Any]:
        """与 Worker 进行一次请求-响应通信。

        Args:
            worker: 目标 Worker 句柄
            cmd: 要发送的 JSON 命令
            timeout: 超时秒数

        Returns:
            Worker 返回的 JSON 响应

        Raises:
            asyncio.TimeoutError: 超时
            ConnectionError: Worker 进程已退出或管道异常
        """
        if not worker.is_alive:
            raise ConnectionError(f"Worker-{worker.worker_id} 已退出")

        # 发送命令
        payload = (json.dumps(cmd, ensure_ascii=False) + "\n").encode("utf-8")
        if worker.process.stdin is None:
            raise ConnectionError(f"Worker-{worker.worker_id} stdin is None (PIPE not used)")
        worker.process.stdin.write(payload)
        await worker.process.stdin.drain()

        # 读取响应（一行 JSON）
        try:
            if worker.process.stdout is None:
                raise ConnectionError(f"Worker-{worker.worker_id} stdout is None (PIPE not used)")
            response_line = await asyncio.wait_for(
                worker.process.stdout.readline(),
                timeout=timeout,
            )
        except asyncio.TimeoutError:
            raise

        if not response_line:
            # Worker 意外退出，尝试获取 stderr
            stderr_text = await self._read_stderr_async(worker, timeout=2.0)
            exit_code = worker.process.returncode
            return {
                "ok": False,
                "error": "WorkerCrashed",
                "stderr": (
                    stderr_text
                    or f"Worker 异常退出 (exit_code={exit_code})"
                ),
            }

        # 解析响应
        try:
            result = json.loads(response_line.decode("utf-8", errors="replace"))
        except json.JSONDecodeError:
            return {
                "ok": False,
                "error": "InvalidResponse",
                "stderr": f"Worker 返回了非 JSON 输出: {response_line!r}",
            }

        # 尝试读取 stderr（非阻塞）
        stderr_text = await self._read_stderr_async(worker, timeout=0.5)

        # 如果 result 已经是错误，合并 stderr
        if not result.get("ok") and stderr_text:
            result["stderr"] = (result.get("stderr", "") + "\n" + stderr_text).strip()

        # Worker 进程已退出 — 崩溃检测
        if not worker.is_alive:
            if result.get("ok"):
                # 执行成功但进程随后退出（非预期），标记为崩溃
                if stderr_text:
                    result["ok"] = False
                    result["error"] = result.get("error", "WorkerCrashed")
                    result["stderr"] = (
                        result.get("stderr", "") + "\n" + stderr_text
                    ).strip()
            # 已返回错误，补充 stderr
            elif stderr_text:
                result["stderr"] = (
                    result.get("stderr", "") + "\n" + stderr_text
                ).strip()

        return result

    @staticmethod
    async def _read_stderr_async(
        worker: _WorkerHandle, timeout: float = 2.0
    ) -> str:
        """异步读取 Worker 的 stderr 输出。

        Args:
            worker: Worker 句柄
            timeout: 读取超时秒数

        Returns:
            stderr 文本，无内容时返回空字符串
        """
        try:
            if worker.process.stderr is None:
                return ""
            data = await asyncio.wait_for(
                worker.process.stderr.read(), timeout=timeout
            )
            return data.decode("utf-8", errors="replace").strip()
        except (asyncio.TimeoutError, asyncio.CancelledError, Exception):
            return ""

    async def _terminate_worker(self, worker: _WorkerHandle) -> None:
        """终止一个 Worker 进程。

        Args:
            worker: 要终止的 Worker 句柄
        """
        if not worker.is_alive:
            return

        try:
            worker.process.terminate()
            try:
                await asyncio.wait_for(worker.process.wait(), timeout=3.0)
            except asyncio.TimeoutError:
                worker.process.kill()
                await asyncio.wait_for(worker.process.wait(), timeout=2.0)
        except Exception as e:
            logger.debug(f"终止 Worker-{worker.worker_id} 异常: {e}")

        logger.debug(f"Worker-{worker.worker_id} 已终止")

    async def _auto_replace(self, dead_worker: _WorkerHandle) -> None:
        """自动替换一个已退出的 Worker。

        Args:
            dead_worker: 已退出的 Worker 句柄（已从列表中移除）
        """
        # 持锁检查+追加，避免多个并发替换任务 TOCTOU 导致超过 max_workers；
        # shutdown 后 _started=False，不再派生孤儿 Worker
        async with self._lock:
            if not self._started or len(self._workers) >= self._max_workers:
                return

            try:
                new_worker = await self._spawn_worker()
                self._workers.append(new_worker)
                logger.info(
                    f"Worker 自动恢复: Worker-{dead_worker.worker_id} → "
                    f"Worker-{new_worker.worker_id} (PID={new_worker.pid})"
                )
            except Exception as e:
                logger.error(f"Worker 自动恢复失败: {e}")


# ── __main__：Worker 进程入口 ─────────────────────────────────────────
# 此入口在使用 `python -m core.skills.executor` 时触发。
# 当前使用内联 bootstrap 方式启动 Worker，此入口保留用于调试和备用。

if __name__ == "__main__":
    _worker_main_code = _WORKER_BOOTSTRAP
    # 注入到进程常量后由 bootstrap 接管
    compiled = compile(_worker_main_code, "<worker_bootstrap>", "exec")
    exec(compiled, {"__builtins__": __builtins__})
