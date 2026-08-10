# utils/state/bg_tasks.py
"""
后台任务追踪统一设施。

收敛全项目重复的 `_bg_tasks` / `_background_tasks` 集合模式（handlers、pipeline、
webui、skills、memory、utils 等 10+ 处），统一三件事：
  - 持有强引用防止 fire-and-forget 任务被 GC 提前回收
  - 完成时自动从容器移除（done 回调）
  - 安全消费结果：先检查 cancelled() 再取异常，避免 CancelledError 传播到事件循环异常处理器

热重载清理：注册 cache_cleaner，取消全局容器中的未完成任务，避免旧任务悬留持有旧服务引用。

用法：
    from utils.state import bg_tasks

    task = asyncio.create_task(coro())
    bg_tasks.track(task)                              # 全局容器（模块级默认）
    bg_tasks.track(task, container=pool._bg_tasks)    # 自定义容器（shutdown 需精确取消）
    bg_tasks.track(task, on_error=my_error_handler)   # 自定义异常回调（默认 debug 日志）
    await bg_tasks.cancel_and_wait()                  # 取消并等待全部（shutdown 场景）
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from utils.state.cache_cleaners import register

if TYPE_CHECKING:
    from collections.abc import Callable

logger = logging.getLogger(__name__)

# 全局后台任务容器：模块级使用点的默认追踪目标
_bg_tasks: set[asyncio.Task] = set()


def track(
    task: asyncio.Task,
    *,
    container: set[asyncio.Task] | None = None,
    on_error: Callable[[BaseException], None] | None = None,
) -> asyncio.Task:
    """追踪一个后台任务并安全消费其结果/异常。

    Args:
        task: 已创建的后台任务
        container: 任务容器，默认使用模块级全局集合；需要 shutdown 时精确取消的
            使用点（如 skills/executor.py 的自动恢复任务池）传入自定义集合
        on_error: 异常回调（接收异常对象）；默认以 debug 级别记录日志。
            已取消的任务不会触发该回调

    Returns:
        原任务（便于链式调用）
    """
    tasks = container if container is not None else _bg_tasks
    tasks.add(task)

    def _consume(t: asyncio.Task) -> None:
        tasks.discard(t)
        if t.cancelled():
            return
        exc = t.exception()
        if exc is not None:
            if on_error is not None:
                on_error(exc)
            else:
                logger.debug(f"后台任务异常: {exc}")

    task.add_done_callback(_consume)
    return task


def get_all(container: set[asyncio.Task] | None = None) -> set[asyncio.Task]:
    """返回任务容器（调试/测试用）。默认返回全局容器。"""
    return container if container is not None else _bg_tasks


def cancel_all(container: set[asyncio.Task] | None = None) -> int:
    """取消容器内所有未完成任务（不等待）。返回取消的任务数。"""
    tasks = container if container is not None else _bg_tasks
    pending = [t for t in list(tasks) if not t.done()]
    for task in pending:
        task.cancel()
    return len(pending)


async def cancel_and_wait(container: set[asyncio.Task] | None = None) -> None:
    """取消并等待容器内所有任务完成（shutdown 场景）。"""
    tasks = container if container is not None else _bg_tasks
    pending = list(tasks)
    for task in pending:
        task.cancel()
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)


def _cancel_pending_tasks() -> None:
    """缓存清理：热重载时取消全局容器中的未完成后台任务。"""
    cancel_all()


# 注册到 cache_cleaners 数据层（而非 cache_registry API 层）：
# cache_registry 导入 utils.state.cache_cleaners，若此处反向导入 cache_registry
# 会在 utils.state 包初始化期间形成循环导入（部分初始化失败）。
# 该清理器仍会被 clear_all_caches() 经 get_cleaners() 统一执行。
register(_cancel_pending_tasks)
