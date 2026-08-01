# utils/state/cache_cleaners.py
"""
全局缓存清理器注册表（数据层）。

职责：
  管理 cleaners 列表（模块级可变状态），提供 register / clear_all / reset 基础操作。
  不包含日志或其他业务逻辑——日志层由 utils.infra.cache_registry 提供。

与 utils.infra.cache_registry 的分工：
  - cache_cleaners.py：**数据层** — 仅维护 cleaners 列表，提供纯操作接口
  - cache_registry.py：**API 层** — 对外暴露 register_cache_cleaner() / clear_all_caches()，
    在 cache_cleaners 的操作之上添加日志记录
  - 新模块应通过 cache_registry 注册清理器，而非直接操作此模块

用法：
    from utils.state.cache_cleaners import register, clear_all
    register(my_cleaner)
    clear_all()
"""

import gc
from collections.abc import Callable

_cleaners: list[Callable[[], None]] = []


def register(cleaner: Callable[[], None]) -> None:
    """注册一个缓存清理回调。"""
    if cleaner not in _cleaners:
        _cleaners.append(cleaner)


def clear_all() -> int:
    """执行所有已注册的清理回调。返回清理器数量。"""
    count = len(_cleaners)
    for cleaner in _cleaners:
        try:
            cleaner()
        except Exception as e:
            import logging
            logging.getLogger(__name__).error(f"缓存清理失败: {e}")
    gc.collect()
    return count


def reset() -> int:
    """清空所有已注册的清理器。返回清理前的数量。"""
    count = len(_cleaners)
    _cleaners.clear()
    return count


def get_cleaners() -> list[Callable[[], None]]:
    """获取清理器列表（用于向后兼容的直接列表访问）。"""
    return _cleaners
