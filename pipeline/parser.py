# pipeline/parser.py
"""
消息解析模块：
- 引用/合并转发消息递归解析
- 提取完整上下文文本

设计原则：
  - 不从 nonebot 直接导入任何类型，通过 call_api 泛化 API 调用
  - event 参数接受任意平台事件（typing.Any），在调用处适配
  - bot_adapter 是 BotProtocol 适配器实例，通过 call_api 调用平台 API
  - 段数据统一使用 dict 格式：{"type": str, "data": dict}
"""

import asyncio
from typing import Any, Optional
from cachetools import TTLCache

from core.config_view import ContextConfig
from utils.infra.logger import logger
from utils.infra.cache_registry import register_cache_cleaner


# ── 并发控制 & 熔断 ──────────────────────────────────────────────

_GET_MSG_TIMEOUT = 5.0
"""单次 bot.get_msg() 超时秒数。WebSocket 默认超时可能更长，这里主动控制快速失败。"""

_MAX_CONCURRENT_GET_MSG = 3
"""同时进行的 bot.get_msg() 最大并发数。超过此数量时排队等待，防止压垮 WebSocket。"""

_get_msg_semaphore = asyncio.Semaphore(_MAX_CONCURRENT_GET_MSG)
"""控制 get_msg 并发的信号量"""

_pending_get_msg: dict[int, asyncio.Future] = {}
"""请求合并表：message_id -> Future。相同 message_id 的并发调用共享一次实际请求。"""

_MAX_CONSECUTIVE_TIMEOUTS = 3
"""连续超时熔断阈值。超过此值后直接跳过后续消息获取，防止死亡螺旋。"""

_consecutive_timeouts = 0
"""当前连续超时计数（模块级，所有调用共享）"""


def _get_cfg() -> ContextConfig:
    return ContextConfig.from_global()


_parsed_cache: TTLCache[tuple, str] | None = None
"""消息解析缓存，首次使用时通过 _get_parsed_cache() 延迟初始化"""


def _get_parsed_cache() -> TTLCache[tuple, str]:
    """惰性获取消息解析缓存，避免模块导入时触发全局配置加载。"""
    global _parsed_cache
    if _parsed_cache is None:
        cfg = _get_cfg()
        _parsed_cache = TTLCache[tuple, str](maxsize=cfg.parse_cache_size, ttl=cfg.parse_cache_ttl)
    return _parsed_cache


def _clear_parsed_cache():
    """清理消息解析缓存"""
    cache = _get_parsed_cache()
    old_count = len(cache)
    cache.clear()
    logger.debug(f"已清理消息解析缓存，清除了 {old_count} 条记录")

register_cache_cleaner(_clear_parsed_cache)


# ── 辅助函数 ─────────────────────────────────────────────────────

def _segment_dict(seg_type: str, data: Optional[dict] = None) -> dict:
    """构造一个标准化的消息段 dict。"""
    return {"type": seg_type, "data": data or {}}


def _text_segment(text: str) -> dict:
    """构造文本段 dict。"""
    return _segment_dict("text", {"text": text})


def _normalize_segments(seg_iter) -> list:
    """将任意段可迭代对象（MessageSegment 对象列表、dict 列表等）统一为 dict 列表。

    Args:
        seg_iter: 可迭代的段对象。每个元素可以是 MessageSegment（有 .type/.data 属性）
                  或 dict（有 ["type"]/["data"] 键）。

    Returns:
        dict 列表（纯数据结构，不依赖任何平台类型）
    """
    result = []
    for seg in seg_iter:
        if isinstance(seg, dict):
            result.append(seg)
        else:
            # MessageSegment 属性访问兼容
            seg_type = getattr(seg, "type", "")
            seg_data = getattr(seg, "data", {})
            result.append({"type": seg_type, "data": dict(seg_data) if seg_data else {}})
    return result


def _get_cache_key(event: Any) -> tuple:
    """生成事件缓存键（平台无关）。"""
    group_id = getattr(event, "group_id", None)
    user_id = getattr(event, "user_id", None)
    msg_id = getattr(event, "message_id", None)
    if group_id is not None:
        return ("group", group_id, msg_id)
    else:
        return ("private", user_id, msg_id)


async def _fetch_msg_with_semaphore(bot_adapter: Any, message_id: int) -> dict:
    """受信号量控制的 get_msg 调用，带独立超时和请求合并。"""
    global _consecutive_timeouts

    # 请求合并：相同 message_id 的并发调用复用同一个 Future
    if message_id in _pending_get_msg:
        logger.debug(f"[并发控制] message_id={message_id} 已有进行中的请求，等待复用")
        return await _pending_get_msg[message_id]

    # 熔断检查
    if _consecutive_timeouts >= _MAX_CONSECUTIVE_TIMEOUTS:
        logger.warning(
            f"[熔断] 连续 {_consecutive_timeouts} 次超时，跳过 message_id={message_id}"
        )
        raise TimeoutError("get_msg 连续超时，已熔断")

    future: asyncio.Future = asyncio.get_event_loop().create_future()
    _pending_get_msg[message_id] = future

    try:
        async with _get_msg_semaphore:
            logger.debug(
                f"[并发控制] 获取信号量成功，开始调用 get_msg message_id={message_id}"
            )
            try:
                msg_data = await asyncio.wait_for(
                    bot_adapter.call_api("get_msg", message_id=message_id),
                    timeout=_GET_MSG_TIMEOUT,
                )
                # 成功后重置连续超时计数
                _consecutive_timeouts = 0
                future.set_result(msg_data)
                return msg_data
            except asyncio.TimeoutError:
                _consecutive_timeouts += 1
                logger.warning(
                    f"[超时] get_msg(message_id={message_id}) 超时 "
                    f"({_GET_MSG_TIMEOUT}s)，连续超时计数={_consecutive_timeouts}"
                )
                exc = TimeoutError(f"get_msg timeout after {_GET_MSG_TIMEOUT}s")
                future.set_exception(exc)
                raise
            except Exception as e:
                future.set_exception(e)
                raise
    finally:
        # 清理请求合并表中的条目（只清理当前 Future 对应的，避免并发竞争）
        _pending_get_msg.pop(message_id, None)
        # 消费未来被其他协程 await 的 Future 异常：
        # 如果 Future 设置了异常但没有任何并发等待者通过 await 检索，
        # 事件循环会发出 "Future exception was never retrieved" 警告。
        # 此处显式检索并记录异常，消除此警告。
        if future.done() and not future.cancelled():
            exc = future.exception()
            if exc:
                logger.debug(f"已消费未检索的 Future 异常: {exc}")


async def _extract_text_from_message(
    seg_list: list, bot_adapter: Any, depth: int, max_depth: int
) -> str:
    """从段列表中提取转发内容文本。"""
    parts = []
    for seg in seg_list:
        if seg["type"] == "forward":
            forward_id = seg["data"].get("id")
            if forward_id:
                try:
                    raw = await bot_adapter.call_api("get_forward_msg", message_id=forward_id)
                    nodes = raw.get("messages", []) if isinstance(raw, dict) else raw
                    for node in nodes:
                        node_content = node.get("content") if isinstance(node, dict) else None
                        if isinstance(node_content, list):
                            node_text = await _extract_text_from_message(
                                node_content, bot_adapter, depth + 1, max_depth
                            )
                        elif isinstance(node_content, str):
                            node_text = node_content.strip()
                        elif isinstance(node_content, dict):
                            node_text = (
                                node_content.get("text")
                                or node_content.get("content")
                                or ""
                            )
                        else:
                            node_text = ""
                        if node_text:
                            parts.append(f"（转发消息：{node_text}）")
                except Exception as e:
                    logger.warning(f"获取合并转发内容失败: {e}")
                    parts.append("（获取转发消息内容失败）")
    return " ".join(parts).strip()


async def _get_message_text_recursive(
    bot_adapter: Any,
    message_id: int,
    depth: int,
    max_depth: int,
    processed_ids: Optional[set] = None,
    overall_timeout: float = 15.0,
) -> str:
    """获取消息文本（递归），带整体超时保护。

    Args:
        bot: Bot 实例
        message_id: 消息 ID
        depth: 当前递归深度
        max_depth: 最大递归深度
        processed_ids: 已处理的消息 ID 集合
        overall_timeout: 整条递归链的总超时秒数
    """
    if depth > max_depth:
        logger.debug(f"[递归获取] 达到最大深度 {max_depth}，停止递归")
        return "（消息引用层数过深，已省略）"

    if processed_ids is None:
        processed_ids = set()
    if message_id in processed_ids:
        logger.debug(f"[递归获取] message_id={message_id} 已处理过，跳过")
        return ""
    processed_ids.add(message_id)

    cache_key = ("msg", message_id)
    _cache = _get_parsed_cache()
    if cache_key in _cache:
        logger.debug(f"[递归获取] 命中缓存 message_id={message_id}")
        return _cache[cache_key]

    logger.debug(f"[递归获取] 开始获取 message_id={message_id}, depth={depth}")
    try:
        # 外层受整体超时保护
        result = await asyncio.wait_for(
            _get_message_text_recursive_impl(bot_adapter, message_id, depth, max_depth, processed_ids),
            timeout=overall_timeout,
        )
        _cache[cache_key] = result
        return result
    except asyncio.TimeoutError:
        logger.error(f"[递归获取] 消息解析整体超时 (message_id={message_id}, depth={depth})")
        return "（消息解析超时）"
    except Exception as e:
        logger.error(f"[递归获取] 通过 ID 获取消息失败 (id={message_id}): {e}", exc_info=True)
        return "（获取消息内容时出错）"


async def _get_message_text_recursive_impl(
    bot_adapter: Any,
    message_id: int,
    depth: int,
    max_depth: int,
    processed_ids: set,
) -> str:
    """_get_message_text_recursive 的实际实现（无外层超时包装）。"""
    msg_data = await _fetch_msg_with_semaphore(bot_adapter, message_id)
    logger.debug(f"[递归获取] bot.get_msg 返回成功，message_id={message_id}，字段: {list(msg_data.keys())}")

    # 将原始消息段统一为 dict 列表
    raw_message = msg_data.get("message", [])
    seg_list: list = []

    if raw_message:
        if isinstance(raw_message, list):
            # array 格式：get_msg 返回 dict 列表
            seg_list = [_segment_dict(seg.get("type", ""), seg.get("data", {}))
                        if isinstance(seg, dict)
                        else {"type": getattr(seg, "type", ""), "data": dict(getattr(seg, "data", {}))}
                        for seg in raw_message]
        else:
            # 兼容非列表格式
            seg_list = _normalize_segments([raw_message])
    else:
        raw_text = msg_data.get("raw_message")
        if raw_text:
            logger.debug(f"[递归获取] message 字段为空，使用 raw_message 字段")
            seg_list = [_text_segment(raw_text)]
        else:
            content = msg_data.get("content")
            if content:
                logger.debug(f"[递归获取] message 字段为空，使用 content 字段")
                seg_list = [_text_segment(content)]
            else:
                logger.warning(f"[递归获取] message_id={message_id} 返回的消息内容为空，无法解析")
                return "（无法获取消息内容）"

    # 提取当前消息文本（忽略引用部分）
    current_parts = []
    after_reply = False
    for seg in seg_list:
        if seg["type"] == "reply":
            current_parts.clear()
            after_reply = True
        elif seg["type"] == "text" and after_reply:
            current_parts.append(seg["data"].get("text", ""))
            break
        elif seg["type"] == "text" and not after_reply:
            current_parts.append(seg["data"].get("text", ""))
    current_text = "".join(current_parts).strip()
    logger.debug(f"[递归获取] message_id={message_id} 当前消息文本: {current_text[:100] if current_text else '(空)'}")

    # 提取转发内容
    forward_text = await _extract_text_from_message(
        seg_list, bot_adapter, depth, max_depth
    )
    if forward_text:
        logger.debug(f"[递归获取] message_id={message_id} 包含转发内容: {forward_text[:100]}...")

    # 递归获取引用消息内容
    reply_text = ""
    reply_id = None
    for seg in seg_list:
        if seg["type"] == "reply":
            reply_id = seg["data"].get("id")
            break
    if not reply_id and "reply" in msg_data:
        reply_info = msg_data.get("reply")
        if isinstance(reply_info, dict):
            reply_id = reply_info.get("id")
        elif isinstance(reply_info, str):
            reply_id = reply_info

    if reply_id:
        logger.debug(f"[递归获取] 消息 {message_id} 中又引用了 {reply_id}，继续递归")
        try:
            reply_id_int = int(reply_id)
        except (ValueError, TypeError):
            reply_id_int = 0
        reply_text = await _get_message_text_recursive(
            bot_adapter, reply_id_int, depth + 1, max_depth, processed_ids.copy()
        )
        if reply_text:
            reply_text = f"（回复的消息：{reply_text}）"
            logger.debug(f"[递归获取] 递归获得引用内容: {reply_text[:50]}...")

    # 拼接结果
    parts = []
    if current_text:
        parts.append(current_text)
    if reply_text:
        parts.append(reply_text)
    if forward_text:
        parts.append(forward_text)

    deduped = list(dict.fromkeys(parts))
    result = " ".join(deduped) if deduped else ""

    max_len = _get_cfg().max_context_length
    if len(result) > max_len:
        result = result[:max_len] + "…（上下文过长已截断）"

    logger.debug(f"[递归获取] message_id={message_id} 最终解析结果长度={len(result)}，预览: {result[:200] if result else '(空)'}")
    return result


async def extract_full_message_context(
    event: Any,
    bot_adapter: Any,
    depth: int = 0,
    max_depth: Optional[int] = None,
) -> str:
    """从事件中提取完整上下文（当前消息 + 引用消息 + 转发消息）。

    Args:
        event: 原始平台事件对象
        bot_adapter: BotProtocol 适配器实例（通过 call_api 调用平台 API）
        depth: 当前递归深度
        max_depth: 最大递归深度
    """
    if max_depth is None:
        max_depth = _get_cfg().reply_max_depth
    assert max_depth is not None
    if depth > max_depth:
        return "（消息引用层数过深，已省略）"

    cache_key = _get_cache_key(event)
    _cache = _get_parsed_cache()
    if cache_key in _cache:
        logger.debug(f"[引用解析] 命中缓存，跳过解析")
        return _cache[cache_key]

    # 将事件消息段统一为 dict 列表
    event_segs = _normalize_segments(getattr(event, "message", []))

    # 提取当前消息纯文本（忽略引用部分）
    user_parts = []
    after_reply = False
    for seg in event_segs:
        if seg["type"] == "reply":
            user_parts.clear()
            after_reply = True
        elif seg["type"] == "text" and after_reply:
            user_parts.append(seg["data"].get("text", ""))
            break
        elif seg["type"] == "text" and not after_reply:
            user_parts.append(seg["data"].get("text", ""))
    current_text = "".join(user_parts).strip()

    # 提取引用消息内容
    reply_text = ""
    event_reply = getattr(event, "reply", None)
    if event_reply is not None:
        reply_msg_id = getattr(event_reply, "message_id", None)
        if reply_msg_id is not None:
            logger.debug(f"[引用解析] 检测到引用消息，reply_msg_id={reply_msg_id}")
            msg_id = getattr(event, "message_id", 0)
            processed = {msg_id}
            reply_text = await _get_message_text_recursive(
                bot_adapter, reply_msg_id, depth + 1, max_depth, processed
            )
            if reply_text:
                reply_text = f"（回复的消息：{reply_text}）"

    # 提取转发内容
    forward_text = await _extract_text_from_message(
        event_segs, bot_adapter, depth, max_depth
    )

    # 拼接
    parts = []
    if current_text:
        parts.append(current_text)
    if reply_text:
        parts.append(reply_text)
    if forward_text:
        parts.append(forward_text)

    deduped = list(dict.fromkeys(parts))
    result = " ".join(deduped) if deduped else ""

    max_len = _get_cfg().max_context_length
    if len(result) > max_len:
        result = result[:max_len] + "…（上下文过长已截断）"

    _get_parsed_cache()[cache_key] = result
    return result


async def get_enhanced_user_message(
    event: Any,
    bot_adapter: Any,
    original_user_text: str,
) -> str:
    """获取增强后的用户消息（若启用解析则包含引用/转发内容）。

    Args:
        event: 原始平台事件对象
        bot_adapter: BotProtocol 适配器实例
        original_user_text: 原始用户文本
    """
    cfg = _get_cfg()
    if not (cfg.enable_reply_context or cfg.enable_forward_context):
        return original_user_text
    full_context = await extract_full_message_context(event, bot_adapter)
    return full_context if full_context else original_user_text


__all__ = [
    "extract_full_message_context",
    "get_enhanced_user_message",
]
