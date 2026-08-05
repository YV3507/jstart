# adapters/wechat/event.py
"""
微信事件转换：WeChat SDK 消息 → base.events.MessageEvent

职责：
  将 WeChatBot SDK 收到的 IncomingMessage（微信消息对象）
  转换为协议无关的 MessageEvent，注入主项目的消息处理管线。

身份映射方案（方案 A — 保留伪 QQ）：
  每个微信用户被分配一个"伪 QQ 号"(fake_qq)，使得主项目现存的
  权限系统、记忆系统、上下文管理等一切依赖 user_id 的模块无需任何修改。

  映射算法：wechat_fake_qq_base + MD5(wx_user_id)[:8] % 100000
    例：wechat_fake_qq_base=800000000, wx_user_id="wx_abc123"
      → hash_val = int(md5("wx_abc123")[:8], 16) % 100000
      → fake_qq = 800000000 + 12345 = 800012345

  注意：这意味着"微信用户"在主项目中看起来就是一个 QQ 好友。
  这是有意为之的设计权衡——架构干净性让步于数据兼容性。
  未来可通过 user_id 前缀（如 "wechat:wx_abc123"）实现真正的多平台身份。

设计原则：
  - 纯转换逻辑：不调用 WeChatBot SDK，只处理消息对象属性读取
  - 统一 BaseEvent 输出：与 adapters/onebot_v11/event.py 的输出格式一致
  - 概念注释详尽：所有"伪 QQ"相关代码都附带说明，防止新开发者困惑
"""

import hashlib
import threading

from base.events import MessageEvent
from base.message import IncomingMessage, IncomingSegment
from utils.infra.cache_registry import register_cache_cleaner

from .message import wechat_to_text

# =============================================================================
# 微信用户 ↔ 伪 QQ 号映射
# =============================================================================
#
# 方案说明（方案 A）：
#   微信没有 QQ 号概念，但主项目的所有模块（权限、记忆、上下文等）
#   都使用 user_id（str 或 int）作为用户标识。为了在零数据迁移的
#   前提下接入微信，我们为每个微信用户计算一个稳定的伪 QQ 号。
#
#   伪 QQ 号的特征：
#   - 确定性：同一 wx_user_id 每次计算得到相同 fake_qq
#   - 可逆性：可通过 _fake_qq_to_user 反向查找 wx_user_id
#   - 碰撞概率：号段 100000 个，MD5 哈希均匀分布，碰撞概率可忽略
#   - 可配置性：号段基址由 wechat_fake_qq_base 配置

_user_to_fake_qq: dict[str, int] = {}
"""微信用户 ID (str) → 伪 QQ 号 (int) 映射缓存。"""

_fake_qq_to_user: dict[int, str] = {}
"""伪 QQ 号 (int) → 微信用户 ID (str) 反向映射缓存。"""

_mapping_lock = threading.Lock()
"""保护 _user_to_fake_qq / _fake_qq_to_user 的并发访问。

get_or_create_fake_qq() 是"检查-分配-写入"三步骤（check-then-act），
并发消息到达时若不持锁，两个不同微信用户可能探测到同一个空闲伪 QQ 号，
导致反向映射被覆盖、消息串线。
"""

_BOT_FAKE_QQ: int = 800000000
"""
机器人自身在 OneBot 协议中的伪造 self_id。

与 wechat_fake_qq_base 不同——这是机器人自己的身份，
用于 wechat_to_onebot_event() 事件中的 self_id 字段。
默认值与 wechat_fake_qq_base 相同，在可配置的范围内。
"""


def compute_fake_qq(wx_user_id: str, qq_base: int = 800000000) -> int:
    """
    纯函数：根据微信用户 ID 计算伪 QQ 号。

    不读取/写入缓存，仅计算，适合 WebUI 预览调用。

    Args:
        wx_user_id: 微信用户 ID
        qq_base: 伪 QQ 号段基址

    Returns:
        伪 QQ 号（范围 [qq_base, qq_base + 99999]）
    """
    hash_val = int(hashlib.md5(wx_user_id.encode()).hexdigest()[:8], 16)
    offset = hash_val % 100000
    return qq_base + offset


def get_or_create_fake_qq(wx_user_id: str, qq_base: int = 800000000) -> int:
    """
    为微信用户分配/获取伪 QQ 号。

    每个微信用户在整个生命周期内获得同一个伪 QQ 号。
    映射关系缓存在内存字典中，重启后重新计算（确定性算法保证一致性）。

    注意：MD5 号段碰撞概率并不"可忽略"（约 1000 用户时几乎必然碰撞），
    因此分配时会做线性探测，避开已被其他用户占用的伪 QQ 号，
    避免反向映射被覆盖导致消息串线。

    Args:
        wx_user_id: 微信用户 ID（由 WeChatBot SDK 提供）
        qq_base: 伪 QQ 号段基址，与配置 wechat_fake_qq_base 一致

    Returns:
        伪 QQ 号（范围 [qq_base, qq_base + 99999]）
    """
    if wx_user_id in _user_to_fake_qq:
        return _user_to_fake_qq[wx_user_id]

    hash_val = int(hashlib.md5(wx_user_id.encode()).hexdigest()[:8], 16)
    base_offset = hash_val % 100000

    # 双检锁：快速路径未命中后再加锁探测，避免并发分配同一空闲号段
    with _mapping_lock:
        if wx_user_id in _user_to_fake_qq:
            return _user_to_fake_qq[wx_user_id]

        # 线性探测：从哈希槽位向后寻找第一个空闲号段，保证唯一性
        fake_qq = qq_base + base_offset
        found = False
        for step in range(100000):
            candidate = qq_base + ((base_offset + step) % 100000)
            if candidate not in _fake_qq_to_user:
                fake_qq = candidate
                found = True
                break
        if not found:
            # 号段耗尽（10 万微信用户，实际几乎不可能）：回退到哈希槽位，
            # 覆盖已有映射以保证分配可终止（避免无限探测）
            _fake_qq_to_user.pop(fake_qq, None)

        _user_to_fake_qq[wx_user_id] = fake_qq
        _fake_qq_to_user[fake_qq] = wx_user_id
        return fake_qq


def get_wx_user_id(fake_qq: int) -> str | None:
    """
    伪 QQ 号 → 微信用户 ID 反向查找。

    用于 BotProtocol 实现中：当主项目调用 send_message(target=fake_qq) 时，
    需要知道这个 fake_qq 对应的是哪个微信用户，才能通过 WeChatBot SDK 发送消息。

    如果 fake_qq 从未被分配过（即没有对应微信用户），返回 None。

    Args:
        fake_qq: 伪 QQ 号

    Returns:
        微信用户 ID（str），或 None（未找到）
    """
    return _fake_qq_to_user.get(fake_qq)


def clear_mappings() -> int:
    """清空微信用户 ↔ 伪 QQ 号双向映射缓存（热重载时调用）。

    伪 QQ 号由确定性算法计算，清空后下次访问会自动重建，无需持久化。
    持锁执行，避免与并发 get_or_create_fake_qq 的 check-then-act 交错。

    Returns:
        清理的映射数量
    """
    with _mapping_lock:
        count = len(_user_to_fake_qq)
        _user_to_fake_qq.clear()
        _fake_qq_to_user.clear()
        return count


register_cache_cleaner(clear_mappings)


def set_bot_fake_qq(qq: int) -> None:
    """
    设置机器人自身在微信桥接中的伪 QQ 号。

    这个值用于事件中的 self_id 字段，让主项目识别"发送者"是微信桥接机器人。
    通常与 wechat_fake_qq_base 相同。

    Args:
        qq: 机器人伪 QQ 号
    """
    global _BOT_FAKE_QQ
    _BOT_FAKE_QQ = qq


# =============================================================================
# 事件转换
# =============================================================================

_MSG_ID_BASE = 10000
"""递增消息 ID 基值，仅用于伪造 message_id。

入站（wechat_message_to_base_event）与出站（bot.py 发送返回）共用同一单调序列，
保证进程内消息 ID 全局唯一。"""


def _next_message_id() -> int:
    """生成自增的消息 ID。"""
    global _MSG_ID_BASE
    _MSG_ID_BASE += 1
    return _MSG_ID_BASE


def wechat_message_to_base_event(
    msg,
    fake_qq: int,
    *,
    bot_fake_qq: int | None = None,
) -> MessageEvent:
    """
    微信 SDK 消息 → base.events.MessageEvent。

    这是"协议前置"架构在微信端的核心转换函数。
    与 adapters/onebot_v11/event.py 中的 message_event_from_onebot() 同层。

    转换说明：
    - 微信消息只有纯文本 + 媒体类型（图片/语音/文件），无消息段概念
    - 所有媒体内容通过 wechat_to_text() 降级为文本标签（"[图片]"等）
    - 消息 ID 由自增计数器生成，不保证跨进程持久
    - user_name 从 SDK 对象中提取，不可用时 fallback 为 "微信用户{ID尾号}"
    - 消息始终标记为 is_group=False（微信桥接仅支持私聊）

    Args:
        msg: WeChatBot SDK IncomingMessage 对象
        fake_qq: 发送此消息的微信用户的伪 QQ 号
        bot_fake_qq: 机器人自身的伪 QQ 号，不传则使用全局 _BOT_FAKE_QQ

    Returns:
        协议无关的 MessageEvent 实例，可直接用于 MessageContext
    """
    wx_user_id = getattr(msg, "user_id", "unknown")
    nickname = getattr(msg, "sender_name", "") or f"微信用户{wx_user_id[-4:]}"
    text_content = wechat_to_text(msg)

    self_id = str(bot_fake_qq or _BOT_FAKE_QQ)

    message = IncomingMessage(segments=[
        IncomingSegment(type="text", data={"text": text_content}),
    ])

    return MessageEvent(
        message_id=_next_message_id(),
        user_id=str(fake_qq),
        self_id=self_id,
        is_group=False,
        message=message,
        group_id=None,
        raw_text=text_content,
        user_name=nickname,
        extra={
            "platform": "wechat",
            "original_wx_user_id": wx_user_id,
            "fake_qq": fake_qq,
        },
    )
