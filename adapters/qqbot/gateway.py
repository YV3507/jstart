# adapters/qqbot/gateway.py
"""官方 QQ Bot WebSocket 网关客户端。

协议参考：
``https://bot.q.qq.com/wiki/develop/api-v2/dev-prepare/event-emit/websocket.html``

连接生命周期：
  1. ``GET /gateway/bot`` 获取 ``wss`` 地址与分片建议；
  2. 建立 WebSocket → 收到 ``op=10 Hello``（心跳周期）；
  3. 发送 ``op=2 Identify``（首次）或 ``op=6 Resume``（断线恢复）；
  4. 周期发送 ``op=1 心跳``，期待 ``op=11 ACK``；
  5. 事件 ``op=0 Dispatch`` 交给 ``on_dispatch``；``op=7/9`` 触发重新连接。

只依赖标准库 + ``websockets``（由 ``uvicorn[standard]`` 提供）。为便于测试，
连接工厂与 token 提供者均可注入。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from typing import Any

from utils.infra.logger import logger

OP_DISPATCH = 0
OP_HEARTBEAT = 1
OP_IDENTIFY = 2
OP_RESUME = 6
OP_RECONNECT = 7
OP_INVALID_SESSION = 9
OP_HELLO = 10
OP_HEARTBEAT_ACK = 11

DEFAULT_GATEWAY_URL = "wss://api.sgroup.qq.com/websocket"

# 心跳周期下限（秒）：避免异常 Hello 值导致忙等。
_MIN_HEARTBEAT_INTERVAL = 0.05
# 连续多少个心跳周期收不到 ACK 才判定连接失效并重连（容忍偶发丢包/抖动）
_MAX_MISSED_HEARTBEATS = 2


class GatewayError(RuntimeError):
    """网关协议错误（Hello 缺失、载荷非法等）。"""


class GatewayReconnect(Exception):
    """内部信号：需要重新连接（保留或清空会话由调用点决定）。"""


def _default_connect() -> Any:
    """惰性导入 websockets 的 connect（避免无网关场景的硬依赖）。"""
    try:  # websockets >= 14
        from websockets.asyncio.client import connect
    except ImportError:  # pragma: no cover - 兼容 websockets 12/13
        from websockets import connect
    return connect


class GatewayClient:
    """官方 QQ Bot WebSocket 网关长连接客户端。

    Args:
        api: 提供 ``async request("GET", "/gateway/bot")`` 的客户端（通常是 QQBotAPI）。
        token_provider: ``async () -> str``，返回最新 access_token。
        intents: 事件订阅位图（``GROUP_AND_C2C_EVENT = 1 << 25``）。
        shard: ``(shard_index, shard_count)``；无需分片用 ``(0, 1)``。
        connect: 可选连接工厂，默认 ``websockets.connect``（测试可注入）。
        on_dispatch: 事件回调，接收完整 dispatch payload（含 t/d/s）。
        reconnect_delay/max_reconnect_delay: 断线重连指数退避上下限（秒）。
        gateway_url: 可选固定网关地址（跳过 ``/gateway/bot`` 查询，测试用）。
    """

    def __init__(
        self,
        api: Any,
        *,
        token_provider: Any,
        intents: int,
        shard: tuple[int, int] = (0, 1),
        connect: Any = None,
        on_dispatch: Any = None,
        reconnect_delay: float = 5.0,
        max_reconnect_delay: float = 60.0,
        gateway_url: str | None = None,
    ) -> None:
        if intents <= 0:
            raise ValueError("intents 必须为正整数")
        self._api = api
        self._token_provider = token_provider
        self._intents = intents
        self._shard_index, self._shard_count = shard
        self._connect = connect
        self._on_dispatch = on_dispatch
        self._reconnect_delay = reconnect_delay
        self._max_reconnect_delay = max_reconnect_delay
        self._gateway_url = gateway_url

        self._stopping = False
        self._session_id: str | None = None
        self._seq: int | None = None
        self._ws: Any = None
        self._heartbeat_interval = 41.0
        self._heartbeat_task: asyncio.Task | None = None
        self._ack_pending = False
        self._missed_acks = 0
        # 连接状态（供 WebUI / 健康检查区分「连上网关」与「完成鉴权」）
        self._connected = False
        self._ready = False

    # ── 对外 API ────────────────────────────────────────────────────

    @property
    def session_id(self) -> str | None:
        """当前会话 ID（保存成功后可 Resume）。"""
        return self._session_id

    @property
    def connected(self) -> bool:
        """WebSocket 是否已建立（TCP/WS 握手成功，未必完成鉴权）。"""
        return self._connected

    @property
    def ready(self) -> bool:
        """是否已完成 READY/RESUMED 鉴权（可接收事件）。"""
        return self._ready

    async def run(self) -> None:
        """运行网关循环，直到 ``stop()`` 或任务取消。"""
        if self._connect is None:
            self._connect = _default_connect()
        delay = self._reconnect_delay
        while not self._stopping:
            try:
                await self._run_once()
                delay = self._reconnect_delay
            except asyncio.CancelledError:
                raise
            except GatewayReconnect as exc:
                logger.info("QQBot 网关重连：%s", exc)
            except Exception as exc:
                logger.warning("QQBot 网关异常：%s", exc)
            if self._stopping:
                break
            logger.info(
                "QQBot 网关将在 %.1fs 后重连（resume=%s）",
                delay,
                bool(self._session_id),
            )
            await asyncio.sleep(delay)
            delay = min(delay * 2, self._max_reconnect_delay)

    async def stop(self) -> None:
        """停止网关并关闭当前连接。"""
        self._stopping = True
        self._stop_heartbeat()
        self._connected = False
        self._ready = False
        ws = self._ws
        self._ws = None
        if ws is not None:
            with contextlib.suppress(Exception):
                await ws.close()

    # ── 单次连接 ────────────────────────────────────────────────────

    async def _run_once(self) -> None:
        url = self._gateway_url or await self._resolve_gateway_url()
        async with self._connect(url) as ws:
            self._ws = ws
            self._connected = True
            self._ready = False
            try:
                hello = self._decode(await ws.recv())
                if hello.get("op") != OP_HELLO:
                    raise GatewayError(f"首个包不是 Hello：{hello.get('op')}")
                self._apply_interval((hello.get("d") or {}).get("heartbeat_interval"))
                await self._authenticate(ws)
                self._start_heartbeat()
                async for raw in ws:
                    await self._handle_payload(self._decode(raw))
            finally:
                self._stop_heartbeat()
                self._ws = None
                self._ack_pending = False
                self._connected = False
                self._ready = False
        self._missed_acks = 0

    async def _resolve_gateway_url(self) -> str:
        data = await self._api.request("GET", "/gateway/bot")
        return str(data.get("url") or DEFAULT_GATEWAY_URL)

    async def _authenticate(self, ws: Any) -> None:
        token = str(await self._token_provider())
        if self._session_id is not None and self._seq is not None:
            payload = {
                "op": OP_RESUME,
                "d": {
                    "token": f"QQBot {token}",
                    "session_id": self._session_id,
                    "seq": self._seq,
                },
            }
        else:
            payload = {
                "op": OP_IDENTIFY,
                "d": {
                    "token": f"QQBot {token}",
                    "intents": self._intents,
                    "shard": [self._shard_index, self._shard_count],
                    "properties": {
                        "$os": "linux",
                        "$browser": "jstart",
                        "$device": "jstart",
                    },
                },
            }
        await ws.send(json.dumps(payload))

    # ── 收包处理 ────────────────────────────────────────────────────

    async def _handle_payload(self, payload: dict[str, Any]) -> None:
        op = payload.get("op")
        if op == OP_HEARTBEAT_ACK:
            self._ack_pending = False
            self._missed_acks = 0
            return
        if op == OP_HELLO:
            self._apply_interval((payload.get("d") or {}).get("heartbeat_interval"))
            return
        if op == OP_DISPATCH:
            self._seq = payload.get("s", self._seq)
            event_type = str(payload.get("t") or "")
            data = payload.get("d") or {}
            if event_type == "READY":
                self._session_id = str(data.get("session_id") or "") or None
                self._ready = True
                logger.success("QQBot 网关鉴权成功（READY session=%s）", self._session_id)
                return
            if event_type == "RESUMED":
                self._ready = True
                logger.info("QQBot 网关会话已恢复（RESUMED）")
                return
            if self._on_dispatch is not None:
                try:
                    await self._on_dispatch(payload)
                except Exception as exc:
                    logger.error("QQBot 事件处理异常：%s", exc, exc_info=True)
            return
        if op == OP_RECONNECT:
            raise GatewayReconnect("服务端要求重连（op=7）")
        if op == OP_INVALID_SESSION:
            self._session_id = None
            self._seq = None
            raise GatewayReconnect("会话失效（op=9），改为重新 Identify")

    # ── 心跳 ────────────────────────────────────────────────────────

    def _apply_interval(self, interval_ms: Any) -> None:
        try:
            seconds = float(interval_ms) / 1000.0
        except (TypeError, ValueError):
            return
        self._heartbeat_interval = max(seconds, _MIN_HEARTBEAT_INTERVAL)

    def _start_heartbeat(self) -> None:
        self._stop_heartbeat()
        self._ack_pending = False
        self._missed_acks = 0
        self._heartbeat_task = asyncio.create_task(self._heartbeat_loop())

    def _stop_heartbeat(self) -> None:
        task = self._heartbeat_task
        self._heartbeat_task = None
        if task is not None and not task.done():
            task.cancel()

    async def _heartbeat_loop(self) -> None:
        ws = self._ws
        while ws is not None and not self._stopping:
            await asyncio.sleep(self._heartbeat_interval)
            if self._stopping:
                return
            if self._ack_pending:
                # 容忍偶发丢包：连续多个周期未收到 ACK 才判定连接失效，
                # 避免单次抖动就断线重连（会导致消息处理窗口被重置）。
                self._missed_acks += 1
                if self._missed_acks >= _MAX_MISSED_HEARTBEATS:
                    logger.warning(
                        "QQBot 心跳连续 %d 个周期未收到 ACK，主动断开以触发重连",
                        self._missed_acks,
                    )
                    with contextlib.suppress(Exception):
                        await ws.close()
                    return
                logger.debug(
                    "QQBot 心跳未收到 ACK（%d/%d），继续等待",
                    self._missed_acks, _MAX_MISSED_HEARTBEATS,
                )
            else:
                self._missed_acks = 0
            self._ack_pending = True
            try:
                await ws.send(json.dumps({"op": OP_HEARTBEAT, "d": self._seq}))
            except Exception:
                return

    @staticmethod
    def _decode(raw: Any) -> dict[str, Any]:
        if isinstance(raw, (bytes, bytearray)):
            raw = raw.decode("utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise GatewayError("网关载荷不是 JSON 对象")
        return data


__all__ = [
    "DEFAULT_GATEWAY_URL",
    "GatewayClient",
    "GatewayError",
    "GatewayReconnect",
]
