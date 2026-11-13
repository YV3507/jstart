# base/events.py
"""
协议无关的事件模型定义。

定义消息事件和通知事件的抽象数据结构，
使所有业务代码与具体平台的事件格式解耦。

设计原则：
  - 适配器负责将平台原生事件转换为此处定义的抽象事件
  - 业务代码（handlers/、commands/、pipeline/）只依赖此处的事件模型
  - 统一 user_id/group_id 的类型为 Union[str, int]，兼容各平台

使用方式：
    # 适配器中转换
    event = MessageEvent(
        message_id=raw_event.message_id,
        user_id=raw_event.user_id,
        ...
    )

关联文档：
  - 消息模型：base/message.py
  - Bot 协议：base/bot_protocol.py
  - 事件转换：adapters/onebot_v11/event.py, adapters/wechat/event.py
"""

from dataclasses import dataclass, field

from .identity import ALL_AT_TARGET, same_id
from .message import GroupId, IncomingMessage, MessageId, UserId


@dataclass
class MessageEvent:
    """协议无关的消息事件。

    表示一条收到的用户消息，由适配器从平台原生事件转换而来。
    业务代码通过此数据结构获取消息内容和上下文信息。

    Attributes:
        message_id: 消息 ID
        user_id: 发送者 ID
        self_id: Bot 自身 ID（可用于判断 @ 目标）
        is_group: 是否为群聊消息
        message: 入站消息内容（段列表）
        group_id: 群聊 ID，私聊时为 None
        raw_text: 原始文本（未经过消息段解析的纯文本）
        user_name: 发送者显示名称（群名片/昵称）
        extra: 额外信息字典（各平台特有的附加数据）
    """
    message_id: MessageId
    user_id: UserId
    self_id: UserId
    is_group: bool
    message: IncomingMessage = field(default_factory=IncomingMessage)
    group_id: GroupId | None = None
    raw_text: str = ""
    user_name: str = ""
    extra: dict = field(default_factory=dict)

    def get_plaintext(self) -> str:
        """获取消息的纯文本内容。

        优先从 message 中提取，回退到 raw_text。
        一般使用此方法而非直接访问 raw_text。
        """
        return self.message.get_plaintext() or self.raw_text

    def is_mentioned(self) -> bool:
        """检查 Bot 是否在消息中被 @。

        优先使用适配器给出的显式标记（``extra["at_self"]``，如官方 QQ Bot
        的 GROUP_AT_MESSAGE_CREATE / 全量模式 mentions 含机器人），
        否则遍历消息段，检查是否有 @ 目标等于 Bot 自身 ID 或 @all。
        """
        if self.extra.get("at_self"):
            return True
        for seg in self.message.segments:
            if seg.type == "at":
                target = seg.data.get("qq", "")
                if target == ALL_AT_TARGET:
                    return True
                if same_id(target, self.self_id):
                    return True
        return False


@dataclass
class NoticeEvent:
    """协议无关的通知事件。

    表示一条非消息类的平台事件（如戳一戳、群成员变动等）。

    Attributes:
        notice_type: 通知类型标识（如 "poke"、"group_increase" 等）
        user_id: 触发通知的用户 ID
        self_id: Bot 自身 ID
        group_id: 关联群聊 ID，私聊/非群事件时为 None
        target_id: 通知的目标用户 ID（如被戳的用户）
        extra: 额外信息字典
    """
    notice_type: str
    user_id: UserId
    self_id: UserId
    group_id: GroupId | None = None
    target_id: UserId | None = None
    extra: dict = field(default_factory=dict)
