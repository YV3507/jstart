# pipeline/message_context_data.py
"""
消息处理上下文数据类

职责：
  - 纯数据容器，存储单次消息处理过程中的全部原始数据和中间结果
  - 通过 from_event() 工厂方法从 NoneBot 事件对象快速构建实例
  - 不包含任何业务逻辑，只为 MessageContext 提供数据承载

与 MessageContext 的关系：
  MessageContext 组合（Composition）此类的实例作为 data 属性，
  通过属性委托（Property Delegation）暴露字段，保持外部 API 兼容。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from nonebot.adapters.onebot.v11 import Bot, MessageEvent, GroupMessageEvent
    from base.events import MessageEvent as BaseMessageEvent
    from base.bot_protocol import BotProtocol

from pipeline.manager import get_conversation_id


@dataclass
class MessageContextData:
    """
    单次消息处理全生命周期的纯数据容器。

    支持两种构造方式：
    - from_event() ：从 NoneBot OneBot 事件构建（传统模式）
    - from_base()  ：从协议无关的 base 事件构建（协议前置模式）

    字段分组说明：
    [事件基本信息] event / bot / user_id / is_group / group_id / message_id
    [协议无关层]   base_event / bot_adapter（协议前置模式使用）
    [用户信息]      user_name / conversation_id
    [消息文本]      raw_text（原始） / user_text（解析后） / final_text（加工后）
    [图片数据]      images_data / ocr_text / captions / _captions
    """

    # ── 事件基本信息（传统 OneBot 模式）───────────────────────────
    event: Optional[MessageEvent] = None
    """NoneBot 原始消息事件对象，用于获取上下文信息和调用 API（传统模式）"""

    bot: Optional[Bot] = None
    """当前连接的 Bot 实例，用于调用 OneBot API（传统模式）"""

    # ── 协议无关层（协议前置模式使用）─────────────────────────────
    base_event: Optional["BaseMessageEvent"] = None
    """协议无关的抽象消息事件（协议前置模式）"""

    bot_adapter: Optional["BotProtocol"] = None
    """协议无关的 Bot 适配器（协议前置模式）"""

    # ── 原始事件引用（协议模式下用于引用/转发解析）────────────────
    original_event: Optional["MessageEvent"] = None
    """原始 NoneBot OneBot 事件，协议模式下仍可用于引用/转发消息解析"""

    original_bot: Optional["Bot"] = None
    """原始 NoneBot Bot 实例，协议模式下仍可用于引用/转发消息解析"""

    # ── 事件基本信息 ─────────────────────────────────────────────
    user_id: int = 0
    """消息发送者的 QQ 号（int 保持向后兼容）"""

    is_group: bool = False
    """是否为群聊消息"""

    group_id: Optional[int] = None
    """群号，私聊时为 None"""

    message_id: int = 0
    """消息 ID，用于去重和回复引用"""

    # ── 用户与会话信息 ────────────────────────────────────────────
    user_name: str = ""
    """用户昵称或群名片（按优先级: 群名片 > 昵称 > QQ号）"""

    conversation_id: str = ""
    """会话唯一标识，格式为 'private_{user_id}' 或 'group_{group_id}'"""

    raw_text: str = ""
    """从事件中提取的纯文本（未经过引用/转发解析）"""

    user_text: str = ""
    """经过引用/转发解析后的用户文本"""

    # ── 机器人自身信息 ────────────────────────────────────────────
    bot_nickname: Optional[str] = None
    """机器人自己的昵称"""

    # ── 图片处理相关的可变中间数据 ─────────────────────────────────
    images_data: List[bytes] = field(default_factory=list)
    """从消息中下载的图片二进制数据列表"""

    ocr_text: str = ""
    """所有图片 OCR 结果的合并文本"""

    captions: List[str] = field(default_factory=list)
    """每张图片的 AI 描述文本列表"""

    _captions: List[str] = field(default_factory=list)
    """captions 副本，用于后台存储任务"""

    final_text: str = ""
    """最终发送给 LLM 的完整用户消息文本"""

    reply_for_memory: str = ""
    """记忆系统应存储的回复版本（如 mermaid 代码文本而非 [mermaid:UUID] 标签）"""

    @classmethod
    def from_event(cls, event, bot) -> "MessageContextData":
        """从 NoneBot 消息事件和 Bot 实例构造数据实例（传统模式）。"""
        from nonebot.adapters.onebot.v11 import GroupMessageEvent
        is_group = isinstance(event, GroupMessageEvent)
        user_id = event.user_id
        group_id = event.group_id if is_group else None
        message_id = event.message_id

        if is_group:
            user_name = (
                event.sender.card or event.sender.nickname or str(user_id)
            )
        else:
            user_name = event.sender.nickname or str(user_id)

        conversation_id = get_conversation_id(user_id, group_id)
        raw_text = event.get_plaintext().strip()

        return cls(
            event=event,
            bot=bot,
            user_id=user_id,
            is_group=is_group,
            group_id=group_id,
            message_id=message_id,
            user_name=user_name,
            conversation_id=conversation_id,
            raw_text=raw_text,
            user_text=raw_text,
        )

    @classmethod
    def from_base(
        cls,
        event: "BaseMessageEvent",
        bot: "BotProtocol",
        original_event: Optional["MessageEvent"] = None,
        original_bot: Optional["Bot"] = None,
    ) -> "MessageContextData":
        """从协议无关的抽象事件和 Bot 适配器构造数据实例（协议前置模式）。

        Args:
            event: 协议无关的抽象消息事件
            bot: 协议无关的 Bot 适配器
            original_event: 原始 NoneBot OneBot 事件（用于引用/转发消息解析）
            original_bot: 原始 NoneBot Bot 实例（用于引用/转发消息解析）
        """
        user_id_val = int(event.user_id) if isinstance(event.user_id, (int, str)) and str(event.user_id).isdigit() else 0
        group_id_val = int(event.group_id) if event.group_id and str(event.group_id).isdigit() else None
        msg_id_val = int(event.message_id) if isinstance(event.message_id, (int, str)) and str(event.message_id).isdigit() else 0

        conversation_id = (
            f"group_{event.group_id}" if event.is_group and event.group_id
            else f"private_{event.user_id}"
        )

        return cls(
            base_event=event,
            bot_adapter=bot,
            original_event=original_event,
            original_bot=original_bot,
            user_id=user_id_val,
            is_group=event.is_group,
            group_id=group_id_val,
            message_id=msg_id_val,
            user_name=event.user_name or str(event.user_id),
            conversation_id=conversation_id,
            raw_text=event.get_plaintext(),
            user_text=event.get_plaintext(),
        )
