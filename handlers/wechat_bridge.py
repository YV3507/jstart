"""
微信桥接启动配置

职责：
  从 ServiceRegistry 获取 WeChatBotAdapter 实例，
  注册消息回调函数（将微信消息转换为 MessageContext 管线处理），
  返回启动协程供 Application 注册到框架生命周期。

此模块在 core/application.py 中调用 setup_wechat_bridge() 激活，
返回的启动协程由框架运行时（NoneBotRuntime）在 on_startup 时执行。
"""

import asyncio
import contextlib
from collections.abc import Callable, Coroutine
from typing import Any

from base.message import OutgoingMessage
from base.service_registry import Services
from core.command_dispatch import dispatch_command
from core.config_view import MessageContextConfig
from core.peer_activity import record_inbound_peer
from pipeline import MessageContext
from pipeline.runner import run_message_pipeline
from utils.infra.logger import logger
from utils.state import bg_tasks


async def _on_wechat_base_event(event: Any, adapter: Any) -> None:
    """微信消息到达 → 命令分发 / MessageContext → 消息处理管线。"""
    # 记录来源（权限过滤之前），供 WebUI 白名单选择器使用
    record_inbound_peer(event)

    def _wechat_send_func(message: OutgoingMessage):
        return adapter.send_message(
            target=str(event.user_id),
            message=message,
            is_group=False,
        )

    async def _wechat_finish(message: str | OutgoingMessage | None = None):
        """trigger_injection_response 的结束回调：接受文本或富消息，空则静默。"""
        if not message:
            return
        outgoing = (
            message
            if isinstance(message, OutgoingMessage)
            else OutgoingMessage.text(message)
        )
        await adapter.send_message(
            target=str(event.user_id),
            message=outgoing,
            is_group=False,
        )

    # 协议层命令识别：命中命令（包括被能力阻断）后不再进入普通消息管线。
    if await dispatch_command(event, adapter, _wechat_send_func, _wechat_finish):
        return

    ctx_cfg = MessageContextConfig.from_global()
    try:
        ctx = MessageContext.from_base(event, adapter, ctx_cfg)
        await run_message_pipeline(
            ctx,
            send_func=_wechat_send_func,
            finish_func=_wechat_finish,
            log_prefix="微信",
        )
    except Exception as e:
        logger.error(f"微信消息处理管线异常: {e}", exc_info=True)
        with contextlib.suppress(Exception):
            await adapter.send_message(
                target=str(event.user_id),
                message=OutgoingMessage.text("处理消息时遇到错误，请稍后再试。"),
                is_group=False,
            )


def setup_wechat_bridge() -> list[Callable[[], Coroutine[Any, Any, None]]]:
    """
    配置微信桥接并返回启动协程列表。

    从 ServiceRegistry 获取微信适配器实例，注册消息回调。
    返回的启动协程由 Application 注册到框架运行时的 on_startup 生命周期。

    Returns:
        启动协程列表（通常为 0 或 1 个），供 Application 注册到框架生命周期
    """
    startup_coros: list[Callable[[], Coroutine[Any, Any, None]]] = []
    try:
        wechat_adapter = Services.wechat()
        if wechat_adapter is not None and hasattr(wechat_adapter, "start"):
            wechat_adapter.on_message_callback = _on_wechat_base_event

            async def _start_wechat():
                logger.info("微信桥接服务将在后台启动（扫码登录后即自动恢复）...")
                _wechat_task = asyncio.create_task(wechat_adapter.start())

                def _on_wechat_error(exc: BaseException) -> None:
                    logger.error("微信桥接后台任务异常", exc_info=exc)

                # 持有强引用防 GC 取消（长任务；done 时自动清理）
                bg_tasks.track(_wechat_task, on_error=_on_wechat_error)

            startup_coros.append(_start_wechat)

        logger.info("微信桥接配置已完成")
    except Exception as e:
        logger.error(f"微信桥接启动配置失败: {e}")

    return startup_coros
