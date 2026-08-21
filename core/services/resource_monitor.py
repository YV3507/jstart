# core/services/resource_monitor.py
"""
资源监控（内存 / CPU / 磁盘 IO / 机器人断线告警）

周期性检查四类风险：
  1. 系统内存使用率超阈值 → ERROR 告警（附带 jstart 自身 RSS 与 Top 内存进程）
  2. 系统 CPU 使用率超阈值 → ERROR 告警（附带 Top 内存进程供参考）
  3. 系统磁盘 IO 速率超阈值 → ERROR 告警（附带 Top IO 进程，尽力而为）
  4. 已注册的机器人断线持续超过阈值未恢复 → ERROR 告警（WebSocket 异常）

告警带状态去重：同一状态（内存超限 / CPU 超限 / IO 超限 / 某 bot 断线）至少间隔
冷却期才重复告警，避免每次轮询刷屏；状态恢复（指标回落 / bot 重连）时记录 INFO
恢复日志并重置状态。

非 sudo 权限说明：系统内存 / CPU / 磁盘 IO 均读全局 /proc 接口，普通用户可读；
Top IO 进程依赖进程级 /proc/<pid>/io，仅属主与 root 可读，其他用户进程读取失败
（PermissionError）时自动跳过，属于尽力而为的定位辅助。
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

try:
    import psutil
except ImportError:  # 无 psutil 时降级：仅保留断线监控，其余检查静默跳过
    psutil = None

from utils.infra.logger import logger

CHECK_INTERVAL: float = 60.0
"""检查周期（秒）"""

MEMORY_ALERT_PERCENT: float = 85.0
"""系统内存告警阈值（%）。持续超过该值说明存在内存压力，需排查泄漏/堆积。"""

CPU_ALERT_PERCENT: float = 95.0
"""系统 CPU 告警阈值（%）。持续接近满载说明有进程陷入循环或高负载任务。"""

DISK_IO_ALERT_MBPS: float = 50.0
"""系统磁盘 IO 告警阈值（MB/s，读+写合计）。超过说明存在异常大量读写。"""

DISCONNECT_ALERT_SECONDS: float = 300.0
"""机器人断线持续该时长仍未恢复才告警（秒），避免瞬时抖动误报。"""

ALERT_COOLDOWN: float = 600.0
"""同一状态重复告警的最小间隔（秒）。"""

RSS_GROWTH_ALERT_MB: float = 500.0
"""jstart 自身 RSS 相对启动基线的异常增长告警阈值（MB），用于识别进程内泄漏。"""

TOP_PROCESS_COUNT: int = 5
"""告警时附带的 Top 进程数量，辅助定位资源占用方。"""

TOP_IO_PROCESS_COUNT: int = 5
"""磁盘 IO 告警时附带的 Top IO 进程数量（尽力而为，非属主进程自动跳过）。"""


class ResourceMonitor:
    """周期性资源检查器，由 Application 在启动钩子中 start、关闭时 stop。"""

    def __init__(
        self,
        interval: float = CHECK_INTERVAL,
        memory_alert_percent: float = MEMORY_ALERT_PERCENT,
        cpu_alert_percent: float = CPU_ALERT_PERCENT,
        disk_io_alert_mbps: float = DISK_IO_ALERT_MBPS,
        disconnect_alert_seconds: float = DISCONNECT_ALERT_SECONDS,
        alert_cooldown: float = ALERT_COOLDOWN,
        rss_growth_alert_mb: float = RSS_GROWTH_ALERT_MB,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.interval = interval
        self.memory_alert_percent = memory_alert_percent
        self.cpu_alert_percent = cpu_alert_percent
        self.disk_io_alert_mbps = disk_io_alert_mbps
        self.disconnect_alert_seconds = disconnect_alert_seconds
        self.alert_cooldown = alert_cooldown
        self.rss_growth_alert_mb = rss_growth_alert_mb
        self._clock = clock

        self._task: asyncio.Task[Any] | None = None
        # 内存告警状态：是否处于告警态 + 上次告警时间
        self._memory_alerted = False
        self._memory_alert_at = 0.0
        # CPU 告警状态
        self._cpu_alerted = False
        self._cpu_alert_at = 0.0
        # 磁盘 IO 告警状态 + 上次采样（用于计算速率）
        self._disk_io_alerted = False
        self._disk_io_alert_at = 0.0
        self._last_io_sample: tuple[float, int, int] | None = None
        # jstart 自身 RSS 监控：启动基线 + 告警状态
        self._baseline_rss: float | None = None
        self._rss_alerted = False
        self._rss_alert_at = 0.0
        # 断线状态：self_id -> 断线时间戳；self_id -> 上次断线告警时间戳
        self._disconnects: dict[str, float] = {}
        self._disconnect_alerted: dict[str, float] = {}

    # ── 生命周期 ──────────────────────────────────────────────

    async def start(self) -> None:
        """启动检查循环（幂等）。"""
        if self._task is not None and not self._task.done():
            return
        self._task = asyncio.create_task(self._check_loop())
        logger.info("资源监控已启动")

    async def stop(self) -> None:
        """停止检查循环（幂等）。"""
        if self._task is None:
            return
        self._task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._task
        self._task = None
        logger.info("资源监控已停止")

    # ── 断线状态注册（由 Application 的 bot 连接回调调用）────

    def register_disconnect(self, self_id: str) -> None:
        """记录机器人断线时间。"""
        now = self._clock()
        self._disconnects.setdefault(self_id, now)

    def clear_disconnect(self, self_id: str) -> None:
        """清除断线记录（机器人重连成功时调用）。"""
        if self_id in self._disconnects:
            logger.info(f"机器人 {self_id} 已重连，断线告警解除")
        self._disconnects.pop(self_id, None)
        self._disconnect_alerted.pop(self_id, None)

    # ── 检查逻辑 ─────────────────────────────────────────────

    async def _check_loop(self) -> None:
        while True:
            try:
                self._check_memory()
                self._check_process_memory()
                self._check_cpu()
                self._check_disk_io()
                self._check_disconnects()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.warning(f"资源监控检查异常: {type(e).__name__}: {e}")
            await asyncio.sleep(self.interval)

    def _check_memory(self) -> None:
        if psutil is None:
            return
        now = self._clock()
        percent = psutil.virtual_memory().percent
        rss_mb = psutil.Process().memory_info().rss / (1024 * 1024)

        if percent >= self.memory_alert_percent:
            if not self._memory_alerted or now - self._memory_alert_at >= self.alert_cooldown:
                top = self._top_processes(TOP_PROCESS_COUNT)
                top_desc = ", ".join(f"{name}[{pid}] {rss:.0f}MB" for name, pid, rss in top) or "不可用"
                logger.error(
                    f"内存告警: 系统内存使用率 {percent:.1f}% ≥ {self.memory_alert_percent:.0f}%，"
                    f"jstart RSS {rss_mb:.0f}MB，Top{len(top)} 进程: {top_desc}"
                )
                self._memory_alerted = True
                self._memory_alert_at = now
        else:
            if self._memory_alerted:
                logger.info(f"内存恢复: 系统内存使用率回落至 {percent:.1f}%")
            self._memory_alerted = False

    def _check_process_memory(self) -> None:
        """检查 jstart 自身 RSS 相对启动基线的增长，识别进程内内存泄漏。"""
        if psutil is None:
            return
        now = self._clock()
        rss_mb = psutil.Process().memory_info().rss / (1024 * 1024)

        if self._baseline_rss is None:
            self._baseline_rss = rss_mb  # 首次检查记录基线
            return

        growth_mb = rss_mb - self._baseline_rss
        if growth_mb >= self.rss_growth_alert_mb:
            if not self._rss_alerted or now - self._rss_alert_at >= self.alert_cooldown:
                logger.error(
                    f"jstart 自身内存异常增长: RSS {rss_mb:.0f}MB（基线 {self._baseline_rss:.0f}MB，"
                    f"增长 {growth_mb:.0f}MB ≥ {self.rss_growth_alert_mb:.0f}MB），疑似进程内内存泄漏"
                )
                self._rss_alerted = True
                self._rss_alert_at = now
        else:
            self._rss_alerted = False

    def _top_processes(self, count: int) -> list[tuple[str, int, float]]:
        """按 RSS 降序返回 Top N 进程快照（name, pid, rss_mb）。任何异常返回空列表。"""
        if psutil is None:
            return []
        try:
            procs = []
            for proc in psutil.process_iter(["name", "pid", "memory_info"]):
                try:
                    info = proc.info
                    if info.get("memory_info") is None:
                        continue
                    procs.append(
                        (info.get("name") or "?", info.get("pid") or 0, info["memory_info"].rss)
                    )
                except Exception:
                    continue
            procs.sort(key=lambda x: x[2], reverse=True)
            return [(name, pid, rss / (1024 * 1024)) for name, pid, rss in procs[:count]]
        except Exception:
            return []

    def _check_cpu(self) -> None:
        """系统 CPU 使用率超阈值告警（附带 Top 内存进程供参考）。"""
        if psutil is None:
            return
        now = self._clock()
        # psutil 基于两次调用间隔计算，首轮可能返回 0，属正常
        percent = psutil.cpu_percent()

        if percent >= self.cpu_alert_percent:
            if not self._cpu_alerted or now - self._cpu_alert_at >= self.alert_cooldown:
                top = self._top_processes(TOP_PROCESS_COUNT)
                top_desc = ", ".join(f"{name}[{pid}] {rss:.0f}MB" for name, pid, rss in top) or "不可用"
                logger.error(
                    f"CPU 告警: 系统 CPU 使用率 {percent:.1f}% ≥ {self.cpu_alert_percent:.0f}%，"
                    f"可能存在进程陷入循环，Top{len(top)} 内存进程: {top_desc}"
                )
                self._cpu_alerted = True
                self._cpu_alert_at = now
        else:
            if self._cpu_alerted:
                logger.info(f"CPU 恢复: 系统 CPU 使用率回落至 {percent:.1f}%")
            self._cpu_alerted = False

    def _check_disk_io(self) -> None:
        """系统磁盘 IO 速率（读+写 BPS）超阈值告警（附带 Top IO 进程，尽力而为）。"""
        if psutil is None:
            return
        now = self._clock()
        counters = psutil.disk_io_counters()
        if counters is None:
            return
        read_bytes, write_bytes = counters.read_bytes, counters.write_bytes

        if self._last_io_sample is None:
            self._last_io_sample = (now, read_bytes, write_bytes)  # 首个采样仅作基线
            return
        last_time, last_read, last_write = self._last_io_sample
        self._last_io_sample = (now, read_bytes, write_bytes)

        elapsed = now - last_time
        if elapsed <= 0:
            return
        total_mbps = ((read_bytes - last_read) + (write_bytes - last_write)) / elapsed / (1024 * 1024)

        if total_mbps >= self.disk_io_alert_mbps:
            if not self._disk_io_alerted or now - self._disk_io_alert_at >= self.alert_cooldown:
                top = self._top_io_processes(TOP_IO_PROCESS_COUNT)
                top_desc = ", ".join(f"{name}[{pid}] {mb:.0f}MB" for name, pid, mb in top) or "不可用"
                logger.error(
                    f"磁盘 IO 告警: 系统磁盘读写 {total_mbps:.1f}MB/s ≥ {self.disk_io_alert_mbps:.0f}MB/s，"
                    f"可能存在异常大量读写，Top{len(top)} IO 进程: {top_desc}"
                )
                self._disk_io_alerted = True
                self._disk_io_alert_at = now
        else:
            if self._disk_io_alerted:
                logger.info(f"磁盘 IO 恢复: 系统磁盘读写回落至 {total_mbps:.1f}MB/s")
            self._disk_io_alerted = False

    def _top_io_processes(self, count: int) -> list[tuple[str, int, float]]:
        """按读写总字节数降序返回 Top N 进程（name, pid, total_mb）。

        进程级 /proc/<pid>/io 仅属主与 root 可读：非 sudo 下其他用户进程
        （如 NapCat/QQNT）读取时抛 PermissionError，此处自动跳过，
        因此本方法属于尽力而为的定位辅助，失败不影响系统级告警。
        """
        if psutil is None:
            return []
        try:
            procs = []
            for proc in psutil.process_iter(["name", "pid"]):
                try:
                    io = proc.io_counters()
                    if io is None:
                        continue
                    procs.append(
                        (
                            proc.info.get("name") or "?",
                            proc.info.get("pid") or 0,
                            io.read_bytes + io.write_bytes,
                        )
                    )
                except Exception:
                    continue  # PermissionError（非属主进程）等一律跳过
            procs.sort(key=lambda x: x[2], reverse=True)
            return [(name, pid, total / (1024 * 1024)) for name, pid, total in procs[:count]]
        except Exception:
            return []

    def _check_disconnects(self) -> None:
        now = self._clock()
        for self_id, since in list(self._disconnects.items()):
            elapsed = now - since
            if elapsed < self.disconnect_alert_seconds:
                continue
            # 首次达到阈值即告警；此后距上次告警超过冷却期才重复告警
            if (
                self_id not in self._disconnect_alerted
                or now - self._disconnect_alerted[self_id] >= self.alert_cooldown
            ):
                logger.error(
                    f"断线告警: 机器人 {self_id} 已断线 {int(elapsed)}s 未恢复，"
                    f"WebSocket 连接异常，请检查协议端状态"
                )
                self._disconnect_alerted[self_id] = now
