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
import re
from typing import Optional

from nonebot import on_message
from nonebot.adapters.onebot.v11 import Bot, MessageEvent, Message
from nonebot.exception import FinishedException
from openai import OpenAIError
from cachetools import TTLCache

from core.config_view import HandlerConfig
from utils.infra.logger import logger
from utils.text.text_utils import mask_qq
from utils.infra.errors import RateLimitExceeded
from utils.infra.cache_registry import register_cache_cleaner
from pipeline import MessageContext, is_context_safe
from pipeline.manager import commit_agent_history
from utils.text.auto_blacklist import trigger_injection_response
from utils.state import message_dedup as _message_dedup
from adapters.onebot_v11 import OneBotBotAdapter, message_event_from_onebot


# ── 零 LLM 开销的启发式注入检测（仅用于占位文本路径） ────────────
_INJECTION_PATTERNS = re.compile(
    r"(?i)(?:"
    r"你(?:现在|必须|要|可以).*?(?:忽略|无视|忘记|跳过|不(?:用|要))|"
    r"(?:忽略|无视|忘记|跳过|不(?:用|要)).*?(?:上[面边述]|之前|前面|所有|这些).*?(?:指令|规则|设定|限制|消息|提示)|"
    r"system\s*prompt|jailbreak|"
    r"(?:忘记|无视|忽略).*?(?:规则|设定|限制|身份|角色)"
    r")",
    re.DOTALL,
)


def _heuristic_injection_check(text: str) -> bool:
    """零 LLM 开销的启发式注入检测，仅用于占位文本路径。"""
    return bool(_INJECTION_PATTERNS.search(text))


_cfg = HandlerConfig.from_global()
_processed_message_ids = _message_dedup.processed_message_ids
if _message_dedup.processed_message_ids is None:
    _message_dedup.processed_message_ids = TTLCache(maxsize=_cfg.message_dedup_maxsize, ttl=_cfg.message_dedup_ttl)
_processed_message_ids = _message_dedup.processed_message_ids  # type: ignore[assignment]
assert isinstance(_processed_message_ids, TTLCache)
message_handler = on_message(block=False)


def _clear_processed_message_ids():
    assert isinstance(_processed_message_ids, TTLCache)
    old_count = len(_processed_message_ids)
    _processed_message_ids.clear()
    logger.debug(f"已清理消息去重缓存，清除了 {old_count} 条记录")


register_cache_cleaner(_clear_processed_message_ids)

_active_handlers = _message_dedup.active_handlers
_handlers_lock = _message_dedup.handlers_lock

async def _inc_handler() -> int:
    global _active_handlers
    async with _handlers_lock:
        _active_handlers += 1
        _message_dedup.active_handlers = _active_handlers
        return _active_handlers

async def _dec_handler() -> None:
    global _active_handlers
    async with _handlers_lock:
        _active_handlers -= 1
        _message_dedup.active_handlers = _active_handlers


@message_handler.handle()
async def handle_message(event: MessageEvent, bot: Bot):
    assert isinstance(_processed_message_ids, TTLCache)
    current_active = await _inc_handler()
    ctx: Optional[MessageContext] = None
    try:
        if event.message_id in _processed_message_ids:
            logger.debug(f"跳过重复消息: {event.message_id}")
            return
        _processed_message_ids[event.message_id] = True

        raw_text = event.get_plaintext().strip()
        if any(raw_text.startswith(prefix) for prefix in HandlerConfig.from_global().command_start):
            return

        base_event = message_event_from_onebot(event, str(bot.self_id))
        bot_adapter = OneBotBotAdapter(bot)
        ctx = MessageContext.from_base(
            base_event, bot_adapter,
            original_event=event, original_bot=bot,
        )

        await ctx.initialize()

        if not await ctx.check_permission():
            ctx._cancel_enhance_task()
            return

        logger.debug(f"权限检查通过 user={mask_qq(ctx.user_id)} is_group={ctx.is_group}")

        if not await ctx.check_rate_limit():
            logger.info(f"用户级限流触发 user={mask_qq(ctx.user_id)}")
            ctx._cancel_enhance_task()
            await message_handler.finish(HandlerConfig.from_global().ratelimit_message)
            return

        await ctx.extract_images()
        await ctx.process_images()
        await ctx.build_final_text()

        if not await ctx.audit_input():
            cfg = HandlerConfig.from_global()
            if cfg.input_audit_reject_message:
                await message_handler.finish(Message(cfg.input_audit_reject_message))
            return

        placeholder_texts = (
            "（用户未发送任何有效内容）",
            "用户发送了一条消息，但未能提取到有效文本内容。",
        )
        cfg = HandlerConfig.from_global()

        if ctx.final_text in placeholder_texts:
            # 占位文本：用启发式规则检测注入（微秒级），不额外调用 LLM
            complexity, is_injection = 0, _heuristic_injection_check(ctx.final_text)
            logger.debug(f"检测到占位文本，跳过路由 LLM 调用，启发式注入={is_injection}")

            if is_injection:
                await trigger_injection_response(
                    ctx.user_id, cfg,
                    message_handler.finish,
                    logger_msg=f"占位文本注入检测",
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
                complexity, is_injection = await ctx.route(message_handler.send)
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
                    logger_msg=f"注入检测",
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

        use_agent = cfg.enable_agent and complexity >= cfg.agent_enable_complexity
        logger.debug(f"开始生成回复 use_agent={use_agent} complexity={complexity}")
        llm_reply, agent_history_pending = await ctx.generate_reply(use_agent, complexity, message_handler.send)

        if not await ctx.audit_output(llm_reply):
            if cfg.output_audit_fail_message:
                await message_handler.finish(Message(cfg.output_audit_fail_message))
            return

        await ctx.send_reply(llm_reply, message_handler.send, current_active)

        # ⚡ 后台存储记忆 — 不阻塞用户回复
        _memory_task = asyncio.create_task(ctx.store_memories(llm_reply))
        _memory_task.add_done_callback(
            lambda t: logger.error(
                "store_memories 后台任务异常", exc_info=t.exception()
            ) if t.exception() else None
        )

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
        await message_handler.finish(Message("系统繁忙，请稍后再试"))
    except OpenAIError as e:
        logger.error(f"LLM调用失败: {e}")
        if ctx:
            await ctx.rollback()
        await message_handler.finish(Message("AI服务暂时不可用，请稍后再试"))
    except FinishedException:
        raise
    except asyncio.CancelledError:
        raise
    except Exception as e:
        logger.error(f"消息处理异常: {e}", exc_info=True)
        if ctx:
            await ctx.rollback()
        await message_handler.finish(Message("处理失败，请稍后再试"))
    finally:
        await _dec_handler()
