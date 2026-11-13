# tests/adapters/test_qqbot_gateway.py
"""官方 QQ Bot WebSocket 网关客户端测试（注入假连接，不访问网络）。"""

import asyncio
import contextlib
import json
import unittest
from typing import Any

from adapters.qqbot.gateway import (
    OP_DISPATCH,
    OP_HEARTBEAT,
    OP_HEARTBEAT_ACK,
    OP_HELLO,
    OP_IDENTIFY,
    OP_INVALID_SESSION,
    OP_RESUME,
    GatewayClient,
)


class FakeWS:
    """可注入的假 WebSocket：recv/迭代从 inbox 取帧，send 记录 JSON 载荷。"""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.close_code: int | None = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc: Any) -> bool:
        return False

    async def recv(self):
        return await self.inbox.get()

    async def send(self, raw: str) -> None:
        self.sent.append(json.loads(raw))

    def __aiter__(self):
        return self

    async def __anext__(self):
        item = await self.inbox.get()
        if item is None:
            raise StopAsyncIteration
        return item

    async def close(self, code: int = 1000) -> None:
        self.close_code = code
        await self.inbox.put(None)

    # 便捷断言
    def ops(self) -> list[int]:
        return [int(p.get("op") or 0) for p in self.sent]

    def payload_with_op(self, op: int) -> dict[str, Any] | None:
        return next((p for p in self.sent if p.get("op") == op), None)


class FakeAPI:
    """假 OpenAPI：只提供 /gateway/bot。"""

    def __init__(self) -> None:
        self.requests: list[tuple[str, str]] = []
        self.url = "wss://fake.test/ws"

    async def request(self, method: str, path: str) -> dict[str, Any]:
        self.requests.append((method, path))
        return {"url": self.url}


class FakeConnect:
    """连接工厂：每次调用创建一个新的 FakeWS。"""

    def __init__(self) -> None:
        self.connections: list[FakeWS] = []
        self.urls: list[str] = []

    def __call__(self, url: str, **kwargs: Any) -> FakeWS:
        self.urls.append(url)
        ws = FakeWS()
        self.connections.append(ws)
        return ws


class TestGatewayClient(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.api = FakeAPI()
        self.connect = FakeConnect()
        self.events: list[dict[str, Any]] = []

        async def _on_dispatch(payload: dict[str, Any]) -> None:
            self.events.append(payload)

        async def _token() -> str:
            return "tok-1"

        self.client = GatewayClient(
            self.api,
            token_provider=_token,
            intents=1 << 25,
            connect=self.connect,
            on_dispatch=_on_dispatch,
            reconnect_delay=0.01,
            max_reconnect_delay=0.02,
        )
        self.task = asyncio.create_task(self.client.run())
        self.addAsyncCleanup(self._shutdown)

    async def _shutdown(self) -> None:
        with self.suppress_errors():
            await asyncio.wait_for(self.client.stop(), timeout=1.0)
        # 取消挂起的网关任务；等待其结束时必须吞掉 CancelledError
        # （BaseException 子类，不能只 suppress Exception）。
        if not self.task.done():
            self.task.cancel()
        with contextlib.suppress(BaseException):
            await self.task

    @staticmethod
    def suppress_errors():
        return contextlib.suppress(Exception)

    async def _wait_for(self, predicate, timeout: float = 2.0) -> Any:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while loop.time() < deadline:
            result = predicate()
            if result:
                return result
            await asyncio.sleep(0.005)
        raise AssertionError("等待条件超时")

    async def _connect_and_ready(self, heartbeat_ms: int = 100000) -> FakeWS:
        ws = await self._wait_for(lambda: self.connect.connections[-1:])
        ws = self.connect.connections[0]
        await ws.inbox.put(
            json.dumps({"op": OP_HELLO, "d": {"heartbeat_interval": heartbeat_ms}})
        )
        await self._wait_for(lambda: ws.payload_with_op(OP_IDENTIFY))
        await ws.inbox.put(
            json.dumps(
                {"op": OP_DISPATCH, "s": 1, "t": "READY",
                 "d": {"session_id": "sess-1"}}
            )
        )
        await self._wait_for(lambda: self.client.session_id == "sess-1")
        return ws

    async def test_identify_with_intents_and_shard(self) -> None:
        ws = await self._connect_and_ready()
        identify = ws.payload_with_op(OP_IDENTIFY)
        assert identify is not None
        assert identify["d"]["token"] == "QQBot tok-1"
        assert identify["d"]["intents"] == 1 << 25
        assert identify["d"]["shard"] == [0, 1]
        assert self.api.requests == [("GET", "/gateway/bot")]
        assert self.connect.urls == ["wss://fake.test/ws"]

    async def test_dispatch_forwarded_to_callback(self) -> None:
        ws = await self._connect_and_ready()
        await ws.inbox.put(
            json.dumps(
                {"op": OP_DISPATCH, "s": 2, "t": "C2C_MESSAGE_CREATE",
                 "d": {"id": "EV1"}}
            )
        )
        await self._wait_for(lambda: len(self.events) == 1)
        assert self.events[0]["t"] == "C2C_MESSAGE_CREATE"
        assert self.events[0]["d"]["id"] == "EV1"

    async def test_heartbeat_sent_and_ack_clears_pending(self) -> None:
        ws = await self._connect_and_ready(heartbeat_ms=10)
        await self._wait_for(lambda: OP_HEARTBEAT in ws.ops())
        heartbeat = ws.payload_with_op(OP_HEARTBEAT)
        assert heartbeat is not None
        assert heartbeat["d"] == 1  # 最新 dispatch 的 s
        await ws.inbox.put(json.dumps({"op": OP_HEARTBEAT_ACK}))
        await self._wait_for(lambda: self.client._ack_pending is False)
        assert len([op for op in ws.ops() if op == OP_HEARTBEAT]) >= 1

    async def test_resume_after_disconnect_keeps_session_and_seq(self) -> None:
        ws = await self._connect_and_ready()
        await ws.inbox.put(
            json.dumps(
                {"op": OP_DISPATCH, "s": 7, "t": "C2C_MESSAGE_CREATE",
                 "d": {"id": "EV2"}}
            )
        )
        await self._wait_for(lambda: len(self.events) == 1)
        await ws.inbox.put(None)  # 模拟连接断开
        second = await self._wait_for(
            lambda: self.connect.connections[1] if len(self.connect.connections) > 1 else None
        )
        await second.inbox.put(
            json.dumps({"op": OP_HELLO, "d": {"heartbeat_interval": 100000}})
        )
        await self._wait_for(lambda: second.payload_with_op(OP_RESUME))
        resume = second.payload_with_op(OP_RESUME)
        assert resume is not None
        assert resume["d"]["session_id"] == "sess-1"
        assert resume["d"]["seq"] == 7

    async def test_invalid_session_reidentifies(self) -> None:
        ws = await self._connect_and_ready()
        await ws.inbox.put(json.dumps({"op": OP_INVALID_SESSION}))
        second = await self._wait_for(
            lambda: self.connect.connections[1] if len(self.connect.connections) > 1 else None
        )
        await second.inbox.put(
            json.dumps({"op": OP_HELLO, "d": {"heartbeat_interval": 100000}})
        )
        await self._wait_for(lambda: second.payload_with_op(OP_IDENTIFY))
        assert second.payload_with_op(OP_RESUME) is None
        assert self.client.session_id is None

    async def test_stop_finishes_run_task(self) -> None:
        await self._connect_and_ready()
        await self.client.stop()
        await asyncio.wait_for(self.task, timeout=1.0)
        assert self.task.done()
