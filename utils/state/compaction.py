"""
上下文压缩追踪 — Agent 压缩操作的历史记录与 backoff 计数

职责：
  记录每次 Agent 上下文压缩操作的历史，支持 backoff 机制防止过度压缩。
  增强的 Compact Guard 状态机提供紧急处理能力。

用法：
    from utils.state.compaction import record, get_latest, get_backoff_count, reset_backoff, reset
    from utils.state.compaction import get_state, set_state, record_emergency, get_emergency_count
    from utils.state.compaction import CompactState, compact_emergency
"""

import asyncio
import threading
import time
from dataclasses import dataclass
from enum import Enum

from utils.infra.logger import logger

# ── 常量 ──────────────────────────────────────────────────────────

COMPACTION_BACKOFF_LIMIT = 3
"""连续压缩失败阈值。当连续压缩次数达到该值后进入 BACKING_OFF 状态。"""

COMPACTION_BACKOFF_COOLDOWN = 60.0
"""backoff 冷却期（秒）。达到上限后等待冷却期结束，才允许一次探测性压缩，
避免摘要 LLM 短暂故障导致压缩被永久禁用（探测成功后会由 reset_backoff 清零）。"""


# ── 数据类型 ──────────────────────────────────────────────────────


class CompactState(Enum):
    """压缩状态机状态"""
    NORMAL = "normal"                # 正常运行
    BACKING_OFF = "backing_off"      # 连续失败，backoff 中
    EMERGENCY = "emergency"          # 紧急模式：compact 后仍超标


@dataclass
class CompactionHistoryEntry:
    """单次压缩操作的历史记录"""
    timestamp_ms: int = 0
    kind: str = "session_compress"
    tokens_before: int = 0
    tokens_after: int = 0
    token_saved: int = 0
    item_count: int = 0


# ── 模块级状态 ──────────────────────────────────────────────────

_history: list[CompactionHistoryEntry] = []
_backoff_count: int = 0
_backoff_until: float = 0.0
_lock: asyncio.Lock = asyncio.Lock()

# Compact Guard 状态机
_state: CompactState = CompactState.NORMAL
_thread_lock: threading.Lock = threading.Lock()
_emergency_count: int = 0


# ── 核心接口（向后兼容） ──────────────────────────────────────────


def record(entry: CompactionHistoryEntry) -> None:
    """记录一次压缩操作。

    向后兼容：保持原有计数逻辑不变。
    增强：当连续记录达到 COMPACTION_BACKOFF_LIMIT 时触发状态转换。
    """
    _history.append(entry)
    if len(_history) > 100:
        _history[:] = _history[-100:]
    global _backoff_count
    _backoff_count += 1

    # 状态机转换：根据累计 backoff 计数判断
    with _thread_lock:
        global _state
        if _state == CompactState.NORMAL and _backoff_count >= COMPACTION_BACKOFF_LIMIT:
            logger.warning(
                f"Compact状态: NORMAL → BACKING_OFF "
                f"(backoff_count={_backoff_count}/{COMPACTION_BACKOFF_LIMIT})"
            )
            _state = CompactState.BACKING_OFF
        elif _state == CompactState.BACKING_OFF and _backoff_count >= COMPACTION_BACKOFF_LIMIT:
            logger.warning(
                f"Compact状态: BACKING_OFF → EMERGENCY "
                f"(backoff_count={_backoff_count}/{COMPACTION_BACKOFF_LIMIT})"
            )
            _state = CompactState.EMERGENCY


def record_failure(reason: str = "", limit: int = COMPACTION_BACKOFF_LIMIT) -> None:
    """记录一次压缩失败，递增 backoff 计数。

    与 record() 的"压缩成功"计数不同：压缩失败（LLM 异常 / 摘要为空）时
    调用本函数累计连续失败次数，达到 limit 后 is_backing_off() 返回 True，
    _execute_compaction 会跳过压缩，避免摘要 LLM 持续故障时每轮都空耗一次
    LLM 调用。压缩成功后由 reset_backoff() 清零。

    Args:
        reason: 失败原因（用于日志）
        limit: 触发 backoff 的连续失败阈值，必须与 is_backing_off 使用
            同一来源（调用方传入配置值）。此前用模块常量 3 刷新冷却期，
            与配置限脱钩：配置 limit<3 时冷却永不触发、limit>3 时冷却
            提前失效。

    不追加压缩历史（失败不产生有效压缩结果），仅影响 backoff 计数与状态机。
    """
    global _backoff_count, _backoff_until
    _backoff_count += 1
    # 达到上限时刷新冷却截止时间：冷却期内跳过压缩，
    # 冷却期结束后 is_backing_off() 返回 False，允许一次探测性压缩。
    if _backoff_count >= limit:
        _backoff_until = time.time() + COMPACTION_BACKOFF_COOLDOWN
    with _thread_lock:
        global _state
        if _state == CompactState.NORMAL and _backoff_count >= limit:
            logger.warning(
                f"Compact状态: NORMAL → BACKING_OFF "
                f"(backoff_count={_backoff_count}/{limit}, 连续压缩失败: {reason or '未知'})"
            )
            _state = CompactState.BACKING_OFF
        elif _state == CompactState.BACKING_OFF and _backoff_count >= limit:
            logger.warning(
                f"Compact状态: BACKING_OFF → EMERGENCY "
                f"(backoff_count={_backoff_count}/{limit}, 连续压缩失败: {reason or '未知'})"
            )
            _state = CompactState.EMERGENCY


def is_backing_off(limit: int = COMPACTION_BACKOFF_LIMIT) -> bool:
    """backoff 保护是否生效：连续失败计数达到 limit 且仍在冷却期内。

    冷却期结束后返回 False，允许一次探测性压缩；探测成功后由
    reset_backoff() 清零计数，探测失败则 record_failure 刷新冷却期。
    未达到 limit 或从未记录失败时返回 False。
    """
    with _thread_lock:
        if _backoff_count < limit:
            return False
        return time.time() < _backoff_until


def reset_backoff() -> None:
    """重置 backoff 计数，并将状态机恢复为 NORMAL。

    压缩成功路径调用：压缩成功后不仅清零连续失败计数，
    还应退出 BACKING_OFF/EMERGENCY 状态，否则状态机一旦进入
    非 NORMAL 状态就永久卡死（EMERGENCY 无出口）。
    """
    global _backoff_count, _backoff_until
    _backoff_count = 0
    _backoff_until = 0.0
    with _thread_lock:
        global _state
        if _state != CompactState.NORMAL:
            logger.warning(
                f"Compact状态: {_state.value} → NORMAL (via reset_backoff)"
            )
            _state = CompactState.NORMAL


def get_backoff_count() -> int:
    """获取当前 backoff 计数。"""
    return _backoff_count


def get_latest() -> CompactionHistoryEntry | None:
    """获取最近一次压缩记录。"""
    if _history:
        return _history[-1]
    return None


def get_history() -> list[CompactionHistoryEntry]:
    """获取全部压缩历史（只读）。"""
    return _history


def reset() -> int:
    """重置全部压缩追踪状态。返回清除前的记录数。

    增强：同时将状态机重置为 NORMAL。
    """
    global _backoff_count, _state, _emergency_count, _backoff_until
    count = len(_history)
    _history.clear()
    _backoff_count = 0
    _backoff_until = 0.0
    with _thread_lock:
        if _state != CompactState.NORMAL:
            logger.warning(
                f"Compact状态: {_state.value} → NORMAL (via reset)"
            )
        _state = CompactState.NORMAL
        _emergency_count = 0
    return count


def get_lock() -> asyncio.Lock:
    """获取压缩历史访问锁（模块级单例）。"""
    return _lock


# ── Compact Guard 状态管理 ──────────────────────────────────────


def get_state() -> CompactState:
    """获取当前压缩状态。"""
    with _thread_lock:
        return _state


def set_state(state: CompactState) -> None:
    """设置压缩状态。记录状态变更日志。"""
    with _thread_lock:
        global _state
        old_state = _state
        if old_state != state:
            _state = state
            # 状态转换日志：error → warning 降级，减少误报
            if state == CompactState.EMERGENCY:
                logger.warning(
                    f"Compact状态: {old_state.value} → {state.value}"
                )
            else:
                logger.warning(
                    f"Compact状态: {old_state.value} → {state.value}"
                )


def record_emergency() -> None:
    """记录一次紧急事件。连续两次触发紧急处理。"""
    with _thread_lock:
        global _emergency_count
        _emergency_count += 1


def get_emergency_count() -> int:
    """获取连续紧急事件计数。"""
    with _thread_lock:
        return _emergency_count


# ── 紧急处理 ──────────────────────────────────────────────────────


def compact_emergency(messages, max_window_chars: int):
    """紧急处理：从最大的 tool result 开始批量 offload。

    触发条件：第二次连续 compact 后仍超标。
    该函数是同步的（纯数据处理，无 IO）。

    Args:
        messages: 消息列表
        max_window_chars: 最大窗口字符数

    Returns:
        处理后的消息列表
    """
    if not messages or max_window_chars <= 0:
        return messages

    # 计算当前总内联字符数
    total_chars = sum(len(str(m.get("content", ""))) for m in messages)
    if total_chars <= max_window_chars:
        return messages

    # 收集所有 tool result 消息（role="tool"），按内容大小降序排列
    tool_results = []
    for i, msg in enumerate(messages):
        if msg.get("role") == "tool":
            content = msg.get("content", "")
            if content:  # 跳过空内容
                tool_results.append((i, len(str(content)), content))

    if not tool_results:
        logger.warning("compact_emergency: 无 tool result 可 offload")
        return messages

    # 按大小降序排序
    tool_results.sort(key=lambda x: x[1], reverse=True)

    placeholder = "[compact_emergency: offloaded]"
    offloaded_count = 0

    for idx, size, _ in tool_results:
        if total_chars <= max_window_chars:
            break
        # 替换 content 为占位符
        messages[idx] = {**messages[idx], "content": placeholder}
        total_chars = total_chars - size + len(placeholder)
        offloaded_count += 1

    # 记录紧急事件并转换状态
    record_emergency()
    set_state(CompactState.EMERGENCY)

    logger.warning(
        f"compact_emergency: offloaded {offloaded_count}/{len(tool_results)} "
        f"tool results, remaining {total_chars} chars "
        f"(limit={max_window_chars})"
    )

    return messages
