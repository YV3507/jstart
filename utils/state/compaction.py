# utils/state/compaction.py
"""
上下文压缩追踪 — Agent 压缩操作的历史记录与 backoff 计数

职责：
  记录每次 Agent 上下文压缩操作的历史，支持 backoff 机制防止过度压缩。

用法：
    from utils.state.compaction import record, get_latest, get_backoff_count, reset_backoff, reset
"""

from dataclasses import dataclass
from typing import List, Optional
import asyncio


@dataclass
class CompactionHistoryEntry:
    """单次压缩操作的历史记录"""
    timestamp_ms: int = 0
    kind: str = "session_compress"
    tokens_before: int = 0
    tokens_after: int = 0
    token_saved: int = 0
    item_count: int = 0


_history: List[CompactionHistoryEntry] = []
_backoff_count: int = 0
_lock: asyncio.Lock = asyncio.Lock()


def record(entry: CompactionHistoryEntry) -> None:
    """记录一次压缩操作。"""
    _history.append(entry)
    if len(_history) > 100:
        _history[:] = _history[-100:]
    global _backoff_count
    _backoff_count += 1


def reset_backoff() -> None:
    """重置 backoff 计数。"""
    global _backoff_count
    _backoff_count = 0


def get_backoff_count() -> int:
    """获取当前 backoff 计数。"""
    return _backoff_count


def get_latest() -> Optional[CompactionHistoryEntry]:
    """获取最近一次压缩记录。"""
    if _history:
        return _history[-1]
    return None


def get_history() -> List[CompactionHistoryEntry]:
    """获取全部压缩历史（只读）。"""
    return _history


def reset() -> int:
    """重置全部压缩追踪状态。返回清除前的记录数。"""
    global _backoff_count
    count = len(_history)
    _history.clear()
    _backoff_count = 0
    return count


def get_lock() -> asyncio.Lock:
    return _lock
