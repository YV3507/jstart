# tests/core/test_event_bus.py
"""最小事件总线内核测试（core/event_bus.py）。"""

import unittest

from core.event_bus import EventBus, get_event_bus, reset_event_bus


class TestEventBus(unittest.IsolatedAsyncioTestCase):
    async def test_sync_and_async_handlers(self):
        bus = EventBus()
        seen = []

        def sync_handler(topic, payload):
            seen.append(("sync", topic, payload))

        async def async_handler(topic, payload):
            seen.append(("async", topic, payload))

        bus.subscribe("demo", sync_handler)
        bus.subscribe("demo", async_handler)
        delivered = await bus.publish("demo", {"n": 1})
        self.assertEqual(delivered, 2)
        self.assertEqual(
            seen,
            [("sync", "demo", {"n": 1}), ("async", "demo", {"n": 1})],
        )

    async def test_unsubscribe(self):
        bus = EventBus()
        seen = []

        def handler(topic, payload):
            seen.append(payload)

        unsubscribe = bus.subscribe("demo", handler)
        await bus.publish("demo", 1)
        unsubscribe()
        await bus.publish("demo", 2)
        self.assertEqual(seen, [1])
        self.assertEqual(bus.subscriber_count("demo"), 0)

    async def test_handler_exception_isolated(self):
        bus = EventBus()
        seen = []

        def boom(topic, payload):
            raise RuntimeError("boom")

        def ok(topic, payload):
            seen.append(payload)

        bus.subscribe("demo", boom)
        bus.subscribe("demo", ok)
        delivered = await bus.publish("demo", "x")
        self.assertEqual(delivered, 1)
        self.assertEqual(seen, ["x"])

    async def test_publish_without_subscribers(self):
        bus = EventBus()
        self.assertEqual(await bus.publish("empty", None), 0)

    async def test_non_callable_handler_rejected(self):
        bus = EventBus()
        with self.assertRaises(TypeError):
            bus.subscribe("demo", object())

    async def test_singleton_reset(self):
        reset_event_bus()
        first = get_event_bus()
        self.assertIs(first, get_event_bus())
        reset_event_bus()
        self.assertIsNot(first, get_event_bus())


if __name__ == "__main__":
    unittest.main()
