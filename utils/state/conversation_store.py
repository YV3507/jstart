# utils/state/conversation_store.py
"""
会话上下文存储 — 管理短期上下文消息

职责：
  提供会话级别的消息上下文存储，支持并发安全的读写。

用法：
    from utils.state.conversation_store import get_context, get_lock, clear

    context = get_context()
    lock = get_lock()
    async with lock:
        context[conv_id] = {"messages": [], "last_time": now}
"""

import asyncio
from typing import Dict, Any

_context: Dict[str, Dict[str, Any]] = {}
_lock: asyncio.Lock = asyncio.Lock()


def get_context() -> Dict[str, Dict[str, Any]]:
    """获取会话上下文字典（模块级单例）。"""
    return _context


def get_lock() -> asyncio.Lock:
    """获取全局上下文锁（模块级单例）。"""
    return _lock


def clear() -> int:
    """清空所有会话上下文。返回清理前的大小。"""
    count = len(_context)
    _context.clear()
    return count
