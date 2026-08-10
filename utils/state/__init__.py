# utils/state/__init__.py
"""
全局可变状态域 — 从 GlobalState 拆出的独立状态管理模块

每个模块管理一个独立的状态域，互为独立的模块级单例。

用法（推荐）：
    from utils.state.conversation_store import get_context
    from utils.state.cache_cleaners import register, clear_all
    from utils.state.cache_usage import tracker
    from utils.state.compaction import record, get_backoff_count
    from utils.state import message_dedup as md
    md.processed_message_ids
"""

from . import (
    bg_tasks,
    cache_cleaners,
    cache_usage,
    compaction,
    conversation_store,
    message_dedup,
)

__all__ = [
    "bg_tasks",
    "cache_cleaners",
    "cache_usage",
    "compaction",
    "conversation_store",
    "message_dedup",
]
