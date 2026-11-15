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
from core.peer_activity import record_inbound_peer
from pipeline import MessageContext
from pipeline.message_aggregator import MessageAggregator
from pipeline.runner import run_message_pipeline
from utils.infra.cache_registry import register_cache_cleaner
from utils.infra.errors import RateLimitExceeded
from utils.infra.logger import logger
from utils.state import message_dedup as _message_dedup
from utils.text.text_utils import mask_qq

_processed_message_ids: TTLCache | None = None
"""已处理消息 ID 缓存，首次使用时通过 _get_processed_message_ids() 延迟初始化"""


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


async def _merge_enhanced_message(ctx: MessageContext) -> None:
    """聚集完成后等待引用/转发解析，将引用上下文合并到聚合文本中。

    作为 run_message_pipeline 的 after_initialize 回调注入：
    initialize() 已启动引用/转发解析后台任务，此处等待其完成，
    并把解析出的额外上下文合并进聚合文本。
    """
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


async def _rollback_pipeline(ctx: MessageContext | None) -> None:
    """异常路径统一回滚管线事务状态（记忆/上下文延迟提交等）。"""
    if ctx is not None:
        await ctx.rollback()


def _cancel_aggregation(ctx: MessageContext | None, aggregation_host: bool) -> None:
    """取消消息聚集缓冲区（防孤儿化），仅 host handler 持有清理权。

    所有正常/异常退出路径统一经 finally 调用，避免在多个 except 分支重复：
    包括 CancelledError（BaseException 不经过 except Exception，直接传播到 finally）。
    cancel() 幂等（含归属校验），重复调用安全。
    """
    if ctx is None or not aggregation_host:
        return
    if not MessageContextConfig.from_global().enable_message_aggregation:
        return
    _get_message_aggregator().cancel(str(ctx.user_id), ctx.conversation_id)


@message_handler.handle()
async def handle_message(event: MessageEvent, bot: Bot):
    """NoneBot 消息事件入口：编排消息处理管线。

    处理流程：
      1. 消息 ID 去重（TTLCache），重复消息直接跳过
      2. 命令过滤：以 command_start 前缀开头的消息不进入管线
      3. 协议前置转换：OneBot 原生事件 → 协议无关 MessageEvent + BotProtocol
      4. 消息语义聚集（P1）：开启时 host handler 等待超时聚集
      5. 调用 run_message_pipeline() 执行 12 步管线
      6. 异常处理：限流/LLM 失败/未知异常统一回滚管线事务并回复提示
      7. finally 兜底：清理聚集缓冲区（仅 host）并递减并发计数
    """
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
        # 记录来源（权限过滤之前），供 WebUI 白名单/管理员选择器使用
        record_inbound_peer(base_event)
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

        await run_message_pipeline(
            ctx,
            send_func=message_handler.send,
            finish_func=message_handler.finish,
            log_prefix="OneBot",
            enable_security_scan=HandlerConfig.from_global().enable_context_security_scan,
            current_active=current_active,
            after_initialize=(
                _merge_enhanced_message
                if MessageContextConfig.from_global().enable_message_aggregation
                else None
            ),
        )

    except RateLimitExceeded as e:
        logger.warning(f"限流: {e}")
        await _rollback_pipeline(ctx)
        await message_handler.finish(Message("系统繁忙，请稍后再试"))
    except OpenAIError as e:
        logger.error(f"LLM调用失败: {e}")
        await _rollback_pipeline(ctx)
        await message_handler.finish(Message("AI服务暂时不可用，请稍后再试"))
    except FinishedException:
        raise
    except Exception as e:
        logger.error(f"消息处理异常: {e}", exc_info=True)
        await _rollback_pipeline(ctx)
        await message_handler.finish(Message("处理失败，请稍后再试"))
    finally:
        # 兜底清理：确保消息聚集缓冲区不在 _buffers 中残留
        # 仅 host handler 清理，非 host handler 提前 return 时不得触碰缓冲区
        _cancel_aggregation(ctx, aggregation_host)
        await _dec_handler()
