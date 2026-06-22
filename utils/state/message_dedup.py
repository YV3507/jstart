# utils/state/message_dedup.py
"""
消息去重 — 已处理消息 ID 缓存与活跃处理器计数

职责：
  管理已处理消息的 ID 缓存（TTLCache），避免同一消息被多次处理。
  同时追踪当前活跃的处理器数量。

用法：
    from utils.state import message_dedup as md
    md.processed_message_ids
    md.active_handlers
    md.handlers_lock
"""

import asyncio
from typing import Optional, Dict
from cachetools import TTLCache

processed_message_ids: Optional[TTLCache] = None
"""已处理消息 ID 的 TTL 缓存。由 handlers/message.py 在启动时初始化。"""

active_handlers: int = 0
"""当前正在处理消息的处理器数量（用于并发控制）。"""

handlers_lock: asyncio.Lock = asyncio.Lock()
"""活跃处理器计数的并发锁。"""


def reset() -> Dict[str, int]:
    """重置消息去重状态。返回重置前的大小信息。"""
    global processed_message_ids, active_handlers
    sizes = {
        "processed_message_ids": len(processed_message_ids) if processed_message_ids else 0,
        "active_handlers": active_handlers,
    }
    processed_message_ids = None
    active_handlers = 0
    return sizes
