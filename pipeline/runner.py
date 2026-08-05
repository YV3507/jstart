# pipeline/runner.py
"""
消息处理管线公共编排器（run_message_pipeline）。

收敛 handlers/message.py 与 handlers/wechat_bridge.py 两处重复的管线编排链
（initialize→check_permission→wait_rate_limit→images→audit→route→generate→send→store→commit），
消除微信桥接"精简副本"与 OneBot 主路径的漂移风险（见 docs/TODO.md 1.3-②）。

两平台入口仅提供差异（通过参数注入）：
  - send_func:    回复/流式输出发送回调
                  （OneBot: message_handler.send；微信: adapter.send_message 包装）
  - finish_func:  结束/提示消息回调，接受 str | None
                  （OneBot: message_handler.finish；微信: adapter.send_message 包装）
  - enable_security_scan: 上下文安全扫描开关
                  （OneBot: HandlerConfig.enable_context_security_scan；微信保持原行为：关闭）
  - log_prefix:   日志前缀（区分平台来源）
"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from core.config_view import HandlerConfig
from pipeline import MessageContext, is_context_safe
from pipeline.manager import commit_agent_history
from utils.infra.logger import logger
from utils.state import bg_tasks
from utils.text.auto_blacklist import heuristic_injection_check as _heuristic_injection_check
from utils.text.auto_blacklist import trigger_injection_response
from utils.text.text_utils import mask_qq

# 占位文本：build_final_text() 在无法提取有效内容时产生的占位串。
# 占位文本路径跳过 LLM 路由，仅做零开销的启发式注入检测。
_PLACEHOLDER_TEXTS = (
    "（用户未发送任何有效内容）",
    "用户发送了一条消息，但未能提取到有效文本内容。",
)


async def run_message_pipeline(
    ctx: MessageContext,
    *,
    send_func: Any,
    finish_func: Any,
    log_prefix: str = "",
    enable_security_scan: bool = False,
    current_active: int = 1,
    after_initialize: Callable[[MessageContext], Awaitable[None]] | None = None,
) -> None:
    """执行消息处理管线公共步骤。

    Args:
        ctx: 已创建并完成协议前置转换的 MessageContext
        send_func: 回复发送回调（route()/generate_reply() 的流式输出入口）
        finish_func: 结束/提示消息回调，接受 str | None
        log_prefix: 日志前缀（如 "微信"/"OneBot"）
        enable_security_scan: 是否启用上下文安全扫描（微信路径保持原行为关闭）
        current_active: 当前并发活跃 handler 计数（OneBot 并行发送优化用）
        after_initialize: initialize() 完成、权限检查前调用的钩子（OneBot 消息聚集合并用）
    """
    cfg = HandlerConfig.from_global()

    await ctx.initialize()
    if after_initialize is not None:
        await after_initialize(ctx)
    if not await ctx.check_permission():
        ctx._cancel_enhance_task()
        return
    logger.debug(f"权限检查通过 user={mask_qq(ctx.user_id)} is_group={ctx.is_group}")

    # 等待限流配额（阻塞直到窗口内有可用配额，不吞消息）
    await ctx.wait_rate_limit()

    await ctx.extract_images()
    await ctx.process_images()
    await ctx.build_final_text()

    if not await ctx.audit_input():
        # 输入审核拒绝时发送拒绝提示（配置为空则静默）
        if cfg.input_audit_reject_message:
            await finish_func(cfg.input_audit_reject_message)
        return

    if ctx.final_text in _PLACEHOLDER_TEXTS:
        # 占位文本：对原始用户消息做启发式注入检测（微秒级），不额外调用 LLM。
        # 检测对象是 ctx.raw_text（用户原始输入），而非占位文本本身。
        complexity, effort, is_injection = 0, "low", _heuristic_injection_check(ctx.raw_text)
        logger.debug(f"检测到占位文本，跳过路由 LLM 调用，启发式注入={is_injection}")

        if is_injection:
            await trigger_injection_response(
                ctx.user_id, cfg,
                finish_func,
                logger_msg="占位文本注入检测",
            )
            return

        # 占位文本时简化处理：串行执行安全扫描（如有）
        if enable_security_scan:
            safe, reason = await is_context_safe(
                conversation_id=ctx.conversation_id,
                llm_service=ctx.llm_service,
                current_user_message=ctx.final_text,
                check_interval=cfg.context_security_scan_interval,
            )
            if not safe:
                await _handle_security_breach(ctx, cfg, finish_func)
                return
    else:
        # ⚡ 并行执行：路由分类 + 上下文安全扫描（两步独立 LLM 调用）
        # 快照 final_text：即使未来 route() 修改 ctx.final_text，scan_task 仍基于正确输入
        _current_final_text = ctx.final_text
        scan_task = None
        if enable_security_scan:
            scan_task = asyncio.create_task(
                is_context_safe(
                    conversation_id=ctx.conversation_id,
                    llm_service=ctx.llm_service,
                    current_user_message=_current_final_text,
                    check_interval=cfg.context_security_scan_interval,
                )
            )

        try:
            complexity, effort, is_injection = await ctx.route(send_func=send_func)
        except Exception:
            # route() 抛异常时清理 scan_task，避免后台任务泄漏
            if scan_task:
                scan_task.cancel()
                try:
                    await scan_task
                except (asyncio.CancelledError, Exception):
                    pass
            raise

        if is_injection:
            if scan_task:
                scan_task.cancel()
                try:
                    await scan_task
                except (asyncio.CancelledError, Exception):
                    pass
            await trigger_injection_response(
                ctx.user_id, cfg,
                finish_func,
                logger_msg="注入检测",
            )
            return

        # 等待安全扫描结果（可能已完成）
        if scan_task:
            try:
                safe, reason = await scan_task
            except asyncio.CancelledError:
                safe, reason = True, ""

            if not safe:
                await _handle_security_breach(ctx, cfg, finish_func)
                return

    # 自适应路由：启用路由时按复杂度决定是否进入 Agent 工具调用循环
    # （复杂度 0 → 直接回复，>=1 → Agent），与 pipeline/steps/routing.py 文档一致；
    # 未启用路由时保持原行为（直接回复）。占位文本复杂度为 0，自然走直接回复。
    use_agent = (
        cfg.enable_agent
        and cfg.enable_agent_routing
        and complexity >= 1
    )
    logger.debug(f"开始生成回复 use_agent={use_agent} complexity={complexity} effort={effort}")
    llm_reply, agent_history_pending = await ctx.generate_reply(
        use_agent=use_agent,
        complexity=complexity,
        effort=effort,
        send_func=send_func,
    )

    if not await ctx.audit_output(llm_reply):
        # 输出审核失败时发送失败提示（配置为空则静默）
        if cfg.output_audit_fail_message:
            await finish_func(cfg.output_audit_fail_message)
        return

    sent = await ctx.send_reply(llm_reply, send_func, current_active)
    if not sent:
        # 用户未收到回复（重试耗尽）：不提交记忆/Agent 历史，避免语义不一致
        logger.warning(
            f"{log_prefix}回复发送失败（user={mask_qq(ctx.user_id)}），跳过记忆提交"
        )
        return

    # ⚡ 后台存储记忆 — 不阻塞用户回复
    def _on_memory_error(exc: BaseException) -> None:
        logger.error("store_memories 后台任务异常", exc_info=exc)

    _memory_task = asyncio.create_task(ctx.store_memories(llm_reply))
    bg_tasks.track(_memory_task, on_error=_on_memory_error)

    # ⚠ 并发安全：Agent 历史延迟提交
    # Agent 模式在 generate_reply() 中返回本地历史副本（user_msg + assistant_reply），
    # 不直接写入全局 agent_history。
    # 仅在 send_reply 成功后，通过 per-conversation 锁保护下的 append 操作提交，
    # 避免同一会话的并发消息相互覆盖。
    if agent_history_pending:
        await commit_agent_history(ctx.conversation_id, agent_history_pending)


async def _handle_security_breach(ctx: MessageContext, cfg: Any, finish_func: Any) -> None:
    """上下文安全扫描违规的统一响应处理（延迟导入避免循环依赖）。"""
    from pipeline.security import handle_context_security_breach

    await handle_context_security_breach(
        conversation_id=ctx.conversation_id,
        user_id=ctx.user_id,
        cfg=cfg,
        finish_func=finish_func,
        trigger_blacklist_func=trigger_injection_response,
    )
