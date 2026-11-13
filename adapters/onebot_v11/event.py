# adapters/onebot_v11/event.py
"""
OneBot V11 事件转换器 — 将 OneBot 原生事件转换为协议无关抽象事件。

职责：
  作为协议前置架构的关键转换层，将 nonebot.adapters.onebot.v11 中的
  各事件类型（消息/通知）转换为 base/events.py 中定义的协议无关事件模型。

转换范围：
  - OneBotMessageEvent → base.events.MessageEvent（消息事件）
  - OneBotPokeNotifyEvent → base.events.NoticeEvent（戳一戳通知）

转换原则：
  - 保持信息完整性：所有 OneBot 特有数据存入 extra 字典
  - 类型统一：user_id/group_id 等字段统一为 str 类型
  - 消息转换：委托 message.incoming_from_onebot() 将 OneBotMessage 转为 IncomingMessage

关联文档：
  - 事件模型定义：base/events.py
  - OneBot 消息转换：adapters/onebot_v11/message.py
  - 协议前置架构：docs/architecture.md
"""

from nonebot.adapters.onebot.v11 import (
    GroupMessageEvent as OneBotGroupMessageEvent,
)
from nonebot.adapters.onebot.v11 import (
    MessageEvent as OneBotMessageEvent,
)
from nonebot.adapters.onebot.v11 import (
    PokeNotifyEvent as OneBotPokeNotifyEvent,
)

from base.events import MessageEvent, NoticeEvent
from base.identity import normalize_group_id, normalize_user_id

from .message import incoming_from_onebot


def message_event_from_onebot(
    event: OneBotMessageEvent,
    self_id: str,
) -> MessageEvent:
    """将 OneBot 原生消息事件转换为协议无关的 MessageEvent。

    群聊/私聊统一转换：群聊时提取 group_id 与群名片（card），
    消息内容委托 incoming_from_onebot() 转换，
    原始事件与发送者信息存入 extra 供下游按需使用。

    Args:
        event: OneBot 原生消息事件（群聊或私聊）
        self_id: 机器人自身 ID

    Returns:
        协议无关的消息事件
    """
    is_group = isinstance(event, OneBotGroupMessageEvent)
    group_id = normalize_group_id(event.group_id) if is_group else None
    user_name = _get_user_name(event)

    onebot_message = event.get_message()
    incoming = incoming_from_onebot(onebot_message)

    return MessageEvent(
        message_id=event.message_id,
        user_id=normalize_user_id(event.user_id),
        self_id=normalize_user_id(self_id),
        is_group=is_group,
        message=incoming,
        group_id=group_id,
        raw_text=event.get_plaintext().strip(),
        user_name=user_name,
        extra={
            "original_event": event,
            "sender": event.sender,
        },
    )


def _get_user_name(event: OneBotMessageEvent) -> str:
    """从 OneBot 事件中提取发送者显示名称。

    群聊时优先使用群名片（card），回退到昵称（nickname），最后回退到 QQ 号。
    私聊时使用昵称，最后回退到 QQ 号。

    Args:
        event: OneBot 消息事件

    Returns:
        用户显示名称
    """
    if isinstance(event, OneBotGroupMessageEvent):
        return event.sender.card or event.sender.nickname or str(event.user_id)
    return event.sender.nickname or str(event.user_id)


def notice_event_from_onebot(
    event: OneBotPokeNotifyEvent,
    self_id: str,
) -> NoticeEvent:
    """将 OneBotPokeNotifyEvent 转换为协议无关的 NoticeEvent。

    Args:
        event: OneBot 戳一戳通知事件
        self_id: 机器人自身 ID

    Returns:
        协议无关的通知事件，notice_type 固定为 "poke"
    """
    return NoticeEvent(
        notice_type="poke",
        user_id=normalize_user_id(event.user_id),
        self_id=normalize_user_id(self_id),
        group_id=normalize_group_id(event.group_id) if event.group_id else None,
        target_id=normalize_user_id(event.target_id),
        extra={"original_event": event},
    )
