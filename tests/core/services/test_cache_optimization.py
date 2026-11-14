#!/usr/bin/env python3
# tests/utils/test_cache_optimization.py
"""
缓存优化功能全量测试

覆盖范围：
  1. AgentService 水位检测 (calc_water_level)
  2. AgentService 消息序列稳定化 (_sync_messages)
  3. AgentService 工具对回收 (_find_recyclable_pairs / _recycle_tool_pairs_if_needed)
  4. AgentService 工具结果卸载 (_tool_result_for_llm / _offload_result)
  5. 工具结果内联预览（_build_inline_preview；历史 _check_cumulative_offload 已删除）
  6. AgentService 压缩历史追踪 (CompactionHistoryEntry)
  7. GlobalState 压缩域 (_CompactionDomain)
  8. 缓存健康监控增强 (滑动窗口)
  9. 缓存穿透防护 (clear_compressed_session)
  10. 配置常量新字段
"""

import asyncio
import json
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


# =============================================================================
# 测试用配置
# =============================================================================

from core.config_view import AgentServiceConfig

MOCK_AGENT_CFG = AgentServiceConfig(
    agent_max_iterations=5,
    agent_timeout=30,
    agent_tool_timeout=10,
    # 水位管理
    water_level_green_ratio=0.50,
    water_level_yellow_ratio=0.70,
    context_window_size=1_000_000,
    # 自动压缩
    auto_compact_pct=80,
    compaction_backoff_limit=3,
    compaction_keep_msgs=10,
    # 工具结果卸载
    default_max_result_chars=5000,
    cumulative_offload_threshold=150000,
    # Agent 历史
    agent_history_max_msgs=50,
    compression_summary_temperature=0.3,
)


# =============================================================================
# 1. 水位检测测试
# =============================================================================

class TestWaterLevel:

    def test_green_below_50(self):
        """使用率 < 50% 时返回 green"""
        from core.services.agent import AgentService
        svc = AgentService(cfg=MOCK_AGENT_CFG)
        svc.last_prompt_tokens = 100_000  # 100K / 1000K = 10%
        level, score = svc._calc_water_level(MOCK_AGENT_CFG)
        assert level == svc.WATER_LEVEL_GREEN
        assert score == pytest.approx(0.10, abs=0.01)

    def test_yellow_50_to_70(self):
        """使用率在 70%-80% 时返回 yellow（yellow 阈值为 70%）"""
        from core.services.agent import AgentService
        svc = AgentService(cfg=MOCK_AGENT_CFG)
        svc.last_prompt_tokens = 750_000  # 750K / 1000K = 75%
        level, score = svc._calc_water_level(MOCK_AGENT_CFG)
        assert level == svc.WATER_LEVEL_YELLOW
        assert score == pytest.approx(0.75, abs=0.01)

    def test_red_above_80(self):
        """使用率 >= 80% 时返回 red"""
        from core.services.agent import AgentService
        svc = AgentService(cfg=MOCK_AGENT_CFG)
        svc.last_prompt_tokens = 850_000  # 850K / 1000K = 85%
        level, score = svc._calc_water_level(MOCK_AGENT_CFG)
        assert level == svc.WATER_LEVEL_RED
        assert score == pytest.approx(0.85, abs=0.01)

    def test_edge_yellow_boundary(self):
        """边界值测试：恰好 50% 和 70%"""
        from core.services.agent import AgentService
        svc = AgentService(cfg=MOCK_AGENT_CFG)
        # 恰好 50% → green
        svc.last_prompt_tokens = 500_000
        level, _ = svc._calc_water_level(MOCK_AGENT_CFG)
        assert level == svc.WATER_LEVEL_GREEN, "50% 应为 green"

        # 恰好 70% → yellow
        svc.last_prompt_tokens = 700_000
        level, _ = svc._calc_water_level(MOCK_AGENT_CFG)
        assert level == svc.WATER_LEVEL_YELLOW, "70% 应为 yellow"

    def test_zero_window_returns_green(self):
        """context_window_size <= 0 时始终返回 green"""
        from core.services.agent import AgentService
        svc = AgentService(cfg=MOCK_AGENT_CFG)
        svc.last_prompt_tokens = 999_999_999
        cfg = AgentServiceConfig(context_window_size=0)
        level, score = svc._calc_water_level(cfg)
        assert level == svc.WATER_LEVEL_GREEN
        assert score == 0.0


# =============================================================================
# 2. 消息序列稳定化测试
# =============================================================================

class TestSyncMessages:

    def test_system_prompt_first(self):
        """system 消息始终在首位"""
        from core.services.agent import agent_service
        msgs = [
            {"role": "user", "content": "hello"},
            {"role": "system", "content": "sys"},
            {"role": "assistant", "content": "hi"},
        ]
        result = agent_service._sync_messages(msgs, "conv_001")
        assert result[0]["role"] == "system"
        assert result[0]["content"] == "sys"

    def test_compressed_session_between_system_and_workspace(self):
        """有压缩摘要时，顺序为 [system][compressed][workspace]"""
        from core.services.agent import agent_service
        from utils.state.domains import GlobalState
        _gs = GlobalState()
        _gs.conversation_domain.context["conv_002"] = {
            "messages": [],
            "last_time": time.time(),
            "compressed_session": [{"role": "assistant", "content": "SUMMARY"}],
        }
        msgs = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "usr"},
        ]
        result = agent_service._sync_messages(msgs, "conv_002")
        assert len(result) == 3
        assert result[0]["role"] == "system"
        assert result[1]["content"] == "SUMMARY"
        assert result[2]["role"] == "user"
        # 清理
        del _gs.conversation_domain.context["conv_002"]

    def test_no_compressed_session(self):
        """无压缩摘要时，顺序为 [system][workspace]"""
        from core.services.agent import agent_service
        msgs = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "usr"},
        ]
        result = agent_service._sync_messages(msgs, "conv_003")
        assert len(result) == 2
        assert result[0]["role"] == "system"
        assert result[1]["role"] == "user"


# =============================================================================
# 3. 工具对回收测试
# =============================================================================

class TestFindRecyclablePairs:

    def test_finds_completed_pairs(self):
        """识别已完成的工具调用对"""
        from core.services.agent import AgentService
        svc = AgentService(cfg=MOCK_AGENT_CFG)
        msgs = [
            {"role": "user", "content": "search"},
            {"role": "assistant", "tool_calls": [MagicMock()], "content": None},
            {"role": "tool", "content": "result1"},
            {"role": "tool", "content": "result2"},
            {"role": "assistant", "content": "final answer"},
        ]
        pairs = svc._find_recyclable_pairs(msgs)
        assert len(pairs) == 1
        assert len(pairs[0]["indices"]) == 3  # assistant + 2 tools

    def test_skips_incomplete_pair(self):
        """未完成的工具对（无后续消息）不应回收"""
        from core.services.agent import AgentService
        svc = AgentService(cfg=MOCK_AGENT_CFG)
        msgs = [
            {"role": "assistant", "tool_calls": [MagicMock()], "content": None},
            {"role": "tool", "content": "result"},
            # 没有后续消息 → 未消费
        ]
        pairs = svc._find_recyclable_pairs(msgs)
        assert len(pairs) == 0

    def test_no_tool_pairs(self):
        """无工具调用时返回空列表"""
        from core.services.agent import AgentService
        svc = AgentService(cfg=MOCK_AGENT_CFG)
        msgs = [
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "world"},
        ]
        pairs = svc._find_recyclable_pairs(msgs)
        assert len(pairs) == 0

    def test_multiple_pairs(self):
        """多个工具调用对的回收"""
        from core.services.agent import AgentService
        svc = AgentService(cfg=MOCK_AGENT_CFG)
        msgs = [
            {"role": "user", "content": "q1"},
            {"role": "assistant", "tool_calls": [MagicMock()]},
            {"role": "tool", "content": "r1"},
            {"role": "assistant", "content": "a1"},
            {"role": "user", "content": "q2"},
            {"role": "assistant", "tool_calls": [MagicMock()]},
            {"role": "tool", "content": "r2"},
            {"role": "assistant", "content": "a2"},
        ]
        pairs = svc._find_recyclable_pairs(msgs)
        assert len(pairs) == 2

    def test_with_dict_style_tool_calls(self):
        """真实场景：tool_calls 为 dict 类型（来自 _ensure_dict 转换后）"""
        from core.services.agent import AgentService
        svc = AgentService(cfg=MOCK_AGENT_CFG)
        msgs = [
            {"role": "user", "content": "search"},
            {
                "role": "assistant",
                "tool_calls": [
                    {"id": "call_1", "function": {"name": "search_tool", "arguments": '{"q":"test"}'}, "type": "function"}
                ],
                "content": None,
            },
            {"role": "tool", "content": "result1"},
            {"role": "assistant", "content": "final answer"},
        ]
        pairs = svc._find_recyclable_pairs(msgs)
        assert len(pairs) == 1
        assert len(pairs[0]["indices"]) == 2  # assistant + 1 tool


class TestBuildToolPairSummary:

    def test_with_dict_style_tool_calls(self):
        """真实场景：tool_calls 为 dict 类型，_build_tool_pair_summary 能正确提取 func_name"""
        from core.services.agent import AgentService
        svc = AgentService(cfg=MOCK_AGENT_CFG)
        pairs = [
            {
                "indices": [0, 1],
                "assistant": {
                    "role": "assistant",
                    "tool_calls": [
                        {"id": "call_1", "function": {"name": "search_tool", "arguments": "{}"}, "type": "function"}
                    ],
                    "content": None,
                },
                "tools": [
                    {"role": "tool", "content": "search result content here"},
                ],
            }
        ]
        summary = svc._build_tool_pair_summary(pairs)
        assert "[1] search_tool:" in summary
        assert "search result content here" in summary

    def test_with_object_style_tool_calls(self):
        """兼容对象风格：tool_calls 为 MagicMock 对象"""
        from core.services.agent import AgentService
        svc = AgentService(cfg=MOCK_AGENT_CFG)
        mock_tc = MagicMock()
        mock_tc.function.name = "mock_tool"
        pairs = [
            {
                "indices": [0, 1],
                "assistant": {
                    "role": "assistant",
                    "tool_calls": [mock_tc],
                    "content": None,
                },
                "tools": [
                    {"role": "tool", "content": "mock result"},
                ],
            }
        ]
        summary = svc._build_tool_pair_summary(pairs)
        assert "[1] mock_tool:" in summary

    def test_no_tool_calls_in_pair(self):
        """工具调用对中没有 tool_calls 时返回 unknown"""
        from core.services.agent import AgentService
        svc = AgentService(cfg=MOCK_AGENT_CFG)
        pairs = [
            {
                "indices": [0],
                "assistant": {"role": "assistant", "content": "no tools"},
                "tools": [],
            }
        ]
        summary = svc._build_tool_pair_summary(pairs)
        assert "[1] unknown:" in summary


# =============================================================================
# 4. 工具结果卸载测试
# =============================================================================

class TestToolResultOffload:

    def test_small_result_stays_inline(self):
        """小结果不卸载"""
        from core.services.agent import AgentService
        svc = AgentService(cfg=MOCK_AGENT_CFG)
        result = asyncio.run(svc._tool_result_for_llm(
            "small result", "call_001", "conv_001", MOCK_AGENT_CFG
        ))
        assert result == "small result"

    def test_large_result_triggers_offload(self):
        """大结果触发卸载到磁盘"""
        from core.services.agent import AgentService
        svc = AgentService(cfg=MOCK_AGENT_CFG)
        large = "x" * 6000

        patched_cfg = AgentServiceConfig(
            default_max_result_chars=5000,
            cumulative_offload_threshold=150000,
        )
        with patch.object(svc, "_offload_result", new=AsyncMock(return_value="PREVIEW")) as mock_offload:
            result = asyncio.run(svc._tool_result_for_llm(
                large, "call_001", "conv_001", patched_cfg
            ))
            mock_offload.assert_awaited_once()
            assert result == "PREVIEW"

    def test_build_preview_message(self):
        """预览消息格式正确"""
        from core.services.agent import AgentService
        svc = AgentService(cfg=MOCK_AGENT_CFG)
        content = "line1\nline2\nline3\n" * 10  # 30 lines
        preview = svc._build_preview_message(content, "/tmp/test.json")
        assert "工具结果已卸载到本地文件" in preview
        assert "/tmp/test.json" in preview
        assert "line1" in preview

    def test_build_inline_preview(self):
        """内存截断兜底方案"""
        from core.services.agent import AgentService
        svc = AgentService(cfg=MOCK_AGENT_CFG)
        content = "a" * 5000
        preview = svc._build_inline_preview(content, max_chars=100)
        assert len(preview) < 200
        assert "已截断" in preview

    def test_offload_result_writes_to_disk(self):
        """卸载结果实际写入磁盘"""
        from core.services.agent import AgentService
        svc = AgentService(cfg=MOCK_AGENT_CFG)

        with (
            tempfile.TemporaryDirectory() as tmpdir,
            patch.object(AgentService, "_build_preview_message", return_value="preview_ok"),
            patch("core.services.agent.Path.cwd", return_value=Path(tmpdir)),
            # conftest 的 autouse 夹具会把落盘根目录重定向到 pytest tmp_path，
            # 这里显式指回本用例的 tmpdir，以便断言相对路径布局。
            patch("utils.text.tool_result_store.DEFAULT_BASE_DIR", Path(tmpdir) / "data" / "tool-results"),
        ):
            result = asyncio.run(svc._offload_result(
                "BIG_CONTENT", "call_xyz", "conv_test"
            ))
            assert result == "preview_ok"
            # 验证文件已创建
            file_path = Path(tmpdir) / "data/tool-results" / "conv_test" / "call_xyz.json"
            assert file_path.exists()
            with open(file_path) as f:
                data = json.load(f)
                assert data["content"] == "BIG_CONTENT"
                assert data["tool_call_id"] == "call_xyz"


# =============================================================================
# 5. 累积卸载阈值测试
# =============================================================================

class TestCumulativeOffload:
    """工具结果内联预览（批次预算/单条卸载共用的截断助手）

    历史方法 `_check_cumulative_offload`（累积卸载，仅测试调用）已删除：
    批次级策略由 `_enforce_batch_budget` 承担（见下方 TestToolResultOffload
    与 TestBuildToolPairSummary 对卸载行为的覆盖）。
    """

    def test_below_threshold_no_change(self):
        """未超长时原样返回（不截断）"""
        from core.services.agent import AgentService
        svc = AgentService(cfg=MOCK_AGENT_CFG)
        content = "small content"
        assert svc._build_inline_preview(content, max_chars=500) == content

    def test_above_threshold_truncates(self):
        """超长内容被截断并标注截断字符数"""
        from core.services.agent import AgentService
        svc = AgentService(cfg=MOCK_AGENT_CFG)
        content = "x" * 1000
        preview = svc._build_inline_preview(content, max_chars=500)
        assert len(preview) < 1000
        assert preview.startswith("x" * 500)
        assert "已截断" in preview


# =============================================================================
# 6. 压缩历史追踪测试
# =============================================================================

class TestCompactionHistory:

    def test_record_and_retrieve(self):
        """记录和获取压缩历史"""
        from utils.state.domains import CompactionHistoryEntry, GlobalState
        _gs = GlobalState()
        domain = _gs.compaction_domain

        entry = CompactionHistoryEntry(
            timestamp_ms=int(time.time() * 1000),
            kind="session_compress",
            tokens_before=10000,
            tokens_after=2000,
            token_saved=8000,
            item_count=50,
        )
        domain.record(entry)

        latest = domain.get_latest()
        assert latest is not None
        assert latest.token_saved == 8000
        assert latest.item_count == 50

        # 重置
        domain.reset()

    def test_backoff_count(self):
        """压缩 backoff 计数"""
        from utils.state.domains import CompactionHistoryEntry, GlobalState
        _gs = GlobalState()
        domain = _gs.compaction_domain
        initial = domain.get_backoff_count()

        for _ in range(3):
            domain.record(CompactionHistoryEntry())
        assert domain.get_backoff_count() == initial + 3

        domain.reset_backoff()
        assert domain.get_backoff_count() == initial

        domain.reset()


# =============================================================================
# 7. GlobalState 压缩域测试
# =============================================================================

class TestCompactionDomain:

    def test_history_capped_at_100(self):
        """历史记录上限 100 条"""
        from utils.state.domains import CompactionHistoryEntry, _CompactionDomain
        domain = _CompactionDomain()
        for i in range(110):
            domain.record(CompactionHistoryEntry(token_saved=i))
        assert len(domain.history) <= 100

    def test_get_latest_empty(self):
        """空历史时返回 None"""
        from utils.state.compaction import get_latest
        from utils.state.compaction import reset as _reset_compaction
        _reset_compaction()
        assert get_latest() is None

    def test_reset_clears_all(self):
        """reset 清除所有记录"""
        from utils.state.domains import CompactionHistoryEntry, _CompactionDomain
        domain = _CompactionDomain()
        domain.record(CompactionHistoryEntry())
        domain.reset()
        assert len(domain.history) == 0
        assert domain.backoff_count == 0


# =============================================================================
# 8. 缓存健康监控测试
# =============================================================================

class TestCacheHealthMonitoring:

    def test_sliding_window_records_ratios(self):
        """滑动窗口记录缓存命中率"""
        from utils.state.domains import _CacheUsageDomain
        domain = _CacheUsageDomain()

        # 模拟 3 次请求: 全命中, 半命中, 全不命中
        domain.cache_read_tokens += 1000
        domain.cache_miss_tokens += 0
        domain._recent_ratios.append(1000 / 1000)

        domain.cache_read_tokens += 500
        domain.cache_miss_tokens += 500
        domain._recent_ratios.append(500 / 1000)

        domain.cache_read_tokens += 0
        domain.cache_miss_tokens += 1000
        domain._recent_ratios.append(0 / 1000)

        assert len(domain._recent_ratios) == 3
        recent_avg = sum(domain._recent_ratios) / 3
        assert recent_avg == pytest.approx(0.50, abs=0.01)

    def test_window_capped_at_20(self):
        """滑动窗口上限 20 条"""
        from utils.state.domains import _CacheUsageDomain
        domain = _CacheUsageDomain()
        for _ in range(25):
            domain._recent_ratios.append(0.5)
        assert len(domain._recent_ratios) == 20

    def test_reset_clears_window(self):
        """reset 清除滑动窗口"""
        from utils.state.domains import _CacheUsageDomain
        domain = _CacheUsageDomain()
        domain._recent_ratios.append(0.8)
        domain.reset()
        assert len(domain._recent_ratios) == 0

    def test_low_hit_streak_logs_warning(self):
        """低命中率连续告警"""
        from core.config_view import LLMServiceConfig
        from core.services.llm import OpenAIService

        # 创建配置，阈值设较高确保触发
        cfg = LLMServiceConfig(
            cache_hit_rate_threshold=60.0,
            cache_hit_streak_limit=3,
        )

        with patch("core.services.llm.AsyncOpenAI"), \
             patch("utils.infra.logger.logger.warning") as mock_warn:
            svc = OpenAIService(cfg=cfg)
            # 模拟 3 次低命中率响应: 滑动窗口中全部 cache_miss
            for _ in range(3):
                mock_response = MagicMock()
                mock_response.usage.prompt_tokens = 100
                mock_response.usage.completion_tokens = 20
                mock_response.usage.prompt_tokens_details = None
                mock_response.usage.prompt_cache_hit_tokens = 0
                mock_response.usage.prompt_cache_miss_tokens = 100
                svc._record_usage(mock_response)

            # 应有告警
            warnings = [
                c for c in mock_warn.call_args_list
                if "缓存命中率持续偏低" in str(c)
            ]
            assert len(warnings) >= 1, "应触发至少一条缓存命中率告警"


# =============================================================================
# 9. 缓存穿透防护测试
# =============================================================================

class TestCachePenetrationProtection:

    def test_clear_compressed_session(self):
        """清除压缩摘要和 Agent 历史"""
        from pipeline.manager import clear_compressed_session
        from utils.state.domains import GlobalState

        _gs = GlobalState()
        _gs.conversation_domain.context["conv_pen_001"] = {
            "messages": [],
            "last_time": time.time(),
            "compressed_session": [{"role": "assistant", "content": "summary"}],
            "agent_history": [{"role": "user", "content": "hi"}],
        }
        cleared = clear_compressed_session("conv_pen_001")
        assert cleared is True
        ctx = _gs.conversation_domain.context.get("conv_pen_001")
        assert ctx is not None
        assert "compressed_session" not in ctx
        assert "agent_history" not in ctx

    def test_clear_nonexistent_session(self):
        """清除不存在的会话应返回 False"""
        from pipeline.manager import clear_compressed_session
        cleared = clear_compressed_session("nonexistent_session")
        assert cleared is False


# =============================================================================
# 10. 配置常量测试
# =============================================================================

class TestConfigConstants:

    def test_new_config_fields_in_agent_service_config(self):
        """AgentServiceConfig 包含所有新字段"""
        cfg = AgentServiceConfig()
        assert hasattr(cfg, "water_level_green_ratio")
        assert hasattr(cfg, "water_level_yellow_ratio")
        assert hasattr(cfg, "context_window_size")
        assert hasattr(cfg, "auto_compact_pct")
        assert hasattr(cfg, "compaction_backoff_limit")
        assert hasattr(cfg, "compaction_keep_msgs")
        assert hasattr(cfg, "default_max_result_chars")
        assert hasattr(cfg, "cumulative_offload_threshold")
        assert hasattr(cfg, "compression_summary_model")
        assert hasattr(cfg, "compression_summary_temperature")

    def test_default_values_match_document(self):
        """默认值与设计文档一致"""
        cfg = AgentServiceConfig()
        assert cfg.water_level_green_ratio == 0.50
        assert cfg.water_level_yellow_ratio == 0.70
        assert cfg.context_window_size == 1_000_000
        assert cfg.auto_compact_pct == 80
        assert cfg.compaction_backoff_limit == 3
        assert cfg.compaction_keep_msgs == 10
        assert cfg.default_max_result_chars == 5000
        assert cfg.cumulative_offload_threshold == 150000
        assert cfg.compression_summary_temperature == 0.3

    def test_config_fields_registered_in_constants(self):
        """字段已注册到 FIELD_LABELS"""
        from config.field_registry import FIELD_LABELS
        expected = [
            "water_level_green_ratio",
            "water_level_yellow_ratio",
            "context_window_size",
            "auto_compact_pct",
            "compaction_backoff_limit",
            "compaction_keep_msgs",
            "default_max_result_chars",
            "cumulative_offload_threshold",
            "compression_summary_model",
            "compression_summary_temperature",
        ]
        for field in expected:
            assert field in FIELD_LABELS, f"字段 {field} 未注册到 FIELD_LABELS"


# =============================================================================
# 11. GlobalState stats 测试
# =============================================================================

class TestGlobalStateStats:

    def test_stats_includes_compaction(self):
        """stats() 包含压缩域统计"""
        from utils.state.domains import GlobalState
        _gs = GlobalState()
        stats = _gs.stats()
        assert "compaction_count" in stats
        assert "compaction_backoff" in stats

    @pytest.mark.asyncio
    async def test_reset_preserves_compaction(self):
        """reset 重置压缩域"""
        from utils.state.domains import CompactionHistoryEntry, GlobalState
        _gs = GlobalState()
        _gs.compaction_domain.record(CompactionHistoryEntry(token_saved=100))
        assert len(_gs.compaction_domain.history) >= 1
        await _gs.reset()
        assert len(_gs.compaction_domain.history) == 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
