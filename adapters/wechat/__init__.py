# adapters/wechat/__init__.py
"""
微信协议适配器 — adapters/wechat/

职责：
  将 WeChatBot SDK 的消息/发送接口适配为协议前置抽象
  （base.events.MessageEvent / base.bot_protocol.BotProtocol），
  使得微信用户的消息像 QQ 用户的一样进入相同的处理管线。

架构位置：
  adapters/wechat/                  ← 协议适配器（当前文件）
  ├── __init__.py                   ← 统一导出（本文件）
  ├── message.py                    ← SDK 消息 ↔ 文本降级转换
  ├── event.py                      ← SDK 消息 → base.events.MessageEvent
  ├── bot.py                        ← WeChatBotAdapter（BotProtocol 实现）
  ├── degrade.py                    ← CQ 码降级纯函数
  └── heartbeat.py                  ← 22h 心跳保活
（滑动窗口限流器收敛至 utils/throttle/sliding_window.py，bot.py 复用）

与 adapters/onebot_v11/ 的关系：
  - 同层同级，共享 base/ 中定义的协议抽象
  - 实现细节不同（微信只有纯文本，QQ 有丰富的消息段类型）
  - MessageContext 对两者完全透明

身份与扩展：
  微信用户 ID 统一为命名空间格式 `wechat:u:<wx_user_id>`，机器人自身为
  `wechat:bot`（见 base/identity.py）。伪 QQ 号仅保留给 WebUI 展示/兼容旧数据，
  不再参与事件身份、发送寻址、会话键或权限判定。
  需要新增平台时，实现一份 BotProtocol + ProtocolAdapter 即可接入主管线。
"""

from utils.throttle.sliding_window import SlidingWindowRateLimiter

from .adapter import WeChatProtocolAdapter
from .bot import WeChatBotAdapter
from .degrade import degrade_reply
from .event import (
    bot_user_id,
    compute_fake_qq,
    get_or_create_fake_qq,
    get_wx_user_id,
    set_bot_fake_qq,
    wechat_message_to_base_event,
)
from .heartbeat import (
    get_expired_users,
    is_passive,
    mark_no_reply,
    update_last_active,
)
from .message import (
    onebot_message_to_text,
    wechat_to_text,
)

__all__ = [
    "SlidingWindowRateLimiter",
    "WeChatBotAdapter",
    "WeChatProtocolAdapter",
    "bot_user_id",
    "compute_fake_qq",
    "degrade_reply",
    "get_expired_users",
    "get_or_create_fake_qq",
    "get_wx_user_id",
    "is_passive",
    "mark_no_reply",
    "onebot_message_to_text",
    "set_bot_fake_qq",
    "update_last_active",
    "wechat_message_to_base_event",
    "wechat_to_text",
]
