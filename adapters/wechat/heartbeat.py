# adapters/wechat/heartbeat.py
"""
微信心跳保活模块

职责：
  - 维护每个微信用户的最后活跃时间
  - 提供过期用户查询接口（由 WeChatBotAdapter._heartbeat_loop() 使用）

微信 iLink 连接若 24 小时无活动会断连，需要主动保活。
保活策略：每 5 分钟检查一次，对超过心跳间隔的用户发送低干扰消息。
连续无回复超过阈值后标记为"被动模式"，不再主动发送。

注意：心跳的核心驱动（定时器 + 发送保活消息）在 WeChatBotAdapter 中实现，
本模块仅维护状态数据（活跃时间、无回复计数、被动用户集）并暴露查询接口。
"""

import threading
import time

_last_active: dict[str, float] = {}
"""微信用户 ID → 最后活跃时间戳 映射。"""

_no_reply_count: dict[str, int] = {}
"""微信用户 ID → 连续无回复心跳次数 映射。"""

_passive_users: set[str] = set()
"""被动模式用户集合。集合中的用户不会再收到保活消息。"""

_lock = threading.Lock()
"""线程锁，保护上述三个全局字典的并发访问。

使用 threading.Lock 而非 asyncio.Lock：
临界区均为微秒级 dict 操作且不含任何 await，持锁不会阻塞事件循环；
同时保证即使被 WebUI 线程池（同步端点）并发访问也安全。
"""


async def update_last_active(user_id: str) -> None:
    """
    更新用户最后活跃时间。

    每次收到用户消息时调用，重置该用户的超时计时器。
    同时清零无回复计数（用户有主动消息，说明连接正常），
    并将用户从被动模式集合中移出，恢复后续心跳保活。

    Args:
        user_id: 微信用户 ID
    """
    with _lock:
        _last_active[user_id] = time.time()
        if user_id in _no_reply_count:
            _no_reply_count[user_id] = 0
        _passive_users.discard(user_id)


async def mark_no_reply(user_id: str, max_no_reply: int = 3) -> None:
    """
    标记用户无回复。

    在发送保活消息后调用。连续无回复次数达到阈值后，
    用户被移入被动模式集合，不再发送保活消息。

    Args:
        user_id: 微信用户 ID
        max_no_reply: 最大无回复心跳次数，超过后标记为被动
    """
    with _lock:
        _no_reply_count[user_id] = _no_reply_count.get(user_id, 0) + 1
        if _no_reply_count[user_id] >= max_no_reply:
            _passive_users.add(user_id)


def is_passive(user_id: str) -> bool:
    """
    检查用户是否处于被动模式。

    被动模式的用户不会收到保活消息避免对已删除用户持续发送。

    Args:
        user_id: 微信用户 ID

    Returns:
        True=被动模式（不再主动发送），False=正常
    """
    return user_id in _passive_users


async def get_expired_users(max_no_reply: int = 3, heartbeat_interval: int = 79200) -> list[tuple[str, float]]:
    """
    获取超过心跳间隔未活跃的用户列表。

    此函数由 WeChatBotAdapter._heartbeat_loop() 定时调用。
    纯查询函数，不修改任何状态；无回复计数由调用方在发送保活消息后
    通过 mark_no_reply() 累加（避免双重计数）。

    Args:
        max_no_reply: 最大无回复心跳次数。无回复次数已达到该阈值的用户
            不再返回（避免在即将进入被动模式前仍被重复打扰）
        heartbeat_interval: 心跳间隔（秒），超过此时间未活跃视为过期

    Returns:
        (user_id, seconds_since_last_active) 元组列表
    """
    if heartbeat_interval <= 0:
        return []

    now = time.time()
    expired: list[tuple[str, float]] = []
    with _lock:
        for user_id, last_time in list(_last_active.items()):
            if user_id in _passive_users:
                continue
            # 已达最大无回复次数的用户不再返回
            if _no_reply_count.get(user_id, 0) >= max_no_reply:
                continue
            elapsed = now - last_time
            if elapsed >= heartbeat_interval:
                expired.append((user_id, elapsed))

    return expired


def snapshot_stats() -> dict:
    """
    同步快照心跳状态（线程安全）。

    供 WeChatBotAdapter.status（WebUI 状态查询）使用：在锁内拷贝
    _last_active/_no_reply_count/_passive_users，避免并发修改导致的
    "dictionary changed size during iteration"。

    Returns:
        包含 last_active/no_reply_count/passive_users 三个拷贝的字典
    """
    with _lock:
        return {
            "last_active": dict(_last_active),
            "no_reply_count": dict(_no_reply_count),
            "passive_users": set(_passive_users),
        }
