# tests/core/test_agent_session.py
"""会话级 AgentSession 测试（core/agent_session.py）。"""

import tempfile
import unittest

from core.agent_session import (
    AgentSession,
    AgentSessionManager,
    AgentSessionStore,
    InboundEvent,
    SessionSnapshot,
)


def _event(conv="conv_1", text="hello", msg_id=1):
    return InboundEvent(
        conversation_id=conv,
        platform="qq",
        kind="user",
        text=text,
        message_id=msg_id,
        sender_id="qq:u:1",
    )


class TestInboundEvent(unittest.TestCase):
    def test_roundtrip(self):
        event = _event()
        restored = InboundEvent.from_dict(event.to_dict())
        self.assertEqual(restored.conversation_id, "conv_1")
        self.assertEqual(restored.text, "hello")
        self.assertEqual(restored.message_id, 1)

    def test_dedup_key(self):
        self.assertEqual(_event(msg_id=42).dedup_key, "qq:42")
        self.assertEqual(_event(msg_id=0).dedup_key, "")


class TestAgentSession(unittest.IsolatedAsyncioTestCase):
    async def test_submit_and_run_once(self):
        processed = []

        async def processor(batch):
            processed.append([e.text for e in batch])

        session = AgentSession("conv_1", processor=processor)
        session.submit(_event(text="a"))
        session.submit(_event(text="b", msg_id=2))
        self.assertEqual(session.pending_count(), 2)

        self.assertTrue(await session.run_once())
        self.assertEqual(processed, [["a", "b"]])
        self.assertEqual(session.pending_count(), 0)
        self.assertEqual(session.rounds, 1)

        # 空闲时 run_once 返回 False
        self.assertFalse(await session.run_once())

    async def test_inbox_bounded_drops_oldest(self):
        session = AgentSession("conv_1", max_pending=2)
        session.submit(_event(text="a", msg_id=1))
        session.submit(_event(text="b", msg_id=2))
        session.submit(_event(text="c", msg_id=3))
        self.assertEqual(session.pending_count(), 2)
        self.assertEqual([e.text for e in session.drain_pending()], ["b", "c"])

    async def test_processor_serialized_by_lock(self):
        order = []

        async def processor(batch):
            order.append("start")
            await __import__("asyncio").sleep(0)
            order.append("end")

        session = AgentSession("conv_1", processor=processor)
        session.submit(_event(text="a"))
        session.submit(_event(text="b", msg_id=2))

        async def runner():
            await session.run_once()

        await __import__("asyncio").gather(runner(), runner())
        self.assertEqual(order, ["start", "end"])

    async def test_snapshot_persisted(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = AgentSessionStore(tmp)
            session = AgentSession("conv_1", processor=None, store=store)
            session.submit(_event(text="pending"))
            session.rounds = 3
            session.last_active = 123.0
            session.save_snapshot()

            snapshot = store.load("conv_1")
            self.assertIsNotNone(snapshot)
            self.assertEqual(snapshot.rounds, 3)
            self.assertEqual(snapshot.last_active, 123.0)
            self.assertEqual(snapshot.pending[0]["text"], "pending")

    async def test_manager_lock_serializes_conversation(self):
        manager = AgentSessionManager()
        order = []

        async def worker(name):
            async with manager.lock("conv_1"):
                order.append(f"{name}:in")
                await __import__("asyncio").sleep(0.01)
                order.append(f"{name}:out")

        await __import__("asyncio").gather(worker("a"), worker("b"))
        self.assertEqual(order, ["a:in", "a:out", "b:in", "b:out"])

    async def test_reap_idle(self):
        manager = AgentSessionManager(idle_seconds=10)
        session = manager.get_or_create("conv_1")
        session.last_active = 100.0
        reaped = manager.reap_idle()
        self.assertEqual(reaped, ["conv_1"])
        self.assertIsNone(manager.get("conv_1"))

    async def test_reap_idle_keeps_pending(self):
        manager = AgentSessionManager(idle_seconds=10)
        session = manager.get_or_create("conv_1")
        session.last_active = 100.0
        session.submit(_event())
        self.assertEqual(manager.reap_idle(), [])

    async def test_resume_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = AgentSessionStore(tmp)
            store.save(
                SessionSnapshot(
                    conversation_id="conv_1",
                    updated_at=1.0,
                    last_active=2.0,
                    rounds=4,
                    pending=[_event(text="missed").to_dict()],
                )
            )
            manager = AgentSessionManager(store=store)
            restored = manager.resume_pending()
            self.assertIn("conv_1", restored)
            self.assertEqual(restored["conv_1"][0].text, "missed")
            session = manager.get("conv_1")
            self.assertIsNotNone(session)
            self.assertEqual(session.pending_count(), 1)
            self.assertEqual(session.rounds, 4)


if __name__ == "__main__":
    unittest.main()
