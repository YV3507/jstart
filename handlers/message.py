# handlers/message.py
"""
主消息处理器 — 消息管线的入口与编排器。

职责：
  作为 NoneBot 消息事件的入口，接管所有非命令消息，
  编排完整的消息处理管线（共 12 步，见 MessageContext 文档）。

处理流程：
  1. 消息去重（TTLCache，防重复处理同一条消息）
  2. 命令过滤（以命令前缀开头的消息跳过）
  3. 协议前置转换（OneBot 原生事件 → 协议无关抽象事件）
  4. 创建 MessageContext 并逐步骤执行管线
  5. 特殊路径：占位文本消息跳过 LLM 路由（使用启发式注入检测）
  6. 正常路径：并行执行路由评估 + 上下文安全扫描
  7. 异常处理：限流/API 错误/未知异常的事务性回滚

本文件是项目中**唯一**直接使用 NoneBot 装饰器（on_message）的文件。
其他 handler（命令/通知）通过 core/event_bindings.py 注册。

关联文档：
  - 管线详解：pipeline/message_context.py
  - 步骤实现：pipeline/steps/
  - 协议前置转换：adapters/onebot_v11/event.py
  - 自动黑名单：utils/text/auto_blacklist.py
"""

import asyncio

from cachetools import TTLCache
from nonebot import on_message
from nonebot.adapters.onebot.v11 import Bot, Message, MessageEvent
from nonebot.exception import FinishedException
from openai import OpenAIError

from adapters import get_adapter as _get_adapter
from base.service_registry import Services as _Services
from base.service_registry import registry as _service_registry
from base.service_registry import set_current_bot_adapter as _set_bot_adapter
from core.config_view import HandlerConfig, MessageContextConfig
from pipeline import MessageContext, is_context_safe
from pipeline.manager import commit_agent_history
from pipeline.message_aggregator import MessageAggregator
from utils.infra.cache_registry import register_cache_cleaner
from utils.infra.errors import RateLimitExceeded
from utils.infra.logger import logger
from utils.state import message_dedup as _message_dedup
from utils.text.auto_blacklist import heuristic_injection_check as _heuristic_injection_check
from utils.text.auto_blacklist import trigger_injection_response
from utils.text.text_utils import mask_qq

# 占位文本：build_final_text() 在无法提取有效内容时产生的占位串。
# 占位文本路径跳过 LLM 路由，仅做零开销的启发式注入检测。
_PLACEHOLDER_TEXTS = (
    "（用户未发送任何有效内容）",
    "用户发送了一条消息，但未能提取到有效文本内容。",
)


_processed_message_ids: TTLCache | None = None
"""已处理消息 ID 缓存，首次使用时通过 _get_processed_message_ids() 延迟初始化"""

# 后台任务追踪集：防止 fire-and-forget 任务（如 store_memories）被 GC 回收。
# 与 pipeline/manager.py 的 _track_background_task 惯例一致。
_bg_tasks: set[asyncio.Task] = set()


def _get_processed_message_ids() -> TTLCache:
    """惰性获取消息去重缓存，避免模块导入时触发全局配置加载。"""
    global _processed_message_ids
    if _processed_message_ids is None:
        cfg = HandlerConfig.from_global()
        if _message_dedup.processed_message_ids is None:
            _message_dedup.processed_message_ids = TTLCache(
                maxsize=cfg.message_dedup_maxsize, ttl=cfg.message_dedup_ttl
            )
        _processed_message_ids = _message_dedup.processed_message_ids
    return _processed_message_ids


message_handler = on_message(block=False)

# 消息语义聚集器单例（惰性初始化，避免模块导入时触发全局配置加载）
_message_aggregator: MessageAggregator | None = None


def _get_message_aggregator() -> MessageAggregator:
    """惰性获取消息聚集器，避免模块导入时触发全局配置加载。"""
    global _message_aggregator
    if _message_aggregator is None:
        cfg = MessageContextConfig.from_global()
        _message_aggregator = MessageAggregator(
            timeout=cfg.message_aggregation_timeout,
            max_segments=cfg.message_aggregation_max_segments,
            separator=cfg.message_aggregation_separator,
        )
    return _message_aggregator


def _clear_processed_message_ids():
    """热重载时清空消息去重缓存，并按最新配置重建（而非沿用旧 maxsize/ttl）。"""
    global _processed_message_ids
    cache = _processed_message_ids
    old_count = len(cache) if cache else 0
    # 置空缓存对象而非仅 clear()：下一次消息到来时 _get_processed_message_ids()
    # 会用热重载后的 message_dedup_maxsize / message_dedup_ttl 重新初始化
    _processed_message_ids = None
    _message_dedup.processed_message_ids = None
    if old_count:
        logger.debug(f"已清理消息去重缓存，清除了 {old_count} 条记录")


register_cache_cleaner(_clear_processed_message_ids)

_active_handlers = _message_dedup.active_handlers

async def _inc_handler() -> int:
    # 以 message_dedup.active_handlers 为唯一真源：热重载 reset() 后
    # 本模块缓存的 _active_handlers 可能失联，若从本地缓存自增会写回错误计数。
    global _active_handlers
    async with _message_dedup.handlers_lock:
        _message_dedup.active_handlers += 1
        _active_handlers = _message_dedup.active_handlers
        return _active_handlers

async def _dec_handler() -> None:
    global _active_handlers
    async with _message_dedup.handlers_lock:
        # 零值保护：计数已被 reset() 归零时不再递减
        if _message_dedup.active_handlers > 0:
            _message_dedup.active_handlers -= 1
        _active_handlers = _message_dedup.active_handlers


@message_handler.handle()
async def handle_message(event: MessageEvent, bot: Bot):
    _msg_ids = _get_processed_message_ids()
    current_active = await _inc_handler()
    ctx: MessageContext | None = None
    aggregation_host = False  # 仅 host handler 拥有聚集缓冲区的清理权
    try:
        if event.message_id in _msg_ids:
            logger.debug(f"跳过重复消息: {event.message_id}")
            return
        _msg_ids[event.message_id] = True

        raw_text = event.get_plaintext().strip()
        if any(raw_text.startswith(prefix) for prefix in HandlerConfig.from_global().command_start):
            return

        _adapter = _get_adapter()
        base_event = _adapter.convert_message_event(event, str(bot.self_id))
        bot_adapter = _adapter.create_bot_adapter(bot)
        # 注册 Bot 适配器到 ServiceRegistry（旧路径兼容）+ contextvar（并发安全）
        _service_registry.register(_Services.BOT, bot_adapter)
        _set_bot_adapter(bot_adapter)
        ctx = MessageContext.from_base(
            base_event, bot_adapter,
            original_event=event, original_bot=bot,
        )

        # ═══ 消息语义聚集（P1）═══ 在 initialize/权限检查之前 ═══
        # 必须在权限检查之前执行，否则无 @/关键词的消息在 check_permission()
        # 处被丢弃，永远无法进入 buffer，导致后续带 @ 的消息无法聚集前者。
        if MessageContextConfig.from_global().enable_message_aggregation:
            aggregated, is_host = await _get_message_aggregator().push(
                user_id=str(ctx.user_id),
                conversation_id=ctx.conversation_id,
                text=ctx.raw_text,
            )
            if aggregated is None and is_host:
                aggregation_host = True
                # 当前 handler 为 host，等待超时聚集
                aggregated = await _get_message_aggregator().wait_for_aggregation(
                    user_id=str(ctx.user_id),
                    conversation_id=ctx.conversation_id,
                )
            if aggregated is None:
                # 非 host handler：直接退出，不执行后续任何步骤
                logger.debug(f"消息聚集等待态, user={mask_qq(ctx.user_id)}, conv={ctx.conversation_id}")
                return
            # 聚集完成：用聚合文本覆盖 raw_text/user_text
            ctx.data.raw_text = aggregated
            ctx.data.user_text = aggregated
            logger.debug(f"消息聚集完成, user={mask_qq(ctx.user_id)}, text={aggregated!r}")

        await ctx.initialize()

        if MessageContextConfig.from_global().enable_message_aggregation:
            # 等待引用/转发解析完成，将引用上下文合并到聚合文本中
            await ctx.ensure_enhanced_message()
            enhanced = ctx.data.user_text
            aggregated = ctx.data.raw_text
            if enhanced and enhanced != aggregated and ctx.data.base_event is not None:
                base_text = ctx.data.base_event.get_plaintext().strip()
                if enhanced.startswith(base_text):
                    extra = enhanced[len(base_text):].strip()
                    if extra:
                        ctx.data.user_text = f"{extra}\n{aggregated}"
                        ctx.data.raw_text = f"{extra}\n{aggregated}"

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
            cfg = HandlerConfig.from_global()
            if cfg.input_audit_reject_message:
                await message_handler.finish(Message(cfg.input_audit_reject_message))
            return

        cfg = HandlerConfig.from_global()

        if ctx.final_text in _PLACEHOLDER_TEXTS:
            # 占位文本：对原始用户消息做启发式注入检测（微秒级），不额外调用 LLM。
            # 检测对象是 ctx.raw_text（用户原始输入），而非占位文本本身。
            complexity, effort, is_injection = 0, "low", _heuristic_injection_check(ctx.raw_text)
            logger.debug(f"检测到占位文本，跳过路由 LLM 调用，启发式注入={is_injection}")

            if is_injection:
                await trigger_injection_response(
                    ctx.user_id, cfg,
                    message_handler.finish,
                    logger_msg="占位文本注入检测",
                )
                return

            # 占位文本时简化处理：串行执行安全扫描（如有）
            if cfg.enable_context_security_scan:
                safe, reason = await is_context_safe(
                    conversation_id=ctx.conversation_id,
                    llm_service=ctx.llm_service,
                    current_user_message=ctx.final_text,
                    check_interval=cfg.context_security_scan_interval,
                )
                if not safe:
                    from pipeline.security import handle_context_security_breach
                    await handle_context_security_breach(
                        conversation_id=ctx.conversation_id,
                        user_id=ctx.user_id,
                        cfg=cfg,
                        finish_func=message_handler.finish,
                        trigger_blacklist_func=trigger_injection_response,
                    )
                    return
        else:
            # ⚡ 并行执行：路由分类 + 上下文安全扫描（两步独立 LLM 调用）
            # 快照 final_text：即使未来 route() 修改 ctx.final_text，scan_task 仍基于正确输入
            _current_final_text = ctx.final_text
            scan_task = None
            if cfg.enable_context_security_scan:
                scan_task = asyncio.create_task(
                    is_context_safe(
                        conversation_id=ctx.conversation_id,
                        llm_service=ctx.llm_service,
                        current_user_message=_current_final_text,
                        check_interval=cfg.context_security_scan_interval,
                    )
                )

            try:
                complexity, effort, is_injection = await ctx.route(message_handler.send)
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
                    message_handler.finish,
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
                    from pipeline.security import handle_context_security_breach
                    await handle_context_security_breach(
                        conversation_id=ctx.conversation_id,
                        user_id=ctx.user_id,
                        cfg=cfg,
                        finish_func=message_handler.finish,
                        trigger_blacklist_func=trigger_injection_response,
                    )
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
        llm_reply, agent_history_pending = await ctx.generate_reply(use_agent, complexity, effort, message_handler.send)

        if not await ctx.audit_output(llm_reply):
            if cfg.output_audit_fail_message:
                await message_handler.finish(Message(cfg.output_audit_fail_message))
            return

        sent = await ctx.send_reply(llm_reply, message_handler.send, current_active)
        if not sent:
            # 用户未收到回复（重试耗尽）：不提交记忆/Agent 历史，避免语义不一致
            logger.warning(
                f"回复发送失败（user={mask_qq(ctx.user_id)}），跳过记忆提交"
            )
            return

        # ⚡ 后台存储记忆 — 不阻塞用户回复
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

        # ⚠ 并发安全：Agent 历史延迟提交
        # Agent 模式在 generate_reply() 中返回本地历史副本（user_msg + assistant_reply），
        # 不直接写入全局 agent_history。
        # 仅在 send_reply 成功后，通过 per-conversation 锁保护下的 append 操作提交，
        # 避免同一会话的并发消息相互覆盖。
        if agent_history_pending:
            await commit_agent_history(ctx.conversation_id, agent_history_pending)

    except RateLimitExceeded as e:
        logger.warning(f"限流: {e}")
        if ctx:
            await ctx.rollback()
            if MessageContextConfig.from_global().enable_message_aggregation and aggregation_host:
                _get_message_aggregator().cancel(str(ctx.user_id), ctx.conversation_id)
        await message_handler.finish(Message("系统繁忙，请稍后再试"))
    except OpenAIError as e:
        logger.error(f"LLM调用失败: {e}")
        if ctx:
            await ctx.rollback()
            if MessageContextConfig.from_global().enable_message_aggregation and aggregation_host:
                _get_message_aggregator().cancel(str(ctx.user_id), ctx.conversation_id)
        await message_handler.finish(Message("AI服务暂时不可用，请稍后再试"))
    except FinishedException:
        raise
    except asyncio.CancelledError:
        # 清理消息聚集缓冲区（防孤儿化），然后重新抛出
        # 仅 host handler 有权取消缓冲区，避免破坏其他 handler 正在进行的聚集
        if ctx and MessageContextConfig.from_global().enable_message_aggregation and aggregation_host:
            _get_message_aggregator().cancel(str(ctx.user_id), ctx.conversation_id)
        raise
    except Exception as e:
        logger.error(f"消息处理异常: {e}", exc_info=True)
        if ctx:
            await ctx.rollback()
            if MessageContextConfig.from_global().enable_message_aggregation and aggregation_host:
                _get_message_aggregator().cancel(str(ctx.user_id), ctx.conversation_id)
        await message_handler.finish(Message("处理失败，请稍后再试"))
    finally:
        # 兜底清理：确保消息聚集缓冲区不在 _buffers 中残留
        # 仅 host handler 清理，非 host handler 提前 return 时不得触碰缓冲区
        if ctx and MessageContextConfig.from_global().enable_message_aggregation and aggregation_host:
            _get_message_aggregator().cancel(str(ctx.user_id), ctx.conversation_id)
        await _dec_handler()
