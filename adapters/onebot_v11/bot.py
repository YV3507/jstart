# adapters/onebot_v11/bot.py
from typing import Optional, List, Any

from nonebot.adapters.onebot.v11 import Bot as OneBotBot
from nonebot.adapters.onebot.v11 import Message as OneBotMessage
from nonebot.adapters.onebot.v11 import MessageSegment as OneBotMessageSegment

from base.bot_protocol import BotProtocol, BotSelf, ForwardNode
from base.message import OutgoingMessage, OutgoingSegment, IncomingMessage, MessageId
from .message import outgoing_to_onebot, incoming_from_onebot, forward_nodes_to_onebot


def _segment_to_outgoing(seg: Any) -> OutgoingSegment:
    """将 OneBotMessageSegment 转换为 OutgoingSegment"""
    return OutgoingSegment(type=seg.type, data=dict(seg.data))


class OneBotBotAdapter:
    def __init__(self, bot: OneBotBot):
        self._bot = bot

    @property
    def self_id(self) -> str:
        return str(self._bot.self_id)

    async def get_self_info(self) -> BotSelf:
        info = await self._bot.get_login_info()
        return BotSelf(
            user_id=str(info["user_id"]),
            nickname=info.get("nickname", ""),
        )

    async def send_message(
        self,
        target: str,
        message: OutgoingMessage,
        is_group: bool = False,
        reply_to: Optional[MessageId] = None,
    ) -> Optional[MessageId]:
        onebot_msg = outgoing_to_onebot(message)

        if reply_to is not None:
            onebot_msg.insert(
                0,
                OneBotMessageSegment.reply(int(reply_to)),
            )

        try:
            if is_group:
                result = await self._bot.send_group_msg(
                    group_id=int(target),
                    message=onebot_msg,
                )
            else:
                result = await self._bot.send_private_msg(
                    user_id=int(target),
                    message=onebot_msg,
                )
            return result.get("message_id", 0)
        except Exception:
            return None

    async def send_forward(
        self,
        target: str,
        nodes: List[ForwardNode],
        is_group: bool = False,
    ) -> Optional[MessageId]:
        onebot_nodes = forward_nodes_to_onebot(nodes)

        try:
            if is_group:
                result = await self._bot.send_forward_msg(
                    group_id=int(target),
                    messages=onebot_nodes,
                )
            else:
                result = await self._bot.send_private_forward_msg(
                    user_id=int(target),
                    messages=onebot_nodes,
                )
            return result.get("message_id", 0)
        except Exception:
            return None

    async def get_message(self, message_id: MessageId) -> Optional[IncomingMessage]:
        try:
            data = await self._bot.get_msg(message_id=int(message_id))
            raw_message = data.get("message", [])
            if raw_message:
                onebot_msg = OneBotMessage(raw_message)
                return incoming_from_onebot(onebot_msg)
            return None
        except Exception:
            return None

    async def get_forward_message(self, message_id: MessageId) -> Optional[List[ForwardNode]]:
        try:
            data = await self._bot.get_forward_msg(message_id=int(message_id))  # type: ignore[call-arg]
            messages = data.get("messages", [])
            nodes = []
            for msg in messages:
                content = msg.get("content")
                if isinstance(content, OneBotMessage):
                    outgoing = OutgoingMessage(
                        segments=[_segment_to_outgoing(s) for s in content]
                    )
                elif isinstance(content, str):
                    outgoing = OutgoingMessage.text(content)
                else:
                    outgoing = OutgoingMessage.text(str(content) if content else "")

                nodes.append(ForwardNode(
                    name=msg.get("sender_name", ""),
                    uin=str(msg.get("sender_id", "")),
                    content=outgoing,
                ))
            return nodes
        except Exception:
            return None

    async def send_poke(
        self,
        target: str,
        user_id: str,
        is_group: bool = False,
    ) -> bool:
        try:
            if is_group:
                await self._bot.call_api(
                    "group_poke",
                    group_id=int(target),
                    user_id=int(user_id),
                )
            else:
                await self._bot.call_api(
                    "friend_poke",
                    user_id=int(user_id),
                )
            return True
        except Exception:
            return False

    async def call_api(self, action: str, **params: Any) -> Any:
        return await self._bot.call_api(action, **params)
