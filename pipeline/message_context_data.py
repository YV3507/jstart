# pipeline/message_context_data.py
"""
消息处理上下文数据类

职责：
  - 纯数据容器，存储单次消息处理过程中的全部原始数据和中间结果
  - 通过 from_base() 工厂方法从协议无关事件构建实例
  - 不包含任何业务逻辑，只为 MessageContext 提供数据承载

与 MessageContext 的关系：
  MessageContext 组合（Composition）此类的实例作为 data 属性，
  通过属性委托（Property Delegation）暴露字段，保持外部 API 兼容。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from base.identity import make_conversation_id, normalize_group_id, normalize_user_id

if TYPE_CHECKING:
    from base.bot_protocol import BotProtocol
    from base.events import MessageEvent as BaseMessageEvent


@dataclass
class MessageContextData:
    """
    单次消息处理全生命周期的纯数据容器。

    仅通过 from_base() 构造（协议前置模式），
    字段分组说明：
    [协议无关层]   base_event / bot_adapter
    [原始事件引用] original_event / original_bot（平台相关的引用/转发解析使用）
    [用户信息]      user_id / is_group / group_id / message_id / user_name / conversation_id
    [消息文本]      raw_text（原始） / user_text（解析后） / final_text（加工后）
    [图片数据]      images_data / ocr_text / captions / _captions
    """

    # ── 协议无关层 ────────────────────────────────────────────────
    base_event: "BaseMessageEvent | None" = None
    """协议无关的抽象消息事件"""

    bot_adapter: "BotProtocol | None" = None
    """协议无关的 Bot 适配器"""

    # ── 原始事件引用（用于引用/转发消息解析，需要原始平台 API）───
    original_event: Any | None = None
    """原始平台事件对象，用于引用/转发消息解析"""

    original_bot: Any | None = None
    """原始平台 Bot 实例，用于引用/转发消息解析"""

    # ── 事件基本信息 ─────────────────────────────────────────────
    user_id: str = ""
    """消息发送者 ID，命名空间格式（如 qq:u:123 / wechat:u:wxid）"""

    is_group: bool = False
    """是否为群聊消息"""

    group_id: str | None = None
    """群组 ID，命名空间格式；私聊时为 None"""

    message_id: str | int = 0
    """消息 ID，用于去重和回复引用（OneBot 为 int，微信/官方为 str）"""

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
    bot_nickname: str | None = None
    """机器人自己的昵称"""

    # ── 图片处理相关的可变中间数据 ─────────────────────────────────
    images_data: list[bytes] = field(default_factory=list)
    """从消息中下载的图片二进制数据列表"""

    ocr_text: str = ""
    """所有图片 OCR 结果的合并文本"""

    captions: list[str] = field(default_factory=list)
    """每张图片的 AI 描述文本列表"""

    _captions: list[str] = field(default_factory=list)
    """captions 副本，用于后台存储任务"""

    final_text: str = ""
    """最终发送给 LLM 的完整用户消息文本"""

    reply_for_memory: str = ""
    """记忆系统应存储的回复版本（如 mermaid 代码文本而非 [mermaid:UUID] 标签）"""

    effort: str = "low"
    """当前消息的 effort 级别（"low" | "medium" | "high"），由路由步骤设置。"""

    @classmethod
    def from_base(
        cls,
        event: "BaseMessageEvent",
        bot: "BotProtocol",
        original_event: Any | None = None,
        original_bot: Any | None = None,
    ) -> "MessageContextData":
        """从协议无关的抽象事件和 Bot 适配器构造数据实例（协议前置模式）。

        Args:
            event: 协议无关的抽象消息事件
            bot: 协议无关的 Bot 适配器
            original_event: 原始平台事件（用于引用/转发消息解析）
            original_bot: 原始平台 Bot 实例（用于引用/转发消息解析）
        """
        # 统一为 "{platform}:u:{raw}" / "{platform}:g:{raw}" 命名空间字符串：
        # 微信 wxid、官方 openid 均非数字，不能再 int() 归零（否则权限/限流/记忆串桶）。
        user_id_val = normalize_user_id(event.user_id)
        group_id_val = normalize_group_id(event.group_id) if event.group_id else None
        # message_id 保留平台原始类型：OneBot 为 int，微信/官方为不透明字符串，
        # 直接作为 reply_to 交给适配器处理，不做数值化。
        msg_id_val = event.message_id if event.message_id is not None else 0

        conversation_id = make_conversation_id(
            user_id_val, group_id_val if event.is_group else None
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
            user_name=event.user_name or user_id_val,
            conversation_id=conversation_id,
            raw_text=event.get_plaintext(),
            user_text=event.get_plaintext(),
        )
