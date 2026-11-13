# adapters/wechat/adapter.py
"""
微信协议适配器注册层（ProtocolAdapter 实现）。

职责：
  把 WeChatBot SDK 一侧的 Bot 与事件转换接入「协议前置」注册表
  （adapters/__init__.py 中的 set_adapter()/get_adapter()），
  使微信桥接与 OneBot 走同一套抽象，便于后续新增官方 QQ Bot 等平台。

与 adapters/wechat/bot.py 的分工：
  - bot.py：BotProtocol 实现（发送、状态、登录生命周期）
  - adapter.py：协议注册/事件转换（本文件），不持有连接状态

身份约定见 base/identity.py：微信用户为 `wechat:u:<wx_user_id>`，
机器人自身为 `wechat:bot`；不再使用伪 QQ 号作为身份。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from base.identity import make_bot_id

from .bot import WeChatBotAdapter
from .event import wechat_message_to_base_event

if TYPE_CHECKING:
    from base.events import MessageEvent, NoticeEvent


class WeChatProtocolAdapter:
    """微信桥接的 ProtocolAdapter 实现。

    微信桥接的消息入口在 WeChatBotAdapter._handle_incoming_message() 中
    已直接构造 MessageEvent；本类主要用于统一注册与能力声明，
    让「当前协议」在业务层可被查询，而不必依赖平台分支。
    """

    platform = "wechat"

    def create_bot_adapter(self, bot):
        """返回 BotProtocol 适配器实例（WeChatBotAdapter 自身即实现）。"""
        if isinstance(bot, WeChatBotAdapter):
            return bot
        # 兼容测试中的轻量假 Bot：直接返回，调用方只依赖 BotProtocol 鸭子类型
        return bot

    def convert_message_event(self, event, self_id: str) -> MessageEvent:
        """把微信 SDK 原始消息转换为协议无关 MessageEvent。"""
        wx_user_id = getattr(event, "user_id", None) or self_id
        return wechat_message_to_base_event(event, wx_user_id)

    def convert_notice_event(self, event, self_id: str) -> NoticeEvent | None:
        """微信桥接暂无通知事件；保留接口供后续扩展（群变更、撤回等）。"""
        return None

    @property
    def bot_id(self) -> str:
        """微信桥接机器人自身 ID。"""
        return make_bot_id("wechat")


__all__ = ["WeChatProtocolAdapter"]
