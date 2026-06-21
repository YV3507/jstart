# utils/infra/cache_registry.py
"""
全局缓存注册表
用于管理所有需要在热重载时清理的全局缓存/状态。
各缓存模块在初始化时注册清理回调，热重载时统一调用。
委托到 utils.state.cache_cleaners 模块。
"""

from typing import Callable
from utils.infra.logger import logger
from utils.state.cache_cleaners import get_cleaners, clear_all as _clear_all


def register_cache_cleaner(cleaner: Callable[[], None]) -> None:
    cleaners = get_cleaners()
    if cleaner not in cleaners:
        cleaners.append(cleaner)
        logger.debug(f"已注册缓存清理器: {cleaner.__name__ if hasattr(cleaner, '__name__') else cleaner}")


def clear_all_caches() -> None:
    cleaners = get_cleaners()
    logger.info(f"开始清理全局缓存，共 {len(cleaners)} 个清理器")
    for cleaner in cleaners:
        try:
            cleaner()
            logger.debug(f"缓存清理成功: {cleaner.__name__ if hasattr(cleaner, '__name__') else cleaner}")
        except Exception as e:
            logger.error(f"缓存清理失败: {cleaner.__name__ if hasattr(cleaner, '__name__') else cleaner}, 错误: {e}")
    logger.info("全局缓存清理完成")
