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
from typing import Any

_context: dict[str, dict[str, Any]] = {}
_lock: asyncio.Lock = asyncio.Lock()


def get_context() -> dict[str, dict[str, Any]]:
    """获取会话上下文字典（模块级单例）。"""
    return _context


def get_lock() -> asyncio.Lock:
    """获取全局上下文锁（模块级单例）。"""
    return _lock


def set_context(context: dict[str, dict[str, Any]]) -> None:
    """替换会话上下文字典（供全局状态域 setter 委托，保持模块级状态一致）。"""
    global _context
    _context = context


async def clear() -> int:
    """清空所有会话上下文。返回清理前的大小。

    持锁执行，避免与并发读改写路径（pipeline/manager 的 async with lock 段）交错。
    """
    async with _lock:
        count = len(_context)
        _context.clear()
        return count
