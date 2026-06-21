"""
全局缓存清理器注册表

职责：
  管理所有需要在热重载时清理的全局缓存/状态。
  各缓存模块在初始化时注册清理回调，热重载时统一调用。

用法：
    from utils.state.cache_cleaners import register, clear_all

    register(my_cleaner)
    clear_all()
"""

import gc
from typing import Callable, List

_cleaners: List[Callable[[], None]] = []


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


def get_cleaners() -> List[Callable[[], None]]:
    """获取清理器列表（用于向后兼容的直接列表访问）。"""
    return _cleaners
