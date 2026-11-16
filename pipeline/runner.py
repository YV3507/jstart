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
import contextlib
from collections.abc import Awaitable, Callable
from typing import Any

from base.identity import normalize_user_id, platform_of
from core.config_view import HandlerConfig
from pipeline import MessageContext, is_context_safe
from pipeline.manager import commit_agent_history
from utils.infra.logger import logger
from utils.state import bg_tasks
from utils.text.auto_blacklist import (
    heuristic_injection_check as _heuristic_injection_check,
)
from utils.text.auto_blacklist import trigger_injection_response
from utils.text.text_utils import mask_qq

# 占位文本：build_final_text() 在无法提取有效内容时产生的占位串。
# 占位文本路径跳过 LLM 路由，仅做零开销的启发式注入检测。
_PLACEHOLDER_TEXTS = (
    "（用户未发送任何有效内容）",
    "用户发送了一条消息，但未能提取到有效文本内容。",
)


def _agent_only_active(ctx: MessageContext, cfg: Any) -> bool:
    """当前消息是否走 agent-only（回复工具化）路径。

    P0 灰度：仅管理员私聊（cfg.enable_agent_only 总开关 +
    cfg.agent_only_admin_private）；后续可按群白名单扩展。
    """
    if not getattr(cfg, "enable_agent_only", False):
        return False
    if not getattr(cfg, "agent_only_admin_private", True):
        return not ctx.is_group
    if ctx.is_group:
        return False
    admin_ids = getattr(cfg, "admin_ids", None) or []
    return normalize_user_id(ctx.user_id) in {
        normalize_user_id(item) for item in admin_ids
    }


def _agent_only_fallback_text(reply: str) -> str:
    """agent-only 兜底文本：模型未调用 send_reply 时用最终回答直发。

    设计取舍：agent-only 的「沉默」应由模型显式选择（不产出最终文本），
    但部分工具调用能力弱的模型会直接输出正文而忘记调用工具；此时把正文
    交还给 ReplySink 发送（仍走审核/配额/拟人延迟），避免用户完全收不到回复。

    - 去掉 ``[表情:标签]`` 标记并尽量转为 emoji（无法映射则忽略该标签）；
    - 返回空串表示确实没有内容可发，保持沉默。
    """
    text = (reply or "").strip()
    if not text:
        return ""
    from utils.text.meme_utils import extract_meme_tags, tag_to_emoji

    clean_text, tags = extract_meme_tags(text)
    if tags:
        emojis = "".join(filter(None, (tag_to_emoji(tag) for tag in tags)))
        clean_text = f"{clean_text}{emojis}".strip()
    return clean_text


def _keyword_hit(ctx: MessageContext, cfg: Any) -> bool:
    """按 cfg 的关键词配置判定是否命中（与 permission 步保持一致）。"""
    if not getattr(cfg, "enable_keyword_trigger", False):
        return False
    text = ctx.raw_text or ""
    mode = getattr(cfg, "keyword_match_mode", "contain")
    keywords = getattr(cfg, "keyword_list", None) or []
    if mode == "exact":
        return any(text == kw for kw in keywords)
    if mode == "regex":
        import re

        for pattern in keywords:
            try:
                if re.search(pattern, text):
                    return True
            except re.error:
                continue
        return False
    return any(kw in text for kw in keywords)


def _gate_signals(ctx: MessageContext, cfg: Any) -> tuple[bool, bool]:
    """返回 (at_self, keyword_hit)，信号来源与 permission 步保持一致。"""
    from pipeline.steps.permission import _is_mentioned

    return _is_mentioned(ctx), _keyword_hit(ctx, cfg)


async def _run_agent_only(
    ctx: MessageContext,
    cfg: Any,
    *,
    send_func: Any,
    finish_func: Any,
    log_prefix: str,
    effort: str,
    complexity: int,
) -> bool:
    """agent-only 路径：发言只经 send_reply 工具，未发言即静默。"""
    from core.agent_trace import (
        create_agent_trace,
        reset_agent_trace,
        set_agent_trace,
    )
    from core.reply_sink import ReplySink, reset_reply_sink, set_reply_sink

    trace = create_agent_trace(
        conversation_id=str(ctx.conversation_id or ""),
        platform=platform_of(ctx.user_id) or "",
        user_id=str(ctx.user_id or ""),
        user_name=str(getattr(ctx, "user_name", "") or ""),
        message_id=str(getattr(ctx, "message_id", "") or ""),
        text=str(getattr(ctx, "raw_text", "") or ""),
    )
    trace_token = set_agent_trace(trace) if trace is not None else None

    sink = ReplySink(
        adapter=ctx.base_bot,
        target=str(ctx.group_id) if ctx.is_group else str(ctx.user_id),
        is_group=bool(ctx.is_group),
        reply_to=ctx.message_id,
        cfg=cfg,
        nickname=ctx.bot_nickname or str(getattr(ctx.base_bot, "self_id", "") or ""),
        audit_service=ctx.audit_service,
        enable_audit=bool(getattr(ctx._cfg, "enable_output_audit", False)),
        output_audit_fail_message=str(getattr(cfg, "output_audit_fail_message", "") or ""),
    )
    token = set_reply_sink(sink)
    try:
        try:
            reply_text, agent_history_pending = await ctx.generate_reply(
                use_agent=True,
                complexity=complexity,
                effort=effort,
                send_func=send_func,
            )
            # 兜底：部分模型会直接输出正文而忘记调用 send_reply 工具。
            # 此时把正文交回 ReplySink 发送（仍走审核/配额/拟人延迟），
            # 避免「模型明明说话了，用户却什么都收不到」。
            if not sink.sent and getattr(cfg, "agent_only_fallback_send", True):
                fallback_text = _agent_only_fallback_text(reply_text)
                if fallback_text:
                    if trace is not None:
                        trace.event(
                            "reply_fallback",
                            reason="模型未调用 send_reply，回退为直接发送",
                            text=fallback_text,
                        )
                    logger.warning(
                        f"{log_prefix}agent-only 模型未调用 send_reply，回退直发"
                        f"（user={mask_qq(ctx.user_id)}）"
                    )
                    try:
                        await sink.send(fallback_text)
                    except Exception as exc:  # sink.send 内部已兜底，防御性记录
                        logger.error(f"{log_prefix}agent-only 回退发送异常: {exc}")
        except asyncio.CancelledError:
            if trace is not None:
                trace.finish(status="cancelled")
            raise
        except Exception as exc:
            if trace is not None:
                trace.finish(
                    status="error", error=f"{type(exc).__name__}: {exc}"
                )
            raise
    finally:
        reset_reply_sink(token)
        if trace_token is not None:
            reset_agent_trace(trace_token)

    if not sink.sent:
        # 沉默是合法结果：不发送、不写记忆、不提交 agent 历史。
        if trace is not None:
            trace.finish(status="silent", sent=False)
        logger.debug(f"{log_prefix}agent-only 本轮沉默（user={mask_qq(ctx.user_id)}）")
        return False

    final_text = sink.last_text
    if trace is not None:
        trace.finish(status="replied", sent=True, text=final_text)
    if agent_history_pending and isinstance(agent_history_pending[-1], dict):
        agent_history_pending[-1]["content"] = final_text

    def _on_memory_error(exc: BaseException) -> None:
        logger.error("store_memories 后台任务异常", exc_info=exc)

    _memory_task = asyncio.create_task(ctx.store_memories(final_text))
    bg_tasks.track(_memory_task, on_error=_on_memory_error)

    if agent_history_pending:
        await commit_agent_history(ctx.conversation_id, agent_history_pending)
    return True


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
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await scan_task
            raise

        if is_injection:
            if scan_task:
                scan_task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await scan_task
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
                safe, _reason = True, ""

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
    if _agent_only_active(ctx, cfg):
        # P1：同会话严格串行；执行中的会话把新消息投进 inbox，
        # 由正在运行的 agent loop 在 LLM 调用边界 drain（思考期间同轮感知）。
        from core.agent_session import (
            InboundEvent,
            get_session_manager,
            reset_current_session,
            set_current_session,
        )

        manager = get_session_manager()
        manager.ensure_started()
        session = manager.get_or_create(ctx.conversation_id)

        # P2：决策闸门（仅群聊且配置开启时生效；未接入灰度时保持旁路）。
        gate = None
        if ctx.is_group and bool(getattr(cfg, "enable_agent_gate", False)):
            from core.agent_gate import get_agent_gate

            gate = get_agent_gate(cfg)
            at_self, keyword_hit = _gate_signals(ctx, cfg)
            decision = gate.evaluate(
                ctx.conversation_id,
                at_self=at_self,
                keyword_hit=keyword_hit,
                is_group=True,
            )
            if not decision.engage:
                logger.debug(f"{log_prefix}决策闸门跳过（{decision.reason}）")
                return

        # P2：成本预算（每会话每日 token 上限，0=关闭）
        token_budget_limit = int(getattr(cfg, "agent_daily_token_budget", 0) or 0)
        if token_budget_limit > 0 and session.tokens_today() >= token_budget_limit:
            logger.debug(
                f"{log_prefix}会话每日 token 预算已用尽"
                f"（{session.tokens_today()}/{token_budget_limit}），跳过本轮"
            )
            return

        event = InboundEvent(
            conversation_id=ctx.conversation_id,
            platform=platform_of(ctx.user_id) or "",
            kind="group" if ctx.is_group else "user",
            text=ctx.raw_text or "",
            message_id=ctx.message_id or 0,
            sender_id=str(ctx.user_id or ""),
            extra={"user_name": ctx.user_name or ""},
        )

        # P1：事件总线广播（订阅方可做观测/外部消费者，失败不影响主链路）
        try:
            from core.event_bus import TOPIC_INBOUND_MESSAGE, get_event_bus

            await get_event_bus().publish(TOPIC_INBOUND_MESSAGE, event.to_dict())
        except Exception as e:  # 观测链路失败不影响入站处理
            logger.debug(f"事件总线发布失败: {e}")

        if session.lock().locked():
            session.submit(event)
            logger.debug(f"{log_prefix}会话忙，消息已入 inbox（{session.pending_count()} 条待处理）")
            return

        # P2：跨会话并发上限（同会话锁仍在其内，保证同会话串行）
        async with manager.semaphore, session.lock():
            # debounce 聚合窗口：给连续消息留出同批入 inbox 的机会
            remaining = session.debounce_remaining(
                int(getattr(cfg, "agent_debounce_ms", 0) or 0)
            )
            if remaining > 0:
                await asyncio.sleep(remaining)
            from core.agent_budget import (
                SessionTokenBudget,
                reset_token_budget,
                set_token_budget,
            )

            budget = SessionTokenBudget()
            token = set_current_session(session)
            budget_token = set_token_budget(budget)
            sent = False
            try:
                sent = await _run_agent_only(
                    ctx, cfg, send_func=send_func, finish_func=finish_func,
                    log_prefix=log_prefix, effort=effort, complexity=complexity,
                )
            finally:
                reset_current_session(token)
                reset_token_budget(budget_token)
                session.add_tokens(budget.total)
                session.save_snapshot()
            if sent and gate is not None:
                gate.note_reply(ctx.conversation_id)
        return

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
