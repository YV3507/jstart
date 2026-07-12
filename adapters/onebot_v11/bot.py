# adapters/onebot_v11/bot.py
"""
OneBot V11 Bot 协议适配器 — BotProtocol 的 OneBot 实现。

职责：
  将 nonebot.adapters.onebot.v11.Bot 包装为协议前置的 BotProtocol 接口，
  使得主项目管线（handlers/、commands/、pipeline/）通过统一抽象与 OneBot 平台通信。

核心适配方法：
  - send_message()     — 单条消息发送（文本/图片/表情/@）
  - send_forward()     — 合并转发消息发送
  - send_poke()        — 戳一戳操作
  - get_self_info()    — 获取机器人自身信息（昵称/QQ号）
  - get_message()      — 获取单条消息详情
  - get_forward_message() — 获取合并转发消息内容
  - call_api()         — 通用 OneBot API 调用（兜底）

本文件是 adapters/onebot_v11/ 下三文件之一，配合 event.py（事件转换）和
message.py（消息模型转换）共同构成完整的 OneBot 适配器层。

关联文档：
  - 协议抽象定义：base/bot_protocol.py
  - OneBot 事件转换：adapters/onebot_v11/event.py
  - OneBot 消息转换：adapters/onebot_v11/message.py
"""

from typing import Optional, List, Any

from nonebot.adapters.onebot.v11 import Bot as OneBotBot
from nonebot.adapters.onebot.v11 import Message as OneBotMessage
from nonebot.adapters.onebot.v11 import MessageSegment as OneBotMessageSegment

from base.bot_protocol import BotProtocol, BotSelf, ForwardNode
from base.message import OutgoingMessage, OutgoingSegment, IncomingMessage, MessageId
from utils.infra.logger import logger
from .message import outgoing_to_onebot, incoming_from_onebot, forward_nodes_to_onebot


def _segment_to_outgoing(seg: Any) -> OutgoingSegment:
    """将 OneBotMessageSegment 转换为协议无关的 OutgoingSegment。

    Args:
        seg: OneBotMessageSegment 实例

    Returns:
        协议无关的出站消息段
    """
    return OutgoingSegment(type=seg.type, data=dict(seg.data))


class OneBotBotAdapter:
    """
    OneBot V11 协议适配器。

    将 nonebot.adapters.onebot.v11.Bot 的 API 调用包装为
    base.bot_protocol.BotProtocol 接口，使业务代码与 OneBot 平台解耦。

    协议前置模式下由 handlers/message.py 创建实例并传入 MessageContext。
    传统模式下也可由 event_bindings.py 创建用于命令处理。

    使用方式：
        bot_adapter = OneBotBotAdapter(nonebot_bot)
        info = await bot_adapter.get_self_info()
        await bot_adapter.send_message("123456", OutgoingMessage.text("你好"))
    """
    def __init__(self, bot: OneBotBot):
        self._bot = bot

    @property
    def self_id(self) -> str:
        """返回机器人自身的 QQ 号。"""
        return str(self._bot.self_id)

    async def get_self_info(self) -> BotSelf:
        """获取机器人自身信息（QQ 号和昵称）。

        Returns:
            BotSelf 实例，包含 user_id 和 nickname
        """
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
        """发送单条消息到指定目标。

        支持文本、图片、表情、@、引用回复等多种段类型。
        引用回复通过在最前面插入 reply 段实现。

        Args:
            target: 目标群号或 QQ 号（字符串）
            message: 协议无关的出站消息
            is_group: 是否为群聊消息
            reply_to: 引用的消息 ID，非 None 时消息会带回复

        Returns:
            发送成功时返回消息 ID，失败时返回 None
        """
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
        except Exception as e:
            logger.warning(f"OneBot 消息发送失败 (target={target}, is_group={is_group}): {e}")
            return None

    async def send_forward(
        self,
        target: str,
        nodes: List[ForwardNode],
        is_group: bool = False,
    ) -> Optional[MessageId]:
        """发送合并转发消息。

        将多条消息以合并转发（聊天记录）形式发送。
        每条消息可以有不同的发送者名称和 QQ 号。

        Args:
            target: 目标群号或 QQ 号
            nodes: 转发节点列表，每个节点包含发送者信息和消息内容
            is_group: 是否为群聊消息

        Returns:
            发送成功时返回消息 ID，失败时返回 None
        """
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
        """根据消息 ID 获取单条消息的详细内容。

        Args:
            message_id: 消息 ID

        Returns:
            协议无关的入站消息，获取失败时返回 None
        """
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
        """获取合并转发消息的详细内容（所有节点）。

        Args:
            message_id: 合并转发消息的 ID

        Returns:
            转发节点列表，每个节点包含发送者昵称、QQ 号和消息内容。失败时返回 None。
        """
        try:
            # OneBot v11 标准参数名为 id(str)，类型桩声明 id: str
            data = await self._bot.get_forward_msg(id=str(message_id))
            # NapCat 兼容：字段名差异（标准 "message" vs NapCat "messages"/"content"）
            raw_list = (
                data.get("message")
                or data.get("messages")
                or data.get("content")
                or []
            )
            nodes = []
            for msg in raw_list:
                # NapCat 兼容：发送者字段差异
                # 标准 OneBot v11：sender.nickname / sender.user_id
                # NapCat 扩展格式：sender_name / sender_id（扁平字段）
                sender = msg.get("sender") or {}
                name = (
                    msg.get("sender_name")
                    or sender.get("nickname")
                    or ""
                )
                uin = str(
                    msg.get("sender_id")
                    or sender.get("user_id")
                    or "0"
                )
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
                    name=name,
                    uin=uin,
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
        """发送戳一戳（群内或好友）。

        Args:
            target: 群号（群内戳）或 QQ 号（好友戳）
            user_id: 被戳的用户 QQ 号
            is_group: 是否为群内戳一戳

        Returns:
            True 表示成功，False 表示失败
        """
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
        """直接调用 OneBot API（兜底方法）。

        当 BotProtocol 标准方法不能满足需求时使用此方法直接调用
        OneBot 协议定义的任意 API。

        Args:
            action: OneBot API 动作名（如 "get_group_list"）
            **params: API 参数

        Returns:
            API 返回的原始数据
        """
        return await self._bot.call_api(action, **params)
