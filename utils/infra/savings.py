"""
统一节省量核算模块

各压缩/卸载点注入统一核算，通过 Prometheus 暴露计量指标。

用法：
    from utils.infra.savings import collector, SavingsMeasurement

    # 在压缩点记录节省量
    collector.record(SavingsMeasurement(
        component="batch_budget",
        original_chars=50000,
        delivered_chars=3000,
        saved_chars=47000,
        strategy="greedy_offload",
    ))

    # 查询累计节省量
    total = collector.total_saved("batch_budget")  # 47000
"""

import threading
import time
from dataclasses import dataclass, field


@dataclass
class SavingsMeasurement:
    """单次节省量记录

    Attributes:
        component: 组件名 — pipeline / batch_budget / read_gate / micro_compact
        original_chars: 原始字符数
        delivered_chars: 交付字符数
        saved_chars: 节省字符数
        strategy: 策略名 — json_minifier / greedy_offload / hash_dedup / cache_ttl / headtail
        timestamp: 记录时间戳（秒）
    """
    component: str
    original_chars: int
    delivered_chars: int
    saved_chars: int
    strategy: str
    timestamp: float = field(default_factory=time.time)


class SavingsCollector:
    """全局节省量记录器（线程安全）

    收集各压缩/卸载点的节省量数据，提供按组件查询和汇总功能。
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._measurements: list[SavingsMeasurement] = []

    def record(self, measurement: SavingsMeasurement) -> None:
        """记录一次节省量"""
        with self._lock:
            self._measurements.append(measurement)

    def total_saved(self, component: str | None = None) -> int:
        """查询累计节省字符数

        Args:
            component: 组件名，为 None 时返回所有组件合计

        Returns:
            累计节省字符数
        """
        with self._lock:
            if component is None:
                return sum(m.saved_chars for m in self._measurements)
            return sum(m.saved_chars for m in self._measurements if m.component == component)

    def total_original(self, component: str | None = None) -> int:
        """查询累计原始字符数

        Args:
            component: 组件名，为 None 时返回所有组件合计

        Returns:
            累计原始字符数
        """
        with self._lock:
            if component is None:
                return sum(m.original_chars for m in self._measurements)
            return sum(m.original_chars for m in self._measurements if m.component == component)

    def get_measurements(self, component: str | None = None) -> list[SavingsMeasurement]:
        """获取记录列表

        Args:
            component: 组件名，为 None 时返回所有记录

        Returns:
            记录列表（副本，线程安全）
        """
        with self._lock:
            if component is None:
                return list(self._measurements)
            return [m for m in self._measurements if m.component == component]

    def reset(self) -> None:
        """重置所有记录（用于测试）"""
        with self._lock:
            self._measurements.clear()

    def summary(self) -> str:
        """生成汇总字符串

        格式示例：
            [Savings] pipeline: 12.3K chars (78%), batch_budget: 45.1K chars (30%), total: 57.4K chars
        """
        with self._lock:
            if not self._measurements:
                return "[Savings] (no data)"

            # 按组件分组统计
            comp_stats: dict = {}
            for m in self._measurements:
                if m.component not in comp_stats:
                    comp_stats[m.component] = {"saved": 0, "original": 0}
                comp_stats[m.component]["saved"] += m.saved_chars
                comp_stats[m.component]["original"] += m.original_chars

            parts = []
            for comp, stats in sorted(comp_stats.items()):
                saved = stats["saved"]
                original = stats["original"]
                ratio = (saved / original * 100) if original > 0 else 0.0
                parts.append(f"{comp}: {_format_chars(saved)} ({ratio:.0f}%)")

            total_saved = sum(stats["saved"] for stats in comp_stats.values())
            total_original = sum(stats["original"] for stats in comp_stats.values())
            total_ratio = (total_saved / total_original * 100) if total_original > 0 else 0.0
            parts.append(f"total: {_format_chars(total_saved)} ({total_ratio:.0f}%)")

            return f"[Savings] {', '.join(parts)}"


def _format_chars(chars: int) -> str:
    """格式化字符数为可读字符串（12.3K / 45.1M）"""
    if chars >= 1_000_000:
        return f"{chars / 1_000_000:.1f}M"
    if chars >= 1_000:
        return f"{chars / 1_000:.1f}K"
    return str(chars)


# 模块级单例
collector = SavingsCollector()
