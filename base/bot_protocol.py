# base/bot_protocol.py
from typing import Protocol, Optional, runtime_checkable, List, Any
from dataclasses import dataclass, field

from .message import OutgoingMessage, IncomingMessage, UserId, GroupId, MessageId


@dataclass
class BotSelf:
    user_id: str
    nickname: str = ""


@dataclass
class ForwardNode:
    name: str
    uin: str
    content: OutgoingMessage


@runtime_checkable
class BotProtocol(Protocol):

    @property
    def self_id(self) -> str:
        ...

    async def get_self_info(self) -> BotSelf:
        ...

    async def send_message(
        self,
        target: str,
        message: OutgoingMessage,
        is_group: bool = False,
        reply_to: Optional[MessageId] = None,
    ) -> Optional[MessageId]:
        ...

    async def send_forward(
        self,
        target: str,
        nodes: List[ForwardNode],
        is_group: bool = False,
    ) -> Optional[MessageId]:
        ...

    async def get_message(self, message_id: MessageId) -> Optional[IncomingMessage]:
        ...

    async def get_forward_message(self, message_id: MessageId) -> Optional[List[ForwardNode]]:
        ...

    async def send_poke(
        self,
        target: str,
        user_id: str,
        is_group: bool = False,
    ) -> bool:
        ...

    async def call_api(self, action: str, **params: Any) -> Any:
        ...
