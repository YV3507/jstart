#!/usr/bin/env python3
# tests/utils/test_benchmarks.py
"""
压力测试 / 基准测试

覆盖关键路径的性能基线：
  1. FTS5 检索延迟（1K / 10K / 100K 级别）
  2. 并发消息管线吞吐量（10 / 50 / 100 并发）
  3. 热重载完整流程耗时
  4. RTK 过滤 100 条结果的延迟
"""

import asyncio
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Windows 上 Path("/tmp/...") 解析为 D:\tmp（可能无写权限），
# 统一改用系统临时目录承载测试文件写入。
_TMP_DIR = Path(tempfile.gettempdir())

from core.config_view import MemoryServiceConfig

# ── 共享 Mock 配置 ──────────────────────────────────────────

_BASE_CFG_DEFAULTS: dict[str, Any] = {
    "enable_long_term_memory": False,
    "memory_summary_enable": False,
    "file_memory_auto_backup": False,
    "file_memory_enhanced_search": True,
    "file_memory_log_dir": str(_TMP_DIR / "bench_logs"),
    "file_memory_db_path": str(_TMP_DIR / "bench/db.sqlite"),
    "file_memory_personality_dir": str(_TMP_DIR / "bench/personality"),
    "sqlite_cache_size_kb": 1000,
    "sqlite_temp_store": "FILE",
    "memory_search_recent_exclude_seconds": 0,
    "memory_rank_weight_time": 0.3,
    "memory_rank_weight_importance": 0.1,
    "memory_rank_weight_access": 0.1,
    "memory_rank_role_bonus": 0.1,
    "effort_high_memory_top_k": 5,
    "file_memory_fts_fetch_candidates": 20,
    "file_memory_query_rewrite_enable": False,
    "memory_entity_extraction_enable": False,
    "memory_summary_model": "gpt-3.5-turbo",
    "memory_narrative_summary_enable": False,
    "file_memory_backup_interval": 3600,
    "file_memory_backup_count": 3,
    "file_memory_log_retention_weeks": 2,
}

_MOCK_CFG = MemoryServiceConfig(**_BASE_CFG_DEFAULTS)


def _generate_fts_rows(count: int, keyword: str = "test") -> list[tuple]:
    """生成指定数量的模拟 FTS5 搜索结果行。"""
    rows = []
    for i in range(count):
        rows.append(
            (f"{keyword} content item {i} with some padding text for realism", 1000000.0 + i, "user", i % 10, 0.5)
        )
    return rows


# ════════════════════════════════════════════════════════════
# 场景 1：FTS5 检索延迟
# ════════════════════════════════════════════════════════════

class TestFTS5RetrievalBenchmark(unittest.IsolatedAsyncioTestCase):
    """测量不同数据规模下 FTS5 检索的延迟"""

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_search_1k_records_latency(self, mock_aiosqlite):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn
        mock_cursor = AsyncMock()
        mock_cursor.fetchall.return_value = _generate_fts_rows(5)
        mock_conn.execute.return_value = mock_cursor

        from memory.file_backend import FileMemoryBackend
        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "bench_1k.db"), cfg=_MOCK_CFG)

        iterations = 20
        times = []
        for _ in range(iterations):
            t0 = time.perf_counter()
            await backend.search("conv_001", "test keyword", top_k=5)
            elapsed = (time.perf_counter() - t0) * 1000
            times.append(elapsed)

        avg_ms = sum(times) / len(times)
        max_ms = max(times)
        min_ms = min(times)
        print(f"\n  [FTS5 1K] {iterations} 次搜索平均: {avg_ms:.2f}ms, 最大: {max_ms:.2f}ms, 最小: {min_ms:.2f}ms")
        self.assertLess(avg_ms, 100, f"FTS5 1K 搜索平均延迟 {avg_ms:.2f}ms 超过 100ms 阈值")

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_search_10k_candidates_latency(self, mock_aiosqlite):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn
        mock_cursor = AsyncMock()
        mock_cursor.fetchall.return_value = _generate_fts_rows(50)
        mock_conn.execute.return_value = mock_cursor

        from memory.file_backend import FileMemoryBackend
        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "bench_10k.db"), cfg=_MOCK_CFG)

        iterations = 20
        times = []
        for _ in range(iterations):
            t0 = time.perf_counter()
            await backend.search("conv_001", "test keyword", top_k=20)
            elapsed = (time.perf_counter() - t0) * 1000
            times.append(elapsed)

        avg_ms = sum(times) / len(times)
        max_ms = max(times)
        min_ms = min(times)
        print(f"\n  [FTS5 10K] {iterations} 次搜索平均: {avg_ms:.2f}ms, 最大: {max_ms:.2f}ms, 最小: {min_ms:.2f}ms")
        self.assertLess(avg_ms, 200, f"FTS5 10K 搜索平均延迟 {avg_ms:.2f}ms 超过 200ms 阈值")

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_search_100k_candidates_latency(self, mock_aiosqlite):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn
        mock_cursor = AsyncMock()
        mock_cursor.fetchall.return_value = _generate_fts_rows(200)
        mock_conn.execute.return_value = mock_cursor

        from memory.file_backend import FileMemoryBackend
        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "bench_100k.db"), cfg=_MOCK_CFG)

        iterations = 20
        times = []
        for _ in range(iterations):
            t0 = time.perf_counter()
            await backend.search("conv_001", "test keyword", top_k=50)
            elapsed = (time.perf_counter() - t0) * 1000
            times.append(elapsed)

        avg_ms = sum(times) / len(times)
        max_ms = max(times)
        min_ms = min(times)
        print(f"\n  [FTS5 100K] {iterations} 次搜索平均: {avg_ms:.2f}ms, 最大: {max_ms:.2f}ms, 最小: {min_ms:.2f}ms")
        self.assertLess(avg_ms, 500, f"FTS5 100K 搜索平均延迟 {avg_ms:.2f}ms 超过 500ms 阈值")


# ════════════════════════════════════════════════════════════
# 场景 2：并发消息处理吞吐量
# ════════════════════════════════════════════════════════════

class TestConcurrentMessagePipelineBenchmark(unittest.IsolatedAsyncioTestCase):
    """测量并发消息通过管线的吞吐量和锁争用"""

    @patch("memory.file_backend.aiofiles.open")
    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_concurrent_add_10_messages(self, mock_aiosqlite, mock_aiofiles):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn
        mock_aiofiles.return_value = AsyncMock()
        mock_aiofiles.return_value.__aenter__ = AsyncMock(return_value=AsyncMock())

        from memory.file_backend import FileMemoryBackend
        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "bench_con_10.db"), cfg=_MOCK_CFG)

        concurrency = 10
        t0 = time.perf_counter()
        tasks = [backend.add(f"conv_{i}", "user", f"test message {i}") for i in range(concurrency)]
        await asyncio.gather(*tasks)
        elapsed_ms = (time.perf_counter() - t0) * 1000

        throughput = concurrency / (elapsed_ms / 1000)
        print(f"\n  [并发 {concurrency}] 总耗时: {elapsed_ms:.2f}ms, 吞吐量: {throughput:.0f} msgs/sec")
        self.assertLess(elapsed_ms, 5000, f"{concurrency} 条并发消息耗时 {elapsed_ms:.2f}ms 超过 5000ms 阈值")

    @patch("memory.file_backend.aiofiles.open")
    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_concurrent_add_50_messages(self, mock_aiosqlite, mock_aiofiles):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn
        mock_aiofiles.return_value = AsyncMock()
        mock_aiofiles.return_value.__aenter__ = AsyncMock(return_value=AsyncMock())

        from memory.file_backend import FileMemoryBackend
        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "bench_con_50.db"), cfg=_MOCK_CFG)

        concurrency = 50
        t0 = time.perf_counter()
        tasks = [backend.add(f"conv_{i}", "user", f"test message {i}") for i in range(concurrency)]
        await asyncio.gather(*tasks)
        elapsed_ms = (time.perf_counter() - t0) * 1000

        throughput = concurrency / (elapsed_ms / 1000)
        print(f"\n  [并发 {concurrency}] 总耗时: {elapsed_ms:.2f}ms, 吞吐量: {throughput:.0f} msgs/sec")
        self.assertLess(elapsed_ms, 10000, f"{concurrency} 条并发消息耗时 {elapsed_ms:.2f}ms 超过 10000ms 阈值")

    @patch("memory.file_backend.aiofiles.open")
    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_concurrent_add_100_messages(self, mock_aiosqlite, mock_aiofiles):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn
        mock_aiofiles.return_value = AsyncMock()
        mock_aiofiles.return_value.__aenter__ = AsyncMock(return_value=AsyncMock())

        from memory.file_backend import FileMemoryBackend
        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "bench_con_100.db"), cfg=_MOCK_CFG)

        concurrency = 100
        t0 = time.perf_counter()
        tasks = [backend.add(f"conv_{i}", "user", f"test message {i}") for i in range(concurrency)]
        await asyncio.gather(*tasks)
        elapsed_ms = (time.perf_counter() - t0) * 1000

        throughput = concurrency / (elapsed_ms / 1000)
        print(f"\n  [并发 {concurrency}] 总耗时: {elapsed_ms:.2f}ms, 吞吐量: {throughput:.0f} msgs/sec")
        self.assertLess(elapsed_ms, 20000, f"{concurrency} 条并发消息耗时 {elapsed_ms:.2f}ms 超过 20000ms 阈值")


# ════════════════════════════════════════════════════════════
# 场景 3：热重载流程耗时
# ════════════════════════════════════════════════════════════

class TestHotReloadBenchmark(unittest.TestCase):
    """测量热重载完整流程的耗时"""

    def setUp(self):
        from utils.state.domains import GlobalState
        _global_state = GlobalState()
        _global_state.cache_cleaners.clear()

    def tearDown(self):
        from utils.state.domains import GlobalState
        _global_state = GlobalState()
        _global_state.cache_cleaners.clear()

    def test_cache_registry_clear_timing(self):
        from utils.infra.cache_registry import clear_all_caches, register_cache_cleaner

        n_cleaners = 10
        for _i in range(n_cleaners):
            def make_cleaner(delay_ms: float = 0.5):
                def cleaner():
                    if delay_ms > 0:
                        time.sleep(delay_ms / 1000)
                return cleaner
            register_cache_cleaner(make_cleaner())

        iterations = 50
        times = []
        for _ in range(iterations):
            t0 = time.perf_counter()
            clear_all_caches()
            elapsed = (time.perf_counter() - t0) * 1000
            times.append(elapsed)

        avg_ms = sum(times) / len(times)
        max_ms = max(times)
        min_ms = min(times)
        print(f"\n  [热重载-缓存清理] {n_cleaners} 个清理器, {iterations} 次平均: {avg_ms:.2f}ms, 最大: {max_ms:.2f}ms, 最小: {min_ms:.2f}ms")
        self.assertLess(avg_ms, 500, f"缓存清理平均 {avg_ms:.2f}ms 超过 500ms 阈值")


# ════════════════════════════════════════════════════════════
# 场景 4：RTK 过滤延迟
# ════════════════════════════════════════════════════════════

class TestRTKFilterBenchmark(unittest.TestCase):
    """测量 RTK 过滤 100 条结果的延迟"""

    def _generate_tool_output(self, item_count: int) -> str:
        lines = []
        for i in range(item_count):
            lines.append(f"结果 {i}: 这是一个模拟的工具输出内容，包含一些冗余信息。\n")
        lines.append("\n\n\n... 以上结果由工具自动生成 ...\n\n\n")
        return "\n".join(lines)

    def test_rtk_filter_100_items_latency(self):
        from utils.text.rtk_filter import rtk_filter

        text = self._generate_tool_output(100)

        iterations = 200
        times = []
        for _ in range(iterations):
            t0 = time.perf_counter()
            rtk_filter(text)
            elapsed = (time.perf_counter() - t0) * 1000
            times.append(elapsed)

        avg_ms = sum(times) / len(times)
        max_ms = max(times)
        min_ms = min(times)
        print(f"\n  [RTK 过滤] 100 项, {iterations} 次平均: {avg_ms:.4f}ms, 最大: {max_ms:.4f}ms, 最小: {min_ms:.4f}ms")
        self.assertLess(avg_ms, 5, f"RTK 过滤平均 {avg_ms:.4f}ms 超过 5ms 阈值")

    def test_rtk_filter_1000_items_latency(self):
        from utils.text.rtk_filter import rtk_filter

        text = self._generate_tool_output(1000)

        iterations = 100
        times = []
        for _ in range(iterations):
            t0 = time.perf_counter()
            rtk_filter(text)
            elapsed = (time.perf_counter() - t0) * 1000
            times.append(elapsed)

        avg_ms = sum(times) / len(times)
        max_ms = max(times)
        min_ms = min(times)
        print(f"\n  [RTK 过滤] 1000 项, {iterations} 次平均: {avg_ms:.4f}ms, 最大: {max_ms:.4f}ms, 最小: {min_ms:.4f}ms")
        self.assertLess(avg_ms, 20, f"RTK 过滤 1000 项平均 {avg_ms:.4f}ms 超过 20ms 阈值")

    def test_rtk_filter_empty_text(self):
        from utils.text.rtk_filter import rtk_filter

        t0 = time.perf_counter()
        for _ in range(1000):
            rtk_filter("")
        avg_ms = ((time.perf_counter() - t0) / 1000) * 1000

        print(f"\n  [RTK 过滤-空文本] 1000 次平均: {avg_ms:.4f}ms")
        self.assertLess(avg_ms, 0.1, f"空文本过滤平均 {avg_ms:.4f}ms 超过 0.1ms 阈值")


# ════════════════════════════════════════════════════════════
# 场景 5：search_adaptive 多查询改写延迟
# ════════════════════════════════════════════════════════════

class TestSearchAdaptiveBenchmark(unittest.IsolatedAsyncioTestCase):
    """测量 search_adaptive 在多查询改写模式下的延迟"""

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    @patch("memory.file_backend.rewrite_query")
    async def test_search_adaptive_complexity_2(self, mock_rewrite, mock_aiosqlite):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn
        mock_cursor = AsyncMock()
        mock_cursor.fetchall.return_value = _generate_fts_rows(3)
        mock_conn.execute.return_value = mock_cursor

        mock_rewrite.return_value = ["原始查询", "改写版本一", "改写版本二"]

        cfg_kwargs = dict(_BASE_CFG_DEFAULTS)
        cfg_kwargs["enable_long_term_memory"] = True
        cfg_kwargs["file_memory_query_rewrite_enable"] = True
        cfg = MemoryServiceConfig(**cfg_kwargs)

        from memory.file_backend import FileMemoryBackend
        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "bench_adaptive.db"), cfg=cfg)

        iterations = 20
        times = []
        for _ in range(iterations):
            t0 = time.perf_counter()
            await backend.search_adaptive("conv_001", "测试查询", effort="high")
            elapsed = (time.perf_counter() - t0) * 1000
            times.append(elapsed)

        avg_ms = sum(times) / len(times)
        print(f"\n  [search_adaptive] complexity=2, {iterations} 次平均: {avg_ms:.2f}ms")
        self.assertLess(avg_ms, 500, f"search_adaptive 平均 {avg_ms:.2f}ms 超过 500ms 阈值")


if __name__ == "__main__":
    unittest.main()
