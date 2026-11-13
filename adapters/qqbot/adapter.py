# adapters/qqbot/adapter.py
"""
官方 QQ Bot 协议适配器注册层（ProtocolAdapter 实现）。

职责：
  把官方 QQ Bot 的 Bot 实现与事件转换接入「协议前置」注册表
  （adapters/__init__.py 中的 set_adapter()/get_adapter()），
  使官方 bot 与 OneBot / 微信走同一套抽象。

与 adapters/qqbot/bot.py 的分工：
  - bot.py：BotProtocol 实现（HTTP 发送、能力声明）；
  - adapter.py：协议注册/事件转换（本文件），不持有连接状态。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from base.identity import PLATFORM_QQBOT, make_bot_id

from .bot import QQBotAdapter
from .event import convert_message_event

if TYPE_CHECKING:
    from base.events import MessageEvent


class QQBotProtocolAdapter:
    """官方 QQ Bot 的 ProtocolAdapter 实现。"""

    platform = PLATFORM_QQBOT

    def create_bot_adapter(self, bot: Any):
        """返回 BotProtocol 适配器实例；测试替身原样返回。"""
        if isinstance(bot, QQBotAdapter):
            return bot
        return bot

    def convert_message_event(
        self, event: Any, self_id: str
    ) -> "MessageEvent":
        """把官方消息事件转换为协议无关 MessageEvent。"""
        return convert_message_event(event, self_id)

    def convert_notice_event(self, event: Any, self_id: str) -> None:
        """官方暂无需要接入业务层的通知事件；保留接口供后续扩展。"""

    @property
    def bot_id(self) -> str:
        """官方 QQ Bot 机器人自身 ID。"""
        return make_bot_id(PLATFORM_QQBOT)


__all__ = ["QQBotProtocolAdapter"]
