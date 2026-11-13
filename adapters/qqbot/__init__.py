# adapters/qqbot/__init__.py
"""
官方 QQ Bot（QQ 机器人开放平台）适配器包。

模块划分：
  - auth.py    ：access_token 获取/刷新（单飞 + 提前刷新）；
  - api.py     ：OpenAPI 调用封装（httpx）；
  - gateway.py ：WebSocket 网关（Hello/Identify/Resume/心跳/事件派发）；
  - webhook.py ：Webhook 回调（ed25519 验签、回调验证、事件派发）；
  - queue.py   ：按会话串行 + 主动消息滑动窗口限流；
  - event.py   ：事件 → MessageEvent 转换；
  - message.py ：出站消息载荷构造；
  - bot.py     ：BotProtocol 实现（HTTP 发送侧 + 网关事件循环）；
  - adapter.py ：ProtocolAdapter 注册层。
"""

from .adapter import QQBotProtocolAdapter
from .api import QQBotAPI, QQBotAPIError
from .auth import QQBotAuthError, TokenManager
from .bot import QQBotAdapter
from .event import (
    EVENT_C2C_MESSAGE_CREATE,
    EVENT_GROUP_AT_MESSAGE_CREATE,
    EVENT_GROUP_MESSAGE_CREATE,
    QQBotEventError,
    convert_message_event,
)
from .gateway import GatewayClient, GatewayError
from .message import (
    build_media_payload,
    build_reference,
    build_text_payload,
    outgoing_message_to_text,
)
from .queue import SendQueue, SendQueueError
from .webhook import QQBotWebhookHandler, build_webhook_app

__all__ = [
    "EVENT_C2C_MESSAGE_CREATE",
    "EVENT_GROUP_AT_MESSAGE_CREATE",
    "EVENT_GROUP_MESSAGE_CREATE",
    "GatewayClient",
    "GatewayError",
    "QQBotAPI",
    "QQBotAPIError",
    "QQBotAdapter",
    "QQBotAuthError",
    "QQBotEventError",
    "QQBotProtocolAdapter",
    "QQBotWebhookHandler",
    "SendQueue",
    "SendQueueError",
    "TokenManager",
    "build_media_payload",
    "build_reference",
    "build_text_payload",
    "build_webhook_app",
    "convert_message_event",
    "outgoing_message_to_text",
]
