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
from core.command_dispatch import dispatch_command
from core.config_view import MessageContextConfig, QQBotConfig
from core.peer_activity import record_inbound_peer
from pipeline import MessageContext
from pipeline.runner import run_message_pipeline
from utils.infra.logger import logger
from utils.state import bg_tasks


async def _on_qqbot_base_event(event: Any, adapter: Any) -> None:
    """官方 QQ Bot 消息到达 → 命令分发 / MessageContext → 公共管线。"""
    # 记录来源（权限过滤之前），供 WebUI 白名单/管理员选择器使用
    record_inbound_peer(event)
    is_group = bool(event.is_group)
    # 群消息的发送目标是群 openid（不是成员 openid，否则官方会返回
    # 400 11255「请求的资源不存在(用户/群已注销)」）；单聊才是用户 openid。
    target = (
        str(event.group_id)
        if is_group and getattr(event, "group_id", None)
        else str(event.user_id)
    )

    def _qqbot_send_func(message: OutgoingMessage):
        return adapter.send_message(
            target=target, message=message, is_group=is_group
        )

    async def _qqbot_finish(message: str | OutgoingMessage | None = None):
        """结束回调：接受纯文本或富消息（与 NoneBot 通道语义一致）。"""
        if not message:
            return
        outgoing = (
            message
            if isinstance(message, OutgoingMessage)
            else OutgoingMessage.text(message)
        )
        await adapter.send_message(
            target=target,
            message=outgoing,
            is_group=is_group,
        )

    # 协议层命令识别：命中命令（包括被能力阻断）后不再进入普通消息管线，
    # 避免 "#指令" 被当作聊天内容交给 LLM。
    if await dispatch_command(event, adapter, _qqbot_send_func, _qqbot_finish):
        return

    ctx_cfg = MessageContextConfig.from_global()
    try:
        # original_event 传协议无关 MessageEvent：其 message 段已含内联引用内容，
        # 供 parser 在官方无 get_msg 的情况下解析引用/转发上下文。
        ctx = MessageContext.from_base(event, adapter, ctx_cfg, original_event=event)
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
        receive_mode = str(
            getattr(QQBotConfig.from_global(), "qqbot_receive_mode", "websocket")
            or "websocket"
        )
        if receive_mode == "webhook":
            logger.info("官方 QQ Bot 桥接配置完成（Webhook 模式，无需网关启动）")
            return startup_coros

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


def mount_qqbot_webhook(asgi_app: Any) -> bool:
    """在 ASGI 应用上挂载 Webhook 回调路由（webhook 模式）。

    Returns:
        True=已挂载；False=未启用/非 webhook 模式/配置缺失。
    """
    try:
        cfg = QQBotConfig.from_global()
        if not cfg.qqbot_enable:
            return False
        if str(cfg.qqbot_receive_mode or "websocket") != "webhook":
            return False
        adapter = Services.qqbot()
        secret = str(cfg.qqbot_app_secret or "")
        if adapter is None or not secret:
            logger.error("官方 QQ Bot Webhook 模式缺少适配器或 AppSecret，跳过挂载")
            return False

        from adapters.qqbot.webhook import QQBotWebhookHandler, build_webhook_app

        handler = QQBotWebhookHandler(adapter, secret)
        app, mount_prefix, route_path = build_webhook_app(
            handler, str(cfg.qqbot_webhook_path or "/qqbot/webhook")
        )
        if not mount_prefix:
            logger.error("官方 QQ Bot Webhook 路径需带一级前缀，当前：%s", route_path)
            return False
        asgi_app.mount(mount_prefix, app)
        logger.info(
            "官方 QQ Bot Webhook 已挂载：%s%s", mount_prefix, route_path
        )
        return True
    except Exception as e:
        logger.error(f"官方 QQ Bot Webhook 挂载失败: {e}", exc_info=True)
        return False


__all__ = ["mount_qqbot_webhook", "setup_qqbot_bridge"]
