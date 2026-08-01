# commands/others_admin.py
"""
管理员系统命令模块（/测试、/重启、/重载服务）。

本文件是纯函数模块，不包含任何 nonebot 模块级导入。
注册由 core/event_bindings.py 中的绑定层完成。
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from utils.infra.decorators import check_admin
from utils.infra.logger import logger

if TYPE_CHECKING:
    from base.bot_protocol import BotProtocol
    from base.events import MessageEvent

# 后台任务追踪集：防止 /重启 的延迟退出任务被 GC 回收（任务含 sleep）
_bg_tasks: set[asyncio.Task] = set()


# ══════════════════════════════════════════════════════════════════
# /测试
# ══════════════════════════════════════════════════════════════════


async def handle_test(
    event: "MessageEvent",
    adapter: "BotProtocol",
    send_func: Callable[..., Awaitable[None]],
    finish_func: Callable[..., Awaitable[None]],
) -> None:
    """测试命令。"""
    if not await check_admin(int(event.user_id), finish_func):
        return
    logger.debug("测试命令被触发")
    await finish_func("测试成功")


# ══════════════════════════════════════════════════════════════════
# /重启（完全重启进程）
# ══════════════════════════════════════════════════════════════════


async def handle_hot_reload(
    event: "MessageEvent",
    adapter: "BotProtocol",
    send_func: Callable[..., Awaitable[None]],
    finish_func: Callable[..., Awaitable[None]],
) -> None:
    """重启机器人进程。"""
    if not await check_admin(int(event.user_id), finish_func):
        return

    await send_func("机器人将重启，请稍候...")

    async def _exit():
        await asyncio.sleep(1)
        logger.info("重启命令触发，机器人主动退出")
        sys.exit(0)

    _exit_task = asyncio.create_task(_exit())
    _bg_tasks.add(_exit_task)
    _exit_task.add_done_callback(_bg_tasks.discard)

    def _log_exit_task(t: asyncio.Task) -> None:
        # 先检查取消，避免 CancelledError 从 t.exception() 传播到事件循环异常处理器；
        # sys.exit(0) 抛出的 SystemExit 是正常退出信号，不算异常
        if t.cancelled():
            return
        exc = t.exception()
        if exc is not None and not isinstance(exc, SystemExit):
            logger.error(f"重启退出任务异常: {exc}")

    _exit_task.add_done_callback(_log_exit_task)


# ══════════════════════════════════════════════════════════════════
# /重载服务
# ══════════════════════════════════════════════════════════════════


RELOAD_HELP_TEXT = """【配置热重载说明】
✅ 可热重载：所有 API 密钥、模型、路由、限流、戳一戳等（除下方所列）
❌ 需重启：log_level、并发控制、host/port、命令前缀、WebUI"""


async def handle_reload_config(
    event: "MessageEvent",
    adapter: "BotProtocol",
    send_func: Callable[..., Awaitable[None]],
    finish_func: Callable[..., Awaitable[None]],
) -> None:
    """热重载配置文件和核心服务。"""
    if not await check_admin(int(event.user_id), finish_func):
        return

    raw_text = event.get_plaintext()
    parts = raw_text.split(maxsplit=1)
    if len(parts) > 1:
        subcmd = parts[1].lower()
        if subcmd in ("help", "帮助", "-h", "--help"):
            await finish_func(RELOAD_HELP_TEXT)
            return

    await send_func("正在事务性重载配置和服务...")

    from core.init_modules import reload_services_transactional

    result = await reload_services_transactional()

    msg = result["message"]
    services = result.get("services_loaded", [])
    if result["status"] == "rolled_back":
        msg += f"\n已加载到 {len(services)} 个服务后回滚"
        await finish_func(msg)
    else:
        msg += f"\n已加载: {', '.join(services) if services else '（无）'}"
        await finish_func(msg)
