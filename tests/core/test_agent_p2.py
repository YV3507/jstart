# tests/core/test_agent_p2.py
"""P2：被动回复配额（ReplySink）、决策闸门（AgentGate）、跨会话并发信号量。"""

import asyncio
import unittest
from types import SimpleNamespace

from core.agent_gate import AgentGate, build_gate_from_config
from core.agent_session import AgentSessionManager, AgentSessionStore
from core.reply_sink import ReplySink


class _FakeAdapter:
    def __init__(self, result="MSG_1"):
        self.result = result
        self.calls = []
        self.self_id = "qq:u:bot"

    async def send_message(self, target, message, is_group=False, reply_to=None):
        self.calls.append({"target": target, "reply_to": reply_to})
        return self.result


def _sink(**cfg_overrides):
    cfg = SimpleNamespace(
        human_pacing_enabled=False,
        audit_fail_open_threshold=3,
        human_pacing_chars_per_sec=10.0,
        human_pacing_min_delay=0.6,
        human_pacing_max_delay=6.0,
        human_pacing_jitter=0.0,
        agent_passive_reply_window_seconds=300,
        agent_passive_reply_max_per_message=2,
    )
    for key, value in cfg_overrides.items():
        setattr(cfg, key, value)
    return ReplySink(
        adapter=_FakeAdapter(),
        target="qq:u:123",
        is_group=False,
        reply_to="EVENT_1",
        cfg=cfg,
    )


class TestPassiveReplyQuota(unittest.IsolatedAsyncioTestCase):
    async def test_quota_reported_and_exhausted(self) -> None:
        sink = _sink()
        first = await sink.send("第一条")
        self.assertTrue(first["ok"])
        self.assertEqual(first["quota"]["remaining"], 1)

        # 每次工具调用只发一条；重置 sent 以模拟同一事件下的第二次回复
        sink.sent = False
        sink.text_sent = False
        second = await sink.send("第二条")
        self.assertTrue(second["ok"])
        self.assertEqual(second["quota"]["remaining"], 0)

        sink.sent = False
        sink.text_sent = False
        third = await sink.send("第三条")
        self.assertFalse(third["ok"])
        self.assertEqual(third["status"], "send_failed")
        self.assertEqual(third["error"], "passive_reply_quota_exhausted")
        self.assertEqual(third["quota"]["remaining"], 0)

    async def test_limit_one(self) -> None:
        sink = _sink(agent_passive_reply_max_per_message=1)
        sink.sent = False
        sink.text_sent = False
        self.assertTrue((await sink.send("a"))["ok"])
        sink.sent = False
        sink.text_sent = False
        result = await sink.send("b")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "passive_reply_quota_exhausted")


class TestAgentGate(unittest.TestCase):
    def _gate(self, **kwargs) -> AgentGate:
        now = [1000.0]
        gate = AgentGate(now=lambda: now[0], **kwargs)
        self._clock = now
        return gate

    def test_self_message_skipped(self) -> None:
        gate = self._gate()
        self.assertFalse(gate.evaluate("c", is_self=True).engage)

    def test_at_self_engages(self) -> None:
        gate = self._gate()
        decision = gate.evaluate("c", at_self=True)
        self.assertTrue(decision.engage)
        self.assertEqual(decision.reason, "at_self")

    def test_no_signal_skipped(self) -> None:
        gate = self._gate()
        self.assertFalse(gate.evaluate("c").engage)

    def test_min_interval_blocks_continuity(self) -> None:
        gate = self._gate(min_interval_seconds=3.0)
        gate.note_reply("c")
        self.assertFalse(gate.evaluate("c").engage)
        self._clock[0] += 4.0
        self.assertTrue(gate.evaluate("c").engage)

    def test_budget_exhausted(self) -> None:
        gate = self._gate(min_interval_seconds=0.0, max_replies_per_window=2, window_seconds=60)
        gate.note_reply("c")
        gate.note_reply("c")
        self.assertEqual(gate.budget_remaining("c"), 0)
        self.assertFalse(gate.evaluate("c").engage)

    def test_window_expires(self) -> None:
        gate = self._gate(min_interval_seconds=0.0, max_replies_per_window=1, window_seconds=60)
        gate.note_reply("c")
        self._clock[0] += 61.0
        self.assertEqual(gate.budget_remaining("c"), 1)
        self.assertFalse(gate.evaluate("c").engage)  # 无延续信号

    def test_build_from_config(self) -> None:
        cfg = SimpleNamespace(
            agent_gate_min_interval_seconds=1.5,
            agent_gate_max_replies_per_window=3,
            agent_gate_window_seconds=30,
        )
        gate = build_gate_from_config(cfg)
        self.assertAlmostEqual(gate.min_interval_seconds, 1.5)
        self.assertEqual(gate.max_replies_per_window, 3)


class TestSessionConcurrency(unittest.IsolatedAsyncioTestCase):
    async def test_semaphore_limits_concurrency(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            manager = AgentSessionManager(
                store=AgentSessionStore(root=tmp), max_concurrent=2
            )
            sem = manager.semaphore
            await sem.acquire()
            await sem.acquire()
            self.assertEqual(sem._value, 0)

            async def _try_acquire() -> bool:
                try:
                    await asyncio.wait_for(sem.acquire(), timeout=0.05)
                    return True
                except asyncio.TimeoutError:
                    return False

            self.assertFalse(await _try_acquire())
            sem.release()
            self.assertTrue(await _try_acquire())


class TestGateSingleton(unittest.TestCase):
    def test_singleton_and_reset(self) -> None:
        from core.agent_gate import get_agent_gate, reset_agent_gate

        reset_agent_gate()
        cfg = SimpleNamespace(
            agent_gate_min_interval_seconds=2.0,
            agent_gate_max_replies_per_window=4,
            agent_gate_window_seconds=45,
        )
        first = get_agent_gate(cfg)
        second = get_agent_gate()
        self.assertIs(first, second)
        self.assertAlmostEqual(first.min_interval_seconds, 2.0)
        reset_agent_gate()
        self.assertIsNot(get_agent_gate(), first)


class TestPassiveQuotaExpiry(unittest.IsolatedAsyncioTestCase):
    async def test_expired_window_blocks_reply(self) -> None:
        import time

        sink = _sink(agent_passive_reply_window_seconds=300)
        sink.created_at = time.time() - 301
        result = await sink.send("过期的被动回复")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "passive_reply_quota_exhausted")
        self.assertEqual(result["quota"]["expires_in"], 0)


class TestTokenBudget(unittest.IsolatedAsyncioTestCase):
    def test_record_requires_context(self) -> None:
        from core.agent_budget import (
            SessionTokenBudget,
            get_token_budget,
            record_token_usage,
            reset_token_budget,
            set_token_budget,
        )

        record_token_usage(100, 50)  # 无上下文：静默忽略
        budget = SessionTokenBudget()
        token = set_token_budget(budget)
        try:
            self.assertIs(get_token_budget(), budget)
            record_token_usage(100, 50)
            record_token_usage(-1, 0)  # 负数按 0 计
        finally:
            reset_token_budget(token)
        self.assertEqual(budget.prompt_tokens, 100)
        self.assertEqual(budget.completion_tokens, 50)
        self.assertEqual(budget.total, 150)
        self.assertIsNone(get_token_budget())


class TestSessionTokenCounter(unittest.TestCase):
    def test_day_rollover_and_snapshot(self) -> None:
        from core.agent_session import AgentSession

        now = [1_700_000_000.0]
        session = AgentSession("conv:test", now=lambda: now[0])
        session.add_tokens(120)
        self.assertEqual(session.tokens_today(), 120)
        # 跨日：视图归零，累加后从零开始
        now[0] += 86_400
        self.assertEqual(session.tokens_today(), 0)
        session.add_tokens(30)
        self.assertEqual(session.tokens_today(), 30)

        snap = session.snapshot()
        self.assertEqual(snap.token_count, 30)
        restored = type(snap).from_dict(snap.to_dict())
        self.assertEqual(restored.token_day, snap.token_day)
        self.assertEqual(restored.token_count, 30)


class _TypingAdapter:
    def __init__(self):
        self.typing_calls = []
        self.sent = []

    async def send_typing(self, target, *, seconds=5):
        self.typing_calls.append((target, seconds))
        return True

    async def send_message(self, target, message, is_group=False, reply_to=None):
        self.sent.append({"target": target, "message": message})
        return "MSG_T"


class TestTypingIndicator(unittest.IsolatedAsyncioTestCase):
    async def test_typing_sent_before_delay(self) -> None:
        adapter = _TypingAdapter()
        cfg = SimpleNamespace(
            human_pacing_enabled=True,
            human_pacing_chars_per_sec=10.0,
            human_pacing_min_delay=0.05,
            human_pacing_max_delay=0.1,
            human_pacing_jitter=0.0,
            audit_fail_open_threshold=3,
            typing_indicator_enabled=True,
        )
        sink = ReplySink(adapter=adapter, target="qqbot:u:abc", is_group=False, cfg=cfg)
        result = await sink.send("你好")
        self.assertTrue(result["ok"])
        self.assertEqual(len(adapter.typing_calls), 1)
        self.assertEqual(adapter.typing_calls[0][0], "qqbot:u:abc")
        self.assertGreaterEqual(adapter.typing_calls[0][1], 1)

    async def test_typing_disabled_by_default(self) -> None:
        adapter = _TypingAdapter()
        cfg = SimpleNamespace(
            human_pacing_enabled=True,
            human_pacing_chars_per_sec=10.0,
            human_pacing_min_delay=0.05,
            human_pacing_max_delay=0.1,
            human_pacing_jitter=0.0,
            audit_fail_open_threshold=3,
            typing_indicator_enabled=False,
        )
        sink = ReplySink(adapter=adapter, target="qqbot:u:abc", is_group=False, cfg=cfg)
        await sink.send("你好")
        self.assertEqual(adapter.typing_calls, [])


class TestSessionDedup(unittest.TestCase):
    def test_duplicate_message_id_ignored(self) -> None:
        from core.agent_session import AgentSession, InboundEvent

        session = AgentSession("conv:dedupe")
        event = InboundEvent("conv:dedupe", platform="qq", message_id=42, text="hi")
        self.assertTrue(session.submit(event))
        self.assertFalse(session.submit(event))
        self.assertEqual(session.pending_count(), 1)

        other = InboundEvent("conv:dedupe", platform="qq", message_id=43, text="hello")
        self.assertTrue(session.submit(other))
        self.assertEqual(session.pending_count(), 2)


class TestSnapshotPruning(unittest.TestCase):
    def test_prune_old_snapshots(self) -> None:
        import tempfile
        import time

        from core.agent_session import (
            AgentSessionManager,
            AgentSessionStore,
            SessionSnapshot,
        )

        with tempfile.TemporaryDirectory() as tmp:
            store = AgentSessionStore(root=tmp)
            now = time.time()
            store.save(SessionSnapshot("conv:old", updated_at=now - 90000, last_active=now - 90000))
            store.save(SessionSnapshot("conv:fresh", updated_at=now, last_active=now))
            manager = AgentSessionManager(store=store)
            pruned = manager.prune_snapshots(now=now)
            self.assertEqual(pruned, ["conv:old"])
            remaining = [s.conversation_id for s in store.load_all()]
            self.assertEqual(remaining, ["conv:fresh"])
