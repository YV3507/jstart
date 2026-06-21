# adapters/onebot_v11/event.py
from nonebot.adapters.onebot.v11 import (
    MessageEvent as OneBotMessageEvent,
    GroupMessageEvent as OneBotGroupMessageEvent,
    PokeNotifyEvent as OneBotPokeNotifyEvent,
)

from base.events import MessageEvent, NoticeEvent
from .message import incoming_from_onebot


def message_event_from_onebot(
    event: OneBotMessageEvent,
    self_id: str,
) -> MessageEvent:
    is_group = isinstance(event, OneBotGroupMessageEvent)
    group_id = str(event.group_id) if is_group else None
    user_name = _get_user_name(event)

    onebot_message = event.get_message()
    incoming = incoming_from_onebot(onebot_message)

    return MessageEvent(
        message_id=event.message_id,
        user_id=str(event.user_id),
        self_id=self_id,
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
    if isinstance(event, OneBotGroupMessageEvent):
        return event.sender.card or event.sender.nickname or str(event.user_id)
    return event.sender.nickname or str(event.user_id)


def notice_event_from_onebot(
    event: OneBotPokeNotifyEvent,
    self_id: str,
) -> NoticeEvent:
    return NoticeEvent(
        notice_type="poke",
        user_id=str(event.user_id),
        self_id=self_id,
        group_id=str(event.group_id) if event.group_id else None,
        target_id=str(event.target_id),
        extra={"original_event": event},
    )
