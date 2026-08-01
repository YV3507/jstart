#!/usr/bin/env python3
# tests/utils/test_savings.py
"""
测试 Token 节省量测量与收集（utils/infra/savings.py）

覆盖：
  - SavingsMeasurement 数据类创建与字段
  - SavingsCollector 记录、查询、汇总、重置
  - 线程安全 Lock 存在性验证
"""

import time

import pytest

from utils.infra.savings import SavingsCollector, SavingsMeasurement


@pytest.fixture
def collector():
    """每个测试使用新 collector 实例"""
    c = SavingsCollector()
    yield c


class TestSavingsMeasurement:
    def test_savings_measurement_creation(self):
        """创建数据类并验证字段"""
        m = SavingsMeasurement(
            component="pipeline",
            original_chars=50000,
            delivered_chars=3000,
            saved_chars=47000,
            strategy="greedy_offload",
        )
        assert m.component == "pipeline"
        assert m.original_chars == 50000
        assert m.delivered_chars == 3000
        assert m.saved_chars == 47000
        assert m.strategy == "greedy_offload"

    def test_savings_measurement_timestamp(self):
        """时间戳自动生成"""
        before = time.time()
        m = SavingsMeasurement(
            component="pipeline",
            original_chars=100,
            delivered_chars=50,
            saved_chars=50,
            strategy="json_minifier",
        )
        after = time.time()
        assert before <= m.timestamp <= after


class TestSavingsCollector:
    def test_collector_record(self, collector):
        """记录一次节省量"""
        m = SavingsMeasurement(
            component="pipeline",
            original_chars=50000,
            delivered_chars=3000,
            saved_chars=47000,
            strategy="greedy_offload",
        )
        collector.record(m)
        assert collector.total_saved() == 47000

    def test_collector_total_saved_all(self, collector):
        """查询全部累计节省量"""
        collector.record(SavingsMeasurement(
            component="pipeline", original_chars=1000, delivered_chars=200,
            saved_chars=800, strategy="json_minifier",
        ))
        collector.record(SavingsMeasurement(
            component="batch_budget", original_chars=2000, delivered_chars=500,
            saved_chars=1500, strategy="greedy_offload",
        ))
        assert collector.total_saved() == 800 + 1500

    def test_collector_total_saved_by_component(self, collector):
        """按组件查询"""
        collector.record(SavingsMeasurement(
            component="pipeline", original_chars=1000, delivered_chars=200,
            saved_chars=800, strategy="json_minifier",
        ))
        collector.record(SavingsMeasurement(
            component="batch_budget", original_chars=2000, delivered_chars=500,
            saved_chars=1500, strategy="greedy_offload",
        ))
        assert collector.total_saved("pipeline") == 800
        assert collector.total_saved("batch_budget") == 1500
        assert collector.total_saved("nonexistent") == 0

    def test_collector_total_original(self, collector):
        """查询原始量"""
        collector.record(SavingsMeasurement(
            component="pipeline", original_chars=1000, delivered_chars=200,
            saved_chars=800, strategy="json_minifier",
        ))
        collector.record(SavingsMeasurement(
            component="pipeline", original_chars=2000, delivered_chars=500,
            saved_chars=1500, strategy="greedy_offload",
        ))
        assert collector.total_original() == 3000
        assert collector.total_original("pipeline") == 3000

    def test_collector_get_measurements(self, collector):
        """获取记录列表"""
        m1 = SavingsMeasurement(
            component="pipeline", original_chars=100, delivered_chars=20,
            saved_chars=80, strategy="json_minifier",
        )
        m2 = SavingsMeasurement(
            component="batch_budget", original_chars=200, delivered_chars=50,
            saved_chars=150, strategy="greedy_offload",
        )
        collector.record(m1)
        collector.record(m2)

        all_ms = collector.get_measurements()
        assert len(all_ms) == 2

        pipeline_ms = collector.get_measurements("pipeline")
        assert len(pipeline_ms) == 1
        assert pipeline_ms[0].component == "pipeline"

    def test_collector_summary_format(self, collector):
        """汇总字符串格式正确"""
        collector.record(SavingsMeasurement(
            component="pipeline", original_chars=1000, delivered_chars=200,
            saved_chars=800, strategy="json_minifier",
        ))
        summary = collector.summary()
        assert summary.startswith("[Savings]")
        assert "pipeline: 800 (80%)" in summary
        assert "total: 800 (80%)" in summary

    def test_collector_summary_components(self, collector):
        """按组件分组汇总"""
        collector.record(SavingsMeasurement(
            component="pipeline", original_chars=1000, delivered_chars=200,
            saved_chars=800, strategy="json_minifier",
        ))
        collector.record(SavingsMeasurement(
            component="batch_budget", original_chars=2000, delivered_chars=500,
            saved_chars=1500, strategy="greedy_offload",
        ))
        summary = collector.summary()
        assert "pipeline" in summary
        assert "batch_budget" in summary
        assert "total: 2.3K" in summary

    def test_collector_summary_no_data(self, collector):
        """无数据时汇总返回 (no data)"""
        assert collector.summary() == "[Savings] (no data)"

    def test_collector_reset(self, collector):
        """重置后记录清空"""
        collector.record(SavingsMeasurement(
            component="pipeline", original_chars=100, delivered_chars=20,
            saved_chars=80, strategy="json_minifier",
        ))
        assert collector.total_saved() == 80
        collector.reset()
        assert collector.total_saved() == 0
        assert collector.get_measurements() == []

    def test_collector_thread_safety(self, collector):
        """验证 Lock 存在且支持 acquire/release 协议"""
        assert hasattr(collector, "_lock")
        assert callable(getattr(collector._lock, "acquire", None))
        assert callable(getattr(collector._lock, "release", None))
        # 验证 lock 能正常获取和释放
        acquired = collector._lock.acquire(blocking=False)
        if acquired:
            collector._lock.release()
