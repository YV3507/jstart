# core/event_bus.py
"""最小事件总线内核（agent-only P1 前置，接口可扩展）。

背景（docs/TODO.md 1.2 / 1.5#25）：P1 的 AgentSession 需要按「事件」组织入站消息；
完整事件系统属于 ADR-0019 P2（TODO 二.3），可能大改。因此这里只提供**稳定、
最小**的发布/订阅内核，会话层等消费者只依赖该接口，后续可替换为 ADR-0019 实现。

约定：
  - 同步/异步处理器都支持；异步处理器由 publish 依次 await。
  - 单个处理器异常只记录日志，不影响其他订阅者。
  - publish 永不向调用方抛异常（入站路径必须稳定）。
"""

from __future__ import annotations

import asyncio
import inspect
from collections import defaultdict
from typing import Any

from utils.infra.logger import logger

# 入站消息主题（P1 会话层消费）
TOPIC_INBOUND_MESSAGE = "inbound.message"


class EventBus:
    """极简同步/异步发布订阅总线。"""

    def __init__(self) -> None:
        self._subscribers: dict[str, list[Any]] = defaultdict(list)
        self._lock = asyncio.Lock()

    def subscribe(self, topic: str, handler: Any) -> Any:
        """订阅主题，返回可调用的取消订阅函数。"""
        if not callable(handler):
            raise TypeError("handler 必须可调用")
        self._subscribers[topic].append(handler)

        def _unsubscribe() -> None:
            self.unsubscribe(topic, handler)

        return _unsubscribe

    def unsubscribe(self, topic: str, handler: Any) -> None:
        handlers = self._subscribers.get(topic)
        if not handlers:
            return
        try:
            handlers.remove(handler)
        except ValueError:
            return

    def subscriber_count(self, topic: str) -> int:
        return len(self._subscribers.get(topic, ()))

    async def publish(self, topic: str, payload: Any = None) -> int:
        """发布事件，返回成功处理的订阅者数量；永不抛异常。"""
        handlers = list(self._subscribers.get(topic, ()))
        delivered = 0
        for handler in handlers:
            try:
                result = handler(topic, payload)
                if inspect.isawaitable(result):
                    await result
                delivered += 1
            except Exception as exc:  # 入站路径必须稳定：单订阅者异常不影响其他订阅者
                logger.warning(f"事件处理器异常（topic={topic}）：{exc}")
        return delivered

    def clear(self) -> None:
        self._subscribers.clear()


_bus: EventBus | None = None


def get_event_bus() -> EventBus:
    """进程级单例事件总线。"""
    global _bus
    if _bus is None:
        _bus = EventBus()
    return _bus


def reset_event_bus() -> None:
    """重置单例（测试用）。"""
    global _bus
    _bus = None
