# tests/webui/test_agent_stats_api.py
"""Agent 运行观测 API（webui/api/agent_stats.py）测试。

覆盖：
  - compute_stats 纯函数的窗口过滤、状态/工具/token 聚合、时间分桶、最近会话
  - 未收到 finish 的运行记为 aborted
  - /agent/stats 与 /agent/health 端点的文件读取与缓存
"""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import webui.api.agent_stats as stats_mod

_NOW = datetime.now()
_TS = "%Y-%m-%d %H:%M:%S.%f"


def _ts(minutes_ago: int = 0) -> str:
    return (_NOW - timedelta(minutes=minutes_ago)).strftime(_TS)


def _row(event: str, *, trace_id: str = "t1", minutes_ago: int = 0, **fields):
    row = {
        "ts": _ts(minutes_ago),
        "trace_id": trace_id,
        "conversation_id": fields.pop("conversation_id", "qqbot:u:abc"),
        "platform": fields.pop("platform", "qqbot"),
        "user": fields.pop("user", "abc"),
        "event": event,
    }
    row.update(fields)
    return row


def _run_rows(*, trace_id: str = "t1", minutes_ago: int = 1, finish: str | None = "replied"):
    rows = [
        _row(
            "session_start",
            trace_id=trace_id,
            minutes_ago=minutes_ago,
            text="你好",
        ),
        _row(
            "llm_call",
            trace_id=trace_id,
            minutes_ago=minutes_ago,
            model="deepseek-flash",
            iteration=1,
            message_count=3,
            duration_ms=1200,
            response="hi",
            tool_calls=[],
            usage={"prompt_tokens": 100, "completion_tokens": 20},
        ),
        _row(
            "tool_call",
            trace_id=trace_id,
            minutes_ago=minutes_ago,
            tool="send_reply",
            arguments={"text": "hi"},
            duration_ms=30,
            ok=True,
            result="sent",
        ),
        _row("reply_fallback", trace_id=trace_id, minutes_ago=minutes_ago, text="hi"),
        _row(
            "reply",
            trace_id=trace_id,
            minutes_ago=minutes_ago,
            status="sent",
            text="hi",
            message_id="MSG_1",
        ),
    ]
    if finish is not None:
        rows.append(
            _row(
                "finish",
                trace_id=trace_id,
                minutes_ago=minutes_ago,
                status=finish,
                sent=finish == "replied",
                text="hi",
                duration_ms=2000,
                llm_calls=1,
                tool_calls=1,
                reply_attempts=1,
            )
        )
    return rows


class TestComputeStats(unittest.TestCase):
    def test_window_filters_old_rows(self) -> None:
        rows = _run_rows(trace_id="new", minutes_ago=1) + _run_rows(
            trace_id="old", minutes_ago=600
        )
        stats = stats_mod.compute_stats(rows, window_minutes=60)
        self.assertEqual(stats["totals"]["runs"], 1)
        self.assertEqual(stats["recent"][0]["trace_id"], "new")

    def test_aggregates_totals_latency_tokens_and_tools(self) -> None:
        rows = _run_rows(trace_id="t1", finish="replied") + _run_rows(
            trace_id="t2", minutes_ago=2, finish="silent"
        )
        rows.append(
            _row(
                "tool_call",
                trace_id="t1",
                minutes_ago=1,
                tool="send_reply",
                arguments={},
                duration_ms=10,
                ok=False,
                error="boom",
            )
        )
        stats = stats_mod.compute_stats(rows, window_minutes=1440)
        totals = stats["totals"]
        self.assertEqual(totals["runs"], 2)
        self.assertEqual(totals["replied"], 1)
        self.assertEqual(totals["silent"], 1)
        self.assertEqual(totals["fallbacks"], 2)
        self.assertEqual(totals["llm_calls"], 2)
        self.assertEqual(totals["tool_calls"], 3)
        self.assertEqual(totals["reply_sent"], 2)
        # token 两次 llm_call 累计
        self.assertEqual(stats["tokens"]["prompt"], 200)
        self.assertEqual(stats["tokens"]["completion"], 40)
        self.assertEqual(stats["tokens"]["total"], 240)
        # 工具聚合：send_reply 调用 3 次、失败 1 次
        tools = {item["name"]: item for item in stats["tools"]}
        self.assertEqual(tools["send_reply"]["count"], 3)
        self.assertEqual(tools["send_reply"]["failures"], 1)
        self.assertEqual(stats["latency_ms"]["run_avg"], 2000)

    def test_aborted_run_is_counted(self) -> None:
        rows = _run_rows(trace_id="t1", finish=None)
        stats = stats_mod.compute_stats(rows, window_minutes=1440)
        self.assertEqual(stats["totals"]["runs"], 1)
        self.assertEqual(stats["recent"][0]["status"], "aborted")

    def test_conversations_hourly_and_recent(self) -> None:
        rows = _run_rows(trace_id="t1", minutes_ago=1) + _run_rows(
            trace_id="t2", minutes_ago=2
        )
        stats = stats_mod.compute_stats(rows, window_minutes=1440)
        self.assertEqual(len(stats["conversations"]), 1)
        conversation = stats["conversations"][0]
        self.assertEqual(conversation["runs"], 2)
        self.assertEqual(conversation["replies"], 2)
        self.assertGreaterEqual(len(stats["hourly"]), 1)
        self.assertEqual(len(stats["recent"]), 2)
        self.assertEqual(stats["generated_at"][:4], str(_NOW.year))

    def test_empty_rows(self) -> None:
        stats = stats_mod.compute_stats([], window_minutes=60)
        self.assertEqual(stats["totals"]["runs"], 0)
        self.assertEqual(stats["tokens"]["total"], 0)
        self.assertEqual(stats["tools"], [])


class TestAgentStatsEndpoints(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "agent.log"
        self.row_patch = patch.object(stats_mod, "_AGENT_LOG_PATH", self.path)
        self.row_patch.start()
        self.addCleanup(self.row_patch.stop)
        # 重置模块级缓存，避免其它用例污染
        stats_mod._cache["key"] = None
        stats_mod._cache["rows"] = []
        self.addCleanup(lambda: stats_mod._cache.update({"key": None, "rows": []}))

    def _write(self, rows: list[dict]) -> None:
        with open(self.path, "w", encoding="utf-8") as fp:
            for row in rows:
                fp.write(json.dumps(row, ensure_ascii=False) + "\n")

    async def test_stats_endpoint_returns_aggregated_data(self) -> None:
        self._write(_run_rows(trace_id="t1"))
        data = await stats_mod.get_agent_stats(window_minutes=1440, conversations=5, recent=10)
        self.assertTrue(data["log_available"])
        self.assertEqual(data["totals"]["runs"], 1)
        self.assertEqual(data["totals"]["replied"], 1)
        self.assertEqual(data["recent"][0]["trace_id"], "t1")
        self.assertEqual(data["log_path"], str(self.path))

    async def test_stats_endpoint_missing_file(self) -> None:
        data = await stats_mod.get_agent_stats(
            window_minutes=60, conversations=10, recent=20
        )
        self.assertFalse(data["log_available"])
        self.assertEqual(data["totals"]["runs"], 0)

    async def test_health_endpoint(self) -> None:
        self._write(_run_rows(trace_id="t1"))
        data = await stats_mod.agent_stats_health()
        self.assertTrue(data["log_available"])
        self.assertEqual(data["rows"], 6)


if __name__ == "__main__":
    unittest.main()
