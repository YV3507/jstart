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
import time
from typing import Any

from cachetools import TTLCache

from base.bot_protocol import CAP_GET_MESSAGE, supports
from base.config_view_base import get_config_view
from core.config_view import ContextConfig
from utils.infra.cache_registry import register_cache_cleaner
from utils.infra.logger import logger

# ── 常量 ────────────────────────────────────────────────────────

_GET_MSG_TIMEOUT = 5.0
"""单次 bot.get_msg() 超时秒数。WebSocket 默认超时可能更长，这里主动控制快速失败。"""

_MAX_CONCURRENT_GET_MSG = 3
"""同时进行的 bot.get_msg() 最大并发数。超过此数量时排队等待，防止压垮 WebSocket。"""

_MAX_CONSECUTIVE_TIMEOUTS = 3
"""连续超时熔断阈值。超过此值后直接跳过后续消息获取，防止死亡螺旋。"""

_BREAKER_COOLDOWN = 60.0
"""熔断冷却期（秒）。熔断后经过冷却期自动恢复，避免进程内永久熔断。"""

_OVERALL_TIMEOUT = 15.0
"""extract_full_message_context 整体解析超时秒数。

与 _get_message_text_recursive 的 15s 整体保护保持一致：
大段转发会遍历每个节点调用 get_forward_msg（每次最多 _GET_MSG_TIMEOUT），
若无整体上限，N 个节点最坏可阻塞管线 N×5s。
"""


# ── 解析器内部状态 ───────────────────────────────────────────────


class _ParserState:
    """封装消息解析器的可变内部状态，替代模块级全局变量。

    将信号量、请求合并表、熔断计数器、缓存等模块级可变状态集中管理，
    便于测试隔离和并发安全控制。
    """

    def __init__(self):
        self.get_msg_semaphore = asyncio.Semaphore(_MAX_CONCURRENT_GET_MSG)
        """控制 get_msg 并发的信号量"""

        self.pending_get_msg: dict[int, asyncio.Future] = {}
        """请求合并表：message_id -> Future。相同 message_id 的并发调用共享一次实际请求。"""

        self.consecutive_timeouts = 0
        """当前连续超时计数（全局，所有调用共享）"""

        self.breaker_closed_at: float | None = None
        """熔断关闭时刻。熔断后经过冷却期自动恢复，避免进程内永久熔断。"""

        self.parsed_cache: TTLCache[tuple, str] | None = None
        """消息解析缓存，首次使用时延迟初始化"""

    def get_cache(self) -> TTLCache[tuple, str]:
        """惰性获取消息解析缓存，避免模块导入时触发全局配置加载。"""
        if self.parsed_cache is None:
            cfg = _get_cfg()
            self.parsed_cache = TTLCache[tuple, str](maxsize=cfg.parse_cache_size, ttl=cfg.parse_cache_ttl)
        return self.parsed_cache

    def clear_cache(self):
        """清理消息解析缓存，并重置熔断状态（供热重载/测试使用）。"""
        cache = self.get_cache()
        old_count = len(cache)
        cache.clear()
        self.consecutive_timeouts = 0
        self.breaker_closed_at = None
        logger.debug(f"已清理消息解析缓存，清除了 {old_count} 条记录，并重置熔断状态")


# 模块级单例，所有函数共享此状态实例
_state = _ParserState()
register_cache_cleaner(_state.clear_cache)


def _get_cfg() -> ContextConfig:
    return get_config_view(ContextConfig)


def _dedup_and_truncate(parts: list[str]) -> str:
    """对文本片段列表去重（保留顺序）并截断到最大上下文长度。

    Args:
        parts: 文本片段列表

    Returns:
        拼接并截断后的结果字符串
    """
    deduped = list(dict.fromkeys(parts))
    result = " ".join(deduped) if deduped else ""
    max_len = _get_cfg().max_context_length
    if len(result) > max_len:
        result = result[:max_len] + "…（上下文过长已截断）"
    return result


# ── 辅助函数 ─────────────────────────────────────────────────────

def _segment_dict(seg_type: str, data: dict | None = None) -> dict:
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
    # 兼容 IncomingMessage 等「带 .segments 容器」的传入形式
    if not isinstance(seg_iter, (list, tuple)) and hasattr(seg_iter, "segments"):
        seg_iter = seg_iter.segments or []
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
    return ("private", user_id, msg_id)


async def _fetch_msg_with_semaphore(bot_adapter: Any, message_id: int) -> dict:
    """受信号量控制的 get_msg 调用，带独立超时和请求合并。

    使用 _state 封装的可变状态，替代模块级全局变量。
    """
    s = _state

    # 能力门控：适配器未声明 get_msg 能力时直接返回空结果，
    # 由调用方降级为「无法获取消息内容」，避免向不支持的平台盲目发请求。
    if not supports(bot_adapter, CAP_GET_MESSAGE):
        return {}

    # 请求合并：相同 message_id 的并发调用复用同一个 Future
    if message_id in s.pending_get_msg:
        logger.debug(f"[并发控制] message_id={message_id} 已有进行中的请求，等待复用")
        return await s.pending_get_msg[message_id]

    # 熔断检查：熔断后经过冷却期自动恢复，避免进程内永久熔断
    if s.consecutive_timeouts >= _MAX_CONSECUTIVE_TIMEOUTS:
        now = time.time()
        if s.breaker_closed_at is None:
            s.breaker_closed_at = now
        if now - s.breaker_closed_at < _BREAKER_COOLDOWN:
            logger.warning(
                f"[熔断] 连续 {s.consecutive_timeouts} 次超时，跳过 message_id={message_id}"
            )
            raise asyncio.TimeoutError("get_msg 连续超时，已熔断")
        # 冷却期结束：复位熔断，允许一次试探性请求
        logger.info("[熔断] 冷却期结束，自动恢复熔断状态")
        s.consecutive_timeouts = 0
        s.breaker_closed_at = None

    future: asyncio.Future = asyncio.get_event_loop().create_future()
    s.pending_get_msg[message_id] = future

    try:
        async with s.get_msg_semaphore:
            logger.debug(
                f"[并发控制] 获取信号量成功，开始调用 get_msg message_id={message_id}"
            )
            try:
                msg_data = await asyncio.wait_for(
                    bot_adapter.call_api("get_msg", message_id=message_id),
                    timeout=_GET_MSG_TIMEOUT,
                )
                # 成功后重置连续超时计数与熔断状态
                s.consecutive_timeouts = 0
                s.breaker_closed_at = None
                future.set_result(msg_data)
                return msg_data
            except asyncio.TimeoutError:
                s.consecutive_timeouts += 1
                logger.warning(
                    f"[超时] get_msg(message_id={message_id}) 超时 "
                    f"({_GET_MSG_TIMEOUT}s)，连续超时计数={s.consecutive_timeouts}"
                )
                exc = asyncio.TimeoutError(f"get_msg timeout after {_GET_MSG_TIMEOUT}s")
                future.set_exception(exc)
                raise
            except Exception as e:
                future.set_exception(e)
                raise
    finally:
        # 清理请求合并表中的条目（只清理当前 Future 对应的，避免并发竞争）
        s.pending_get_msg.pop(message_id, None)
        # 若调用方被取消（CancelledError 为 BaseException，不会被 except Exception
        # 捕获），future 不会由 set_result/set_exception 结束；此时必须主动 resolve，
        # 否则复用了该 future 的其他等待者会永久挂起。
        if not future.done():
            future.set_exception(asyncio.TimeoutError(f"get_msg cancelled for message_id={message_id}"))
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
                    # OneBot v11 标准参数名为 id(str)；message_id 不是有效参数。
                    # 加超时保护，避免转发内容多时挂死管线。
                    raw = await asyncio.wait_for(
                        bot_adapter.call_api("get_forward_msg", id=str(forward_id)),
                        timeout=_GET_MSG_TIMEOUT,
                    )
                    raw_list = (
                        raw.get("message")
                        or raw.get("messages")
                        or raw.get("content")
                        or []
                    ) if isinstance(raw, dict) else []
                    for node in raw_list:
                        if not isinstance(node, dict):
                            continue
                        # 标准 OneBot v11 节点 content 嵌套在 data 层
                        data_field = node.get("data")
                        inner = data_field if isinstance(data_field, dict) else node
                        node_content = inner.get("content")
                        if node_content is None:
                            node_content = node.get("content")
                        if isinstance(node_content, list):
                            if depth >= max_depth:
                                node_text = "（转发消息层数过深，已省略）"
                            else:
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
    processed_ids: set | None = None,
    overall_timeout: float = 15.0,
) -> str:
    """获取消息文本（递归），带整体超时保护。

    Args:
        bot_adapter: Bot 适配器实例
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
    cache = _state.get_cache()
    if cache_key in cache:
        logger.debug(f"[递归获取] 命中缓存 message_id={message_id}")
        return cache[cache_key]

    logger.debug(f"[递归获取] 开始获取 message_id={message_id}, depth={depth}")
    try:
        # 外层受整体超时保护
        result = await asyncio.wait_for(
            _get_message_text_recursive_impl(bot_adapter, message_id, depth, max_depth, processed_ids),
            timeout=overall_timeout,
        )
        cache = _state.get_cache()
        cache[cache_key] = result
        return result
    except asyncio.TimeoutError:
        logger.error(f"[递归获取] 消息解析整体超时 (message_id={message_id}, depth={depth})")
        return "（消息解析超时）"
    except Exception as e:
        logger.error(f"[递归获取] 通过 ID 获取消息失败 (id={message_id}): {e}", exc_info=True)
        return "（获取消息内容时出错）"


def _normalize_fetched_segments(msg_data: dict, message_id: int) -> list[dict] | None:
    """把 get_msg 返回的消息统一成 dict 列表；空消息返回 None。"""
    raw_message = msg_data.get("message", [])
    if raw_message:
        if isinstance(raw_message, list):
            return [
                _segment_dict(seg.get("type", ""), seg.get("data", {}))
                if isinstance(seg, dict)
                else {
                    "type": getattr(seg, "type", ""),
                    "data": dict(getattr(seg, "data", {})),
                }
                for seg in raw_message
            ]
        return _normalize_segments([raw_message])

    raw_text = msg_data.get("raw_message")
    if raw_text:
        logger.debug("[递归获取] message 字段为空，使用 raw_message 字段")
        return [_text_segment(raw_text)]
    content = msg_data.get("content")
    if content:
        logger.debug("[递归获取] message 字段为空，使用 content 字段")
        return [_text_segment(content)]
    return None


def _extract_current_text(seg_list: list[dict], message_id: int) -> str:
    """提取当前消息文本：遇到 reply 段即丢弃其之前的文本（引用部分）。"""
    parts: list[str] = []
    for seg in seg_list:
        if seg["type"] == "reply":
            parts.clear()
        elif seg["type"] == "text":
            parts.append(seg["data"].get("text", ""))
    text = "".join(parts).strip()
    logger.debug(
        f"[递归获取] message_id={message_id} 当前消息文本: "
        f"{text[:100] if text else '(空)'}"
    )
    return text


def _find_reply_reference(
    seg_list: list[dict], msg_data: dict
) -> tuple[str | None, str]:
    """找出被引用消息的 id 与内联内容（官方 QQ Bot 平台没有 get_msg）。"""
    reply_id = None
    reply_inline = ""
    for seg in seg_list:
        if seg["type"] == "reply":
            reply_id = seg["data"].get("id")
            reply_inline = str(
                seg["data"].get("content") or seg["data"].get("text") or ""
            ).strip()
            break
    if not reply_id and "reply" in msg_data:
        reply_info = msg_data.get("reply")
        if isinstance(reply_info, dict):
            reply_id = reply_info.get("id")
        elif isinstance(reply_info, str):
            reply_id = reply_info
    return reply_id, reply_inline


async def _resolve_reply_text(
    bot_adapter: Any,
    reply_id: str | None,
    reply_inline: str,
    depth: int,
    max_depth: int,
    processed_ids: set,
    message_id: int,
) -> str:
    """内联内容优先；否则按 id 递归取回被引用消息。"""
    if reply_inline:
        logger.debug("[递归获取] 使用内联引用内容（无需 get_msg）")
        return f"（回复的消息：{reply_inline}）"
    if not reply_id:
        return ""
    logger.debug(f"[递归获取] 消息 {message_id} 中又引用了 {reply_id}，继续递归")
    try:
        reply_id_int = int(reply_id)
    except (ValueError, TypeError):
        reply_id_int = 0
    text = await _get_message_text_recursive(
        bot_adapter, reply_id_int, depth + 1, max_depth, processed_ids.copy()
    )
    if not text:
        return ""
    logger.debug(f"[递归获取] 递归获得引用内容: {text[:50]}...")
    return f"（回复的消息：{text}）"


async def _get_message_text_recursive_impl(
    bot_adapter: Any,
    message_id: int,
    depth: int,
    max_depth: int,
    processed_ids: set,
) -> str:
    """_get_message_text_recursive 的实际实现（无外层超时包装）。"""
    msg_data = await _fetch_msg_with_semaphore(bot_adapter, message_id)
    logger.debug(
        f"[递归获取] bot.get_msg 返回成功，message_id={message_id}，"
        f"字段: {list(msg_data.keys())}"
    )

    seg_list = _normalize_fetched_segments(msg_data, message_id)
    if seg_list is None:
        logger.warning(
            f"[递归获取] message_id={message_id} 返回的消息内容为空，无法解析"
        )
        return "（无法获取消息内容）"

    current_text = _extract_current_text(seg_list, message_id)

    forward_text = await _extract_text_from_message(
        seg_list, bot_adapter, depth, max_depth
    )
    if forward_text:
        logger.debug(
            f"[递归获取] message_id={message_id} 包含转发内容: "
            f"{forward_text[:100]}..."
        )

    reply_id, reply_inline = _find_reply_reference(seg_list, msg_data)
    reply_text = await _resolve_reply_text(
        bot_adapter, reply_id, reply_inline, depth, max_depth, processed_ids, message_id
    )

    parts = [p for p in (current_text, reply_text, forward_text) if p]
    result = _dedup_and_truncate(parts)
    logger.debug(
        f"[递归获取] message_id={message_id} 最终解析结果长度={len(result)}，"
        f"预览: {result[:200] if result else '(空)'}"
    )
    return result


async def extract_full_message_context(
    event: Any,
    bot_adapter: Any,
    depth: int = 0,
    max_depth: int | None = None,
) -> str:
    """从事件中提取完整上下文（当前消息 + 引用消息 + 转发消息）。

    顶层带整体超时保护：大段转发会逐节点调用 get_forward_msg，
    无整体上限时最坏可阻塞管线 N×5s，此处统一限制在 _OVERALL_TIMEOUT 内。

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
        # 返回空串而非占位符：让 get_enhanced_user_message 回退到用户原始文本，
        # 避免"（消息引用层数过深，已省略）"这类占位符整体替换用户消息
        return ""

    cache_key = _get_cache_key(event)
    cache = _state.get_cache()
    if cache_key in cache:
        logger.debug("[引用解析] 命中缓存，跳过解析")
        return cache[cache_key]

    try:
        result = await asyncio.wait_for(
            _extract_full_message_context_impl(event, bot_adapter, depth, max_depth),
            timeout=_OVERALL_TIMEOUT,
        )
    except asyncio.TimeoutError:
        logger.error("[引用解析] 整体解析超时，回退用户原始文本")
        # 返回空串而非占位符：占位符为 truthy，会被 get_enhanced_user_message
        # 当作增强结果整体替换用户原文（含当前消息自身文本），污染 LLM 输入与记忆
        result = ""
    except Exception as e:
        logger.error(f"[引用解析] 解析异常: {e}")
        result = ""
    cache = _state.get_cache()
    cache[cache_key] = result
    return result


async def _extract_full_message_context_impl(
    event: Any,
    bot_adapter: Any,
    depth: int,
    max_depth: int,
) -> str:
    """extract_full_message_context 的实际实现（无缓存/整体超时包装）。"""

    # 将事件消息段统一为 dict 列表
    event_segs = _normalize_segments(getattr(event, "message", []))

    # 提取当前消息纯文本（忽略引用部分）
    user_parts = []
    after_reply = False
    for seg in event_segs:
        if seg["type"] == "reply":
            user_parts.clear()
            after_reply = True
        elif (seg["type"] == "text" and after_reply) or (seg["type"] == "text" and not after_reply):
            user_parts.append(seg["data"].get("text", ""))
    current_text = "".join(user_parts).strip()

    # 提取引用消息内容：优先使用事件段内的内联引用内容（官方 QQ Bot 无
    # get_msg 接口，引用内容随事件下发），否则回退到原始平台事件的 reply 属性。
    reply_text = ""
    inline_reply = ""
    for seg in event_segs:
        if seg["type"] == "reply":
            data = seg.get("data") or {}
            inline_reply = str(data.get("content") or data.get("text") or "").strip()
            break
    if inline_reply:
        reply_text = f"（回复的消息：{inline_reply}）"
        logger.debug("[引用解析] 使用内联引用内容（无需 get_msg）")
    else:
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

    return _dedup_and_truncate(parts)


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
    return full_context or original_user_text


def _get_parsed_cache() -> TTLCache:
    """返回当前消息解析缓存实例（用于测试）"""
    return _state.get_cache()


__all__ = [
    "_get_parsed_cache",
    "extract_full_message_context",
    "get_enhanced_user_message",
]
