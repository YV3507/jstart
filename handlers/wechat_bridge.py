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
from typing import Any, Callable, Coroutine, List

from base.service_registry import Services
from base.message import OutgoingMessage
from pipeline import MessageContext
from pipeline.manager import commit_agent_history
from utils.infra.logger import logger
from core.config_view import MessageContextConfig


async def _on_wechat_base_event(event: Any, adapter: Any) -> None:
    """微信消息到达 → 创建 MessageContext → 执行消息处理管线。"""
    ctx_cfg = MessageContextConfig.from_global()

    def _wechat_send_func(message: OutgoingMessage):
        return adapter.send_message(
            target=str(event.user_id),
            message=message,
            is_group=False,
        )

    try:
        ctx = MessageContext.from_base(event, adapter, ctx_cfg)
        await ctx.initialize()
        if not await ctx.check_permission():
            return
        # 等待限流配额（阻塞直到窗口内有可用配额，不吞消息）
        await ctx.wait_rate_limit()
        await ctx.extract_images()
        await ctx.process_images()
        await ctx.build_final_text()
        if not await ctx.audit_input():
            return
        complexity, effort, is_injection = await ctx.route(send_func=_wechat_send_func)
        if is_injection:
            return
        use_agent = ctx_cfg.enable_agent and ctx_cfg.enable_agent_routing
        llm_reply, agent_history_pending = await ctx.generate_reply(
            use_agent=use_agent,
            complexity=complexity,
            effort=effort,
            send_func=_wechat_send_func,
        )
        if not await ctx.audit_output(llm_reply):
            return
        await ctx.store_memories(llm_reply)
        await ctx.send_reply(llm_reply, send_func=None)

        # ⚠ 并发安全：Agent 历史延迟提交（与 OneBot handler 相同模式）
        if agent_history_pending:
            await commit_agent_history(ctx.conversation_id, agent_history_pending)
    except Exception as e:
        logger.error(f"微信消息处理管线异常: {e}", exc_info=True)
        try:
            await adapter.send_message(
                target=str(event.user_id),
                message=OutgoingMessage.text("处理消息时遇到错误，请稍后再试。"),
                is_group=False,
            )
        except Exception:
            pass


def setup_wechat_bridge() -> List[Callable[[], Coroutine[Any, Any, None]]]:
    """
    配置微信桥接并返回启动协程列表。

    从 ServiceRegistry 获取微信适配器实例，注册消息回调。
    返回的启动协程由 Application 注册到框架运行时的 on_startup 生命周期。

    Returns:
        启动协程列表（通常为 0 或 1 个），供 Application 注册到框架生命周期
    """
    startup_coros: List[Callable[[], Coroutine[Any, Any, None]]] = []
    try:
        wechat_adapter = Services.wechat()
        if wechat_adapter is not None and hasattr(wechat_adapter, 'start'):
            wechat_adapter.on_message_callback = _on_wechat_base_event

            async def _start_wechat():
                logger.info("微信桥接服务将在后台启动（扫码登录后即自动恢复）...")
                asyncio.create_task(wechat_adapter.start())

            startup_coros.append(_start_wechat)

        logger.info("微信桥接配置已完成")
    except Exception as e:
        logger.error(f"微信桥接启动配置失败: {e}")

    return startup_coros
