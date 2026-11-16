"""P1 会话 drain / 重启提示 测试。"""

from __future__ import annotations

import asyncio
import contextlib
import tempfile
import unittest

from core.agent_session import (
    AgentSession,
    AgentSessionManager,
    AgentSessionStore,
    InboundEvent,
    get_current_session,
    reset_current_session,
    set_current_session,
)
from core.services.agent import AgentService


class TestCurrentSessionContext(unittest.TestCase):
    def test_set_get_reset(self) -> None:
        session = AgentSession("private_qq:u:1")
        self.assertIsNone(get_current_session())

        token = set_current_session(session)
        self.assertIs(get_current_session(), session)

        reset_current_session(token)
        self.assertIsNone(get_current_session())


class TestResumeNotice(unittest.TestCase):
    def test_consume_notice_once(self) -> None:
        session = AgentSession("private_qq:u:1")
        session.resume_notice = "（提示）"
        self.assertEqual(session.consume_resume_notice(), "（提示）")
        self.assertIsNone(session.consume_resume_notice())


class TestResumePending(unittest.TestCase):
    def test_resume_pending_sets_notice(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = AgentSessionStore(root=tmp)
            seed = AgentSession("private_qq:u:9", store=store)
            seed.submit(
                InboundEvent(
                    conversation_id="private_qq:u:9",
                    platform="qq",
                    text="重启前的消息",
                    message_id="m1",
                )
            )
            seed.save_snapshot()

            manager = AgentSessionManager(store=store)
            restored = manager.resume_pending()
            self.assertIn("private_qq:u:9", restored)

            session = manager.get("private_qq:u:9")
            self.assertIsNotNone(session)
            assert session is not None
            self.assertEqual(session.pending_count(), 1)
            self.assertIsNotNone(session.resume_notice)
            assert session.resume_notice is not None
            self.assertIn("重启", session.resume_notice)
            self.assertIn("当前时间", session.resume_notice)


class TestDrainSessionEvents(unittest.TestCase):
    def _service(self) -> AgentService:
        return AgentService.__new__(AgentService)

    def test_no_session_noop(self) -> None:
        messages: list[dict] = []
        AgentService._drain_session_events(self._service(), messages)
        self.assertEqual(messages, [])

    def test_injects_events_and_notice(self) -> None:
        session = AgentSession("private_qq:u:1")
        session.resume_notice = "（系统提示：服务已重启）"
        session.submit(
            InboundEvent(
                conversation_id="private_qq:u:1",
                text="思考期间的新消息",
                sender_id="qq:u:2",
            )
        )

        token = set_current_session(session)
        try:
            messages: list[dict] = []
            AgentService._drain_session_events(self._service(), messages)
        finally:
            reset_current_session(token)

        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0]["role"], "user")
        content = messages[0]["content"]
        self.assertIn("服务已重启", content)
        self.assertIn("思考期间的新消息", content)
        self.assertIn("qq:u:2", content)
        self.assertEqual(session.pending_count(), 0)
        self.assertIsNone(session.consume_resume_notice())


class TestDebounce(unittest.TestCase):
    def test_remaining_within_window(self) -> None:
        session = AgentSession("c", now=lambda: 100.0)
        session.submit(InboundEvent(conversation_id="c", text="hi"))
        self.assertAlmostEqual(
            session.debounce_remaining(500, now=100.1), 0.4, places=3
        )
        self.assertEqual(session.debounce_remaining(500, now=100.6), 0.0)
        self.assertEqual(session.debounce_remaining(0, now=100.1), 0.0)

    def test_remaining_without_submit_is_zero(self) -> None:
        session = AgentSession("c")
        self.assertEqual(session.debounce_remaining(500), 0.0)


class TestEnsureStarted(unittest.IsolatedAsyncioTestCase):
    async def test_ensure_started_is_idempotent_and_starts_reaper(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manager = AgentSessionManager(store=AgentSessionStore(root=tmp))
            manager.ensure_started()
            first = manager._reaper_task
            self.assertIsNotNone(first)

            manager.ensure_started()
            self.assertIs(manager._reaper_task, first)

            manager.stop_reaper()
            self.assertIsNone(manager._reaper_task)
            if first is not None:
                with contextlib.suppress(asyncio.CancelledError):
                    await first
