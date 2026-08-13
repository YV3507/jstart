# utils/infra/cache_registry.py
"""
全局缓存注册表（热重载清理入口）。

职责：
  管理所有需要在热重载时清理的全局缓存/状态。
  各缓存模块在初始化时注册清理回调（如 _clear_parsed_cache、_clear_conversation_context 等），
  热重载时由 clear_all_caches() 统一调用，确保旧状态不残留。

与 utils.state.cache_cleaners 的关系：
  - cache_registry.py 是缓存清理的 **对外 API 层**，提供 register_cache_cleaner() / clear_all_caches()
  - cache_cleaners.py 是缓存清理的 **数据层**，维护 cleaners 列表并提供 register / clear_all / reset
  - cache_registry.py 内部委托给 cache_cleaners.py 的 cleaners 列表，在其基础上增加日志记录
  - 两者职责独立但共享同一 cleaners 列表（通过 get_cleaners() 获取引用）
  - 新模块应使用 cache_registry.py 的 API 注册清理器，而非直接操作 cache_cleaners

热重载流程：
  1. 各模块在模块级代码中调用 register_cache_cleaner(_clear_xxx) 注册
  2. 热重载触发 → ServiceRegistry 重新初始化 → clear_all_caches() 被调用
  3. 所有注册的 cleaner 按注册顺序依次执行（失败不阻断后续）
  4. 最后执行 gc.collect() 回收

注意：
  cache_cleaners.py 的 reset() 会清空整个 cleaners 列表，
  通常在热重载完成后由模块重新注册。clear_all_caches() 不修改 cleaners 列表，
  仅执行一次性的清理回调。
"""

from collections.abc import Callable
from typing import Any

from utils.infra.logger import logger
from utils.state.cache_cleaners import get_cleaners


def register_cache_cleaner(cleaner: Callable[[], Any]) -> None:
    """注册缓存清理器。

    清理器只需产生清理副作用，返回值被忽略（可返回清理数量等便于统计复用）。
    """
    cleaners = get_cleaners()
    if cleaner not in cleaners:
        cleaners.append(cleaner)
        logger.debug(f"已注册缓存清理器: {cleaner.__name__ if hasattr(cleaner, '__name__') else cleaner}")


def clear_all_caches() -> None:
    """按注册顺序执行全部缓存清理器（失败不阻断后续），用于热重载前清空旧状态。"""
    cleaners = get_cleaners()
    logger.info(f"开始清理全局缓存，共 {len(cleaners)} 个清理器")
    for cleaner in cleaners:
        try:
            cleaner()
            logger.debug(f"缓存清理成功: {cleaner.__name__ if hasattr(cleaner, '__name__') else cleaner}")
        except Exception as e:
            logger.error(f"缓存清理失败: {cleaner.__name__ if hasattr(cleaner, '__name__') else cleaner}, 错误: {e}")
    logger.info("全局缓存清理完成")
