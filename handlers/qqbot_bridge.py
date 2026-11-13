# handlers/qqbot_bridge.py
"""官方 QQ Bot 桥接启动配置（P1：WebSocket 网关 + 消息管线）。

职责与 ``handlers/wechat_bridge.py`` 对称：
  从 ServiceRegistry 获取 ``QQBotAdapter`` 实例，注册消息回调
  （MessageEvent → MessageContext → 公共管线），并返回启动协程，
  由 ``Application.mount_qqbot()`` 注册到框架生命周期。

被动回复说明：
  - ``MessageSender`` 对首个分段传 ``reply_to=ctx.message_id``（事件 id），
    由 ``QQBotAdapter.send_message`` 拼成 ``msg_id + msg_seq=1``；
  - 同一事件的后续分段不带 reply_to，适配器按「最近事件 id」复用
    ``msg_id`` 并递增 ``msg_seq``（受 ``qqbot_passive_reply_max`` 限制）。
"""

import asyncio
import contextlib
from collections.abc import Callable, Coroutine
from typing import Any

from base.message import OutgoingMessage
from base.service_registry import Services
from core.config_view import MessageContextConfig
from pipeline import MessageContext
from pipeline.runner import run_message_pipeline
from utils.infra.logger import logger
from utils.state import bg_tasks


async def _on_qqbot_base_event(event: Any, adapter: Any) -> None:
    """官方 QQ Bot 消息到达 → MessageContext → 公共管线。"""
    ctx_cfg = MessageContextConfig.from_global()
    target = str(event.user_id)
    is_group = bool(event.is_group)

    def _qqbot_send_func(message: OutgoingMessage):
        return adapter.send_message(
            target=target, message=message, is_group=is_group
        )

    async def _qqbot_finish(message: str | None = None):
        if message:
            await adapter.send_message(
                target=target,
                message=OutgoingMessage.text(message),
                is_group=is_group,
            )

    try:
        ctx = MessageContext.from_base(event, adapter, ctx_cfg)
        await run_message_pipeline(
            ctx,
            send_func=_qqbot_send_func,
            finish_func=_qqbot_finish,
            log_prefix="官方QQBot",
        )
    except Exception as e:
        logger.error(f"官方 QQ Bot 消息处理管线异常: {e}", exc_info=True)
        with contextlib.suppress(Exception):
            await adapter.send_message(
                target=target,
                message=OutgoingMessage.text("处理消息时遇到错误，请稍后再试。"),
                is_group=is_group,
            )


def setup_qqbot_bridge() -> list[Callable[[], Coroutine[Any, Any, None]]]:
    """配置官方 QQ Bot 桥接并返回启动协程列表。"""
    startup_coros: list[Callable[[], Coroutine[Any, Any, None]]] = []
    try:
        adapter = Services.qqbot()
        if adapter is None or not hasattr(adapter, "start"):
            logger.info("官方 QQ Bot 未启用，跳过桥接")
            return startup_coros

        adapter.on_message_callback = _on_qqbot_base_event

        async def _start_qqbot():
            logger.info("官方 QQ Bot 网关连接将在后台启动...")
            task = asyncio.create_task(adapter.start())

            def _on_qqbot_error(exc: BaseException) -> None:
                logger.error("官方 QQ Bot 网关后台任务异常", exc_info=exc)

            # 持有强引用防 GC 取消（长任务；done 时自动清理）
            bg_tasks.track(task, on_error=_on_qqbot_error)

        startup_coros.append(_start_qqbot)
        logger.info("官方 QQ Bot 桥接配置已完成")
    except Exception as e:
        logger.error(f"官方 QQ Bot 桥接启动配置失败: {e}")

    return startup_coros


__all__ = ["setup_qqbot_bridge"]
