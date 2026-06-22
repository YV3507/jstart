# adapters/onebot_v11/__init__.py
"""
OneBot V11 适配器 — 事件/消息/Bot 的协议前置转换层。

导出三个核心转换器供外部使用：
  - message.py  → 消息模型双向转换（IncomingMessage / OutgoingMessage ↔ OneBotMessage）
  - event.py    → 事件转换（OneBot 原生事件 → 协议无关抽象事件）
  - bot.py      → Bot 适配器（OneBotBot 包装为 BotProtocol）

关联文档：
  - 协议抽象定义：base/
  - 架构设计 - 协议前置：docs/architecture.md#一概述
"""

from .message import (
    incoming_from_onebot,
    outgoing_to_onebot,
    forward_nodes_to_onebot,
)
from .event import (
    message_event_from_onebot,
    notice_event_from_onebot,
)
from .bot import OneBotBotAdapter

__all__ = [
    "incoming_from_onebot",
    "outgoing_to_onebot",
    "forward_nodes_to_onebot",
    "message_event_from_onebot",
    "notice_event_from_onebot",
    "OneBotBotAdapter",
]
