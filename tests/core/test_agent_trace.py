# tests/core/test_agent_trace.py
"""Agent 运行追踪（core/agent_trace.py）与 reply 三态接入测试。"""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from core import agent_trace
from core.agent_trace import (
    configure_agent_trace,
    create_agent_trace,
    get_agent_trace,
    reset_agent_trace,
    set_agent_trace,
)
from core.reply_sink import ReplySink


def _read_events(path: Path) -> list[dict]:
    lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    return [json.loads(line) for line in lines]


class _FakeAdapter:
    def __init__(self, result="MSG_1"):
        self.result = result
        self.calls = 0

    async def send_message(self, target, message, is_group=False, reply_to=None):
        self.calls += 1
        return self.result


def _sink(**overrides):
    cfg = SimpleNamespace(
        human_pacing_enabled=False,
        audit_fail_open_threshold=3,
        human_pacing_chars_per_sec=10.0,
        human_pacing_min_delay=0.6,
        human_pacing_max_delay=6.0,
        human_pacing_jitter=0.0,
    )
    kwargs = {
        "adapter": _FakeAdapter(),
        "target": "qq:u:123",
        "is_group": False,
        "reply_to": "EVENT_1",
        "cfg": cfg,
    }
    kwargs.update(overrides)
    return ReplySink(**kwargs)


class TestAgentTraceFile(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "agent.log"
        configure_agent_trace(self.path)
        self.addCleanup(configure_agent_trace, "logs/agent.log")

    def test_events_written_in_order_with_masking(self):
        trace = agent_trace.AgentTrace(
            conversation_id="conv-1",
            platform="qqbot",
            user_id="10001",
            message_id="EVENT_9",
            text="你好",
        )
        trace.llm_call(
            model="m", iteration=1, message_count=3, duration_ms=12,
            response="hi", tool_calls=["send_reply"],
            usage={"prompt_tokens": 10, "completion_tokens": 2},
        )
        trace.tool_call(
            name="send_reply", arguments={"text": "hi"},
            duration_ms=8, ok=True, result="sent",
        )
        trace.reply(status="sent", text="hi", message_id="MSG_1")
        trace.finish(status="replied", sent=True, text="hi")

        events = _read_events(self.path)
        self.assertEqual(
            [e["event"] for e in events],
            ["session_start", "llm_call", "tool_call", "reply", "finish"],
        )
        self.assertEqual(events[0]["conversation_id"], "conv-1")
        self.assertNotIn("10001", events[0]["user"])  # 脱敏
        self.assertEqual(events[1]["response"], "hi")
        self.assertEqual(events[1]["tool_calls"], ["send_reply"])
        self.assertEqual(
            events[1]["usage"], {"prompt_tokens": 10, "completion_tokens": 2}
        )
        self.assertTrue(events[2]["ok"])
        self.assertEqual(events[3]["status"], "sent")
        self.assertEqual(events[4]["status"], "replied")
        self.assertEqual(events[4]["llm_calls"], 1)
        self.assertEqual(events[4]["tool_calls"], 1)
        self.assertEqual(events[4]["reply_attempts"], 1)

    def test_text_is_truncated(self):
        trace = agent_trace.AgentTrace(text_limit=200)
        trace.llm_call(
            model="m", iteration=1, message_count=1, duration_ms=1,
            response="x" * 500,
        )
        events = _read_events(self.path)
        self.assertLess(len(events[1]["response"]), 500)
        self.assertIn("截断", events[1]["response"])

    def test_disabled_returns_none(self):
        with patch("core.agent_trace._trace_settings", return_value=(False, 2000)):
            self.assertIsNone(create_agent_trace(conversation_id="c"))
            self.assertIsNone(get_agent_trace())

    def test_contextvar_roundtrip(self):
        trace = agent_trace.AgentTrace(conversation_id="c")
        token = set_agent_trace(trace)
        try:
            self.assertIs(get_agent_trace(), trace)
        finally:
            reset_agent_trace(token)
        self.assertIsNone(get_agent_trace())


class TestReplySinkTrace(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "agent.log"
        configure_agent_trace(self.path)
        self.addCleanup(configure_agent_trace, "logs/agent.log")

    async def _run_with_trace(self, coro):
        trace = agent_trace.AgentTrace(conversation_id="conv")
        token = set_agent_trace(trace)
        try:
            return await coro
        finally:
            reset_agent_trace(token)

    async def test_empty_text_records_reply_event(self):
        sink = _sink()
        result = await self._run_with_trace(sink.send("   "))
        self.assertFalse(result["ok"])
        events = _read_events(self.path)
        reply_events = [e for e in events if e["event"] == "reply"]
        self.assertEqual(len(reply_events), 1)
        self.assertEqual(reply_events[0]["status"], "empty")

    async def test_sent_records_reply_event(self):
        sink = _sink()
        result = await self._run_with_trace(sink.send("你好"))
        self.assertEqual(result["status"], "sent")
        events = _read_events(self.path)
        reply_events = [e for e in events if e["event"] == "reply"]
        self.assertEqual(reply_events[0]["status"], "sent")
        self.assertEqual(reply_events[0]["message_id"], "MSG_1")

    async def test_no_adapter_records_detail(self):
        sink = _sink(adapter=None)
        result = await self._run_with_trace(sink.send("你好"))
        self.assertFalse(result["ok"])
        events = _read_events(self.path)
        reply_events = [e for e in events if e["event"] == "reply"]
        self.assertEqual(reply_events[0]["status"], "send_failed")
        self.assertEqual(reply_events[0]["detail"], "no_adapter")
