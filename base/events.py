# base/events.py
from dataclasses import dataclass, field
from typing import Optional, List

from .message import IncomingMessage, IncomingSegment, UserId, GroupId, MessageId


@dataclass
class MessageEvent:
    message_id: MessageId
    user_id: UserId
    self_id: UserId
    is_group: bool
    message: IncomingMessage = field(default_factory=IncomingMessage)
    group_id: Optional[GroupId] = None
    raw_text: str = ""
    user_name: str = ""
    extra: dict = field(default_factory=dict)

    def get_plaintext(self) -> str:
        return self.message.get_plaintext() or self.raw_text

    def is_mentioned(self) -> bool:
        for seg in self.message.segments:
            if seg.type == "at":
                target = seg.data.get("qq", "")
                if target == "all" or str(target) == str(self.self_id):
                    return True
        return False


@dataclass
class NoticeEvent:
    notice_type: str
    user_id: UserId
    self_id: UserId
    group_id: Optional[GroupId] = None
    target_id: Optional[UserId] = None
    extra: dict = field(default_factory=dict)
