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

from utils.infra.logger import logger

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
    user_id: int = 0
    """消息发送者的 QQ 号（int 保持向后兼容）"""

    is_group: bool = False
    """是否为群聊消息"""

    group_id: int | None = None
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
        user_id_val = int(event.user_id) if isinstance(event.user_id, (int, str)) and str(event.user_id).isdigit() else 0
        group_id_val = int(event.group_id) if event.group_id and str(event.group_id).isdigit() else None
        msg_id_val = int(event.message_id) if isinstance(event.message_id, (int, str)) and str(event.message_id).isdigit() else 0

        # 非数字 ID（如未来第三方平台的 "wx_abc123"）会被归 0/None：
        # user_id=0 会让权限、限流、记忆全部串扰到同一用户，必须告警便于排查。
        if user_id_val == 0 and event.user_id not in (None, "", 0, "0"):
            logger.warning(
                f"无法解析 user_id={event.user_id!r}（非数字），已归 0——"
                f"权限/限流/记忆将共享同一桶，请检查平台事件转换"
            )
        if group_id_val is None and event.group_id:
            logger.warning(
                f"无法解析 group_id={event.group_id!r}（非数字），已置 None——"
                f"群消息可能被当作私聊处理"
            )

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
