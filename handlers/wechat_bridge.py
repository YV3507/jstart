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
from collections.abc import Callable, Coroutine
from typing import Any

from base.message import OutgoingMessage
from base.service_registry import Services
from core.config_view import HandlerConfig, MessageContextConfig
from pipeline import MessageContext
from pipeline.manager import commit_agent_history
from utils.infra.logger import logger
from utils.text.auto_blacklist import heuristic_injection_check as _heuristic_injection_check
from utils.text.auto_blacklist import trigger_injection_response

# 占位文本：build_final_text() 在无法提取有效内容时产生的占位串。
# 与 OneBot 主路径 (handlers/message.py) 保持一致。
_PLACEHOLDER_TEXTS = (
    "（用户未发送任何有效内容）",
    "用户发送了一条消息，但未能提取到有效文本内容。",
)

# 后台任务追踪集：防止微信桥接 start() 长任务被 GC 回收导致桥接静默断开。
# 与 pipeline/manager.py 的 _track_background_task 惯例一致。
_bg_tasks: set[asyncio.Task] = set()


async def _on_wechat_base_event(event: Any, adapter: Any) -> None:
    """微信消息到达 → 创建 MessageContext → 执行消息处理管线。"""
    ctx_cfg = MessageContextConfig.from_global()

    def _wechat_send_func(message: OutgoingMessage):
        return adapter.send_message(
            target=str(event.user_id),
            message=message,
            is_group=False,
        )

    async def _wechat_finish(message: str | None = None):
        """trigger_injection_response 的结束回调：有文本时发送给用户，否则静默。"""
        if message:
            await adapter.send_message(
                target=str(event.user_id),
                message=OutgoingMessage.text(message),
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

        cfg = HandlerConfig.from_global()
        if not await ctx.audit_input():
            # 与 OneBot 主路径一致：输入审核拒绝时发送拒绝提示（配置为空则静默）
            if cfg.input_audit_reject_message:
                await adapter.send_message(
                    target=str(event.user_id),
                    message=OutgoingMessage.text(cfg.input_audit_reject_message),
                    is_group=False,
                )
            return
        if ctx.final_text in _PLACEHOLDER_TEXTS:
            # 占位文本：对原始用户消息做启发式注入检测（微秒级），不额外调用 LLM。
            # 与 OneBot 主路径 (handlers/message.py) 保持一致。
            complexity, effort, is_injection = 0, "low", _heuristic_injection_check(ctx.raw_text)
            logger.debug(f"检测到占位文本，跳过路由 LLM 调用，启发式注入={is_injection}")
            if is_injection:
                await trigger_injection_response(
                    ctx.user_id, cfg,
                    _wechat_finish,
                    logger_msg="占位文本注入检测",
                )
                return
        else:
            complexity, effort, is_injection = await ctx.route(send_func=_wechat_send_func)
            if is_injection:
                # 与 OneBot 主路径一致：注入检测触发统一响应（自动黑名单 + 拦截提示）
                await trigger_injection_response(
                    ctx.user_id, cfg,
                    _wechat_finish,
                    logger_msg="注入检测",
                )
                return
        # 自适应路由：启用路由时按复杂度决定是否进入 Agent 工具调用循环（与 OneBot 主路径一致）
        use_agent = (
            ctx_cfg.enable_agent
            and ctx_cfg.enable_agent_routing
            and complexity >= 1
        )
        llm_reply, agent_history_pending = await ctx.generate_reply(
            use_agent=use_agent,
            complexity=complexity,
            effort=effort,
            send_func=_wechat_send_func,
        )
        if not await ctx.audit_output(llm_reply):
            # 与 OneBot 主路径一致：输出审核失败时发送失败提示（配置为空则静默）
            if cfg.output_audit_fail_message:
                await adapter.send_message(
                    target=str(event.user_id),
                    message=OutgoingMessage.text(cfg.output_audit_fail_message),
                    is_group=False,
                )
            return
        sent = await ctx.send_reply(llm_reply, send_func=None)
        if not sent:
            # 用户未收到回复（重试耗尽）：不提交记忆/历史，避免语义不一致
            logger.warning(f"微信回复发送失败（user={event.user_id}），跳过记忆提交")
            return

        # ⚡ 后台存储记忆 — 不阻塞用户回复，存储异常不影响已生成的回复发送
        _memory_task = asyncio.create_task(ctx.store_memories(llm_reply))
        _bg_tasks.add(_memory_task)
        _memory_task.add_done_callback(_bg_tasks.discard)

        def _on_memory_done(t):
            if t.cancelled():
                return
            exc = t.exception()
            if exc:
                logger.error("store_memories 后台任务异常", exc_info=exc)

        _memory_task.add_done_callback(_on_memory_done)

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
                # 持有强引用防 GC 取消（长任务；done 时自动清理）
                _bg_tasks.add(_wechat_task)
                _wechat_task.add_done_callback(_bg_tasks.discard)

                def _on_wechat_done(t):
                    if t.cancelled():
                        logger.warning("微信桥接后台任务被取消")
                        return
                    exc = t.exception()
                    if exc:
                        logger.error("微信桥接后台任务异常", exc_info=exc)

                _wechat_task.add_done_callback(_on_wechat_done)

            startup_coros.append(_start_wechat)

        logger.info("微信桥接配置已完成")
    except Exception as e:
        logger.error(f"微信桥接启动配置失败: {e}")

    return startup_coros
