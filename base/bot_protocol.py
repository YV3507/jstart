# base/bot_protocol.py
"""
Bot 协议抽象（PEP 544 Protocol）。

定义平台无关的 Bot 接口，使所有业务代码与具体协议（OneBot、微信等）解耦。
各平台适配器需实现此 Protocol 中定义的所有方法。

设计原则：
  - 所有方法签名仅使用 base/message.py 中定义的抽象类型
  - 适配器在内部完成平台原生 API ↔ 抽象类型的双向转换
  - BotProtocol 可在运行时用 isinstance() 判断（runtime_checkable）

使用方式：
    # 业务代码中这样使用（不关心具体协议）
    bot: BotProtocol = get_current_bot()
    await bot.send_message(target="123", message=OutgoingMessage.text("hello"))

关联文档：
  - 协议适配器实现：adapters/onebot_v11/bot.py, adapters/wechat/bot.py
  - 事件模型：base/events.py
"""

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from .message import IncomingMessage, MessageId, OutgoingMessage


@dataclass
class BotSelf:
    """Bot 自身信息。

    Attributes:
        user_id: Bot 在当前平台的用户 ID
        nickname: Bot 在当前平台的昵称/用户名
    """
    user_id: str
    nickname: str = ""


@dataclass
class ForwardNode:
    """合并转发消息节点。

    表示合并转发消息中的一条子消息。
    支持两种模式：
      1. 自定义节点：设置 name + uin + content
      2. 引用节点：仅设置 ref_id（引用已有消息）

    Attributes:
        name: 发送者显示名称（自定义节点）
        uin: 发送者 ID（自定义节点）
        content: 消息内容（自定义节点）
        ref_id: 引用的已有消息 ID（引用节点，与前三者互斥）
    """
    name: str = ""
    uin: str = ""
    content: OutgoingMessage = field(default_factory=lambda: OutgoingMessage(segments=[]))
    ref_id: str | None = None


@runtime_checkable
class BotProtocol(Protocol):
    """Bot 协议抽象接口。

    各平台适配器需实现此接口中定义的所有异步方法。
    """

    @property
    def self_id(self) -> str:
        """返回 Bot 在当前平台的自身 ID。"""
        ...

    async def get_self_info(self) -> BotSelf:
        """获取 Bot 自身信息。

        Returns:
            BotSelf 包含 user_id 和 nickname
            获取失败时（网络异常或 API 不支持）返回默认值
        """
        ...

    async def send_message(
        self,
        target: str,
        message: OutgoingMessage,
        is_group: bool = False,
        reply_to: MessageId | None = None,
    ) -> MessageId | None:
        """发送消息到指定目标。

        Args:
            target: 目标 ID（群号或用户 ID，字符串格式）
            message: 要发送的出站消息
            is_group: 是否为群聊消息
            reply_to: 可选，要回复的消息 ID（引用回复）

        Returns:
            发送成功后的消息 ID，失败返回 None
        """
        ...

    async def send_forward(
        self,
        target: str,
        nodes: list[ForwardNode],
        is_group: bool = False,
    ) -> MessageId | None:
        """发送合并转发消息。

        Args:
            target: 目标 ID
            nodes: 转发消息节点列表
            is_group: 是否为群聊

        Returns:
            合并转发消息 ID，失败返回 None
        """
        ...

    async def get_message(self, message_id: MessageId) -> IncomingMessage | None:
        """根据消息 ID 获取消息内容。

        Args:
            message_id: 要获取的消息 ID

        Returns:
            消息内容，消息不存在或获取失败返回 None
        """
        ...

    async def get_forward_message(self, message_id: MessageId) -> list[ForwardNode] | None:
        """获取合并转发消息的详细内容（展开所有子节点）。

        Args:
            message_id: 合并转发消息 ID

        Returns:
            转发节点列表，获取失败返回 None
        """
        ...

    async def send_poke(
        self,
        target: str,
        user_id: str,
        is_group: bool = False,
    ) -> bool:
        """发送戳一戳（Poke）消息。

        Args:
            target: 目标群号或用户 ID
            user_id: 要戳的用户 ID
            is_group: 是否为群聊

        Returns:
            是否发送成功
        """
        ...

    async def call_api(self, action: str, **params: Any) -> Any:
        """调用平台原生 API（绕过抽象层，用于适配器特有功能）。

        Args:
            action: API 动作名称（如 "get_group_member_list"）
            **params: API 参数

        Returns:
            API 返回结果，格式取决于具体平台
        """
        ...


# =============================================================================
# 能力声明（可选扩展点）
# =============================================================================
# 不同平台的能力差异很大（微信只有纯文本、官方 QQ Bot 无历史消息查询等）。
# 适配器通过 `capabilities: frozenset[str]` 属性声明自身支持的能力，
# 业务层用 supports() 判定，避免散落的 `if platform == ...` 分支。

CAP_SEND_TEXT = "send_text"
CAP_SEND_AT = "send_at"
CAP_SEND_REPLY = "send_reply"
CAP_SEND_MEDIA = "send_media"
CAP_SEND_FORWARD = "send_forward"
CAP_SEND_POKE = "send_poke"
CAP_GET_MESSAGE = "get_message"
CAP_GET_FORWARD = "get_forward_message"
CAP_MSG_HISTORY = "get_msg_history"
CAP_EMOJI_REACTION = "emoji_reaction"
CAP_GROUP_SIGN = "group_sign"
CAP_ONLINE_STATUS = "online_status"


def supports(bot: Any, capability: str) -> bool:
    """判断 bot 适配器是否支持某能力。

    约定：
      - 适配器声明 ``capabilities: frozenset[str]`` 时，按声明精确判定；
      - 未声明（旧适配器 / 测试替身）时视为全支持，保持向后兼容。

    能力受限的适配器（如微信仅纯文本）应显式列出所支持的能力。
    """
    caps = getattr(bot, "capabilities", None)
    if not isinstance(caps, (set, frozenset)):
        return True
    return capability in caps
