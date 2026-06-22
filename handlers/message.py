# handlers/message.py
import asyncio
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
            return

        logger.debug(f"权限检查通过 user={mask_qq(ctx.user_id)} is_group={ctx.is_group}")

        if not await ctx.check_rate_limit():
            logger.info(f"用户级限流触发 user={mask_qq(ctx.user_id)}")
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
        if ctx.final_text in placeholder_texts:
            complexity, is_injection = 0, False
            logger.debug(f"检测到占位文本，跳过注入检测")
        else:
            complexity, is_injection = await ctx.route(message_handler.send)
            if is_injection:
                await trigger_injection_response(
                    ctx.user_id, HandlerConfig.from_global(),
                    message_handler.finish,
                    logger_msg=f"注入检测",
                )
                return

        cfg = HandlerConfig.from_global()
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

        use_agent = cfg.enable_agent and complexity >= cfg.agent_enable_complexity
        logger.debug(f"开始生成回复 use_agent={use_agent} complexity={complexity}")
        llm_reply, agent_history_pending = await ctx.generate_reply(use_agent, complexity, message_handler.send)

        if not await ctx.audit_output(llm_reply):
            if cfg.output_audit_fail_message:
                await message_handler.finish(Message(cfg.output_audit_fail_message))
            return

        # ⚠ 先发送回复，再存储记忆 — 即使存储失败也不能阻塞用户回复
        await ctx.send_reply(llm_reply, message_handler.send, current_active)

        await ctx.store_memories(llm_reply)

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
