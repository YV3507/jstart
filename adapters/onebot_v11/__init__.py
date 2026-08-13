# adapters/onebot_v11/__init__.py
"""
OneBot V11 适配器 — 事件/消息/Bot 的协议前置转换层。

导出三个核心转换器供外部使用：
  - message.py  → 消息模型双向转换（IncomingMessage / OutgoingMessage ↔ OneBotMessage）
  - event.py    → 事件转换（OneBot 原生事件 → 协议无关抽象事件）
  - bot.py      → Bot 适配器（OneBotBot 包装为 BotProtocol）

同时提供 OneBotProtocolAdapter，实现 adapters.ProtocolAdapter 接口，
供 adapters.set_adapter() 注册为当前协议适配器。

关联文档：
  - 协议抽象定义：base/
  - 架构设计 - 协议前置：docs/architecture.md#一概述
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from adapters import ProtocolAdapter

from .bot import OneBotBotAdapter
from .event import (
    message_event_from_onebot,
    notice_event_from_onebot,
)
from .message import (
    forward_nodes_to_onebot,
    incoming_from_onebot,
    outgoing_to_onebot,
)

if TYPE_CHECKING:
    from base.bot_protocol import BotProtocol
    from base.events import MessageEvent, NoticeEvent


class OneBotProtocolAdapter(ProtocolAdapter):
    """OneBot V11 协议适配器 — 实现 ProtocolAdapter 接口。"""

    def create_bot_adapter(self, bot: Any) -> BotProtocol:
        """将 OneBot Bot 对象包装为 BotProtocol 适配器。"""
        return OneBotBotAdapter(bot)

    def convert_message_event(self, event: Any, self_id: str) -> MessageEvent:
        """将 OneBot 原生消息事件转换为协议无关 MessageEvent。"""
        return message_event_from_onebot(event, self_id)

    def convert_notice_event(self, event: Any, self_id: str) -> NoticeEvent:
        """将 OneBot 原生通知事件转换为协议无关 NoticeEvent。"""
        return notice_event_from_onebot(event, self_id)


__all__ = [
    "OneBotBotAdapter",
    "OneBotProtocolAdapter",
    "forward_nodes_to_onebot",
    "incoming_from_onebot",
    "message_event_from_onebot",
    "notice_event_from_onebot",
    "outgoing_to_onebot",
]
