# utils/throttle/throttle.py
"""
限流与重试模块：
- 用户级限流（基于内存滑动窗口）
- 全局 API 限流（基于内存滑动窗口）
- 通用重试装饰器（基于 tenacity）
- 智能重试：对确定性错误（审核失败、权限等）不重试
- 自定义异常
"""

import asyncio
import logging
import time
from collections import defaultdict, deque

import httpx
from tenacity import (
    before_sleep_log,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from core.config_view import NetworkConfig
from utils.infra.errors import (
    BaiduAuditFailureError,
    BaiduImageInvalidError,
    BaiduParamError,
    BaiduPermissionError,
    NonRetryableError,
)
from utils.infra.logger import logger


def _get_cfg() -> NetworkConfig:
    return NetworkConfig.from_global()


from utils.infra.cache_registry import register_cache_cleaner

# ==================== 全局 API 限流（模块级状态） ====================

_global_requests: deque = deque()
_global_lock: asyncio.Lock = asyncio.Lock()
_user_limits: defaultdict = defaultdict(deque)
_user_locks: defaultdict = defaultdict(asyncio.Lock)

# 用户级限流状态条目的软上限，超过后触发失效记录清扫，防止无界增长
_MAX_RATELIMIT_USERS = 10000


def _sweep_stale_user_records(now: float, window: float) -> None:
    """移除所有记录均已过期的用户条目，并顺带清理空闲的锁。

    仅在单线程 asyncio 事件循环中调用（限流临界区无 await，天然原子），
    不会与其他用户持有的锁冲突。
    """
    for uid, q in list(_user_limits.items()):
        if not q or q[-1] < now - window:
            del _user_limits[uid]
            lock = _user_locks.get(uid)
            if lock is not None and not lock.locked():
                _user_locks.pop(uid, None)


def _maybe_sweep_user_records(user_id: int, now: float, window: float) -> None:
    """新用户首次触达且注册表过大时，清扫一次失效记录，防止无界增长。"""
    if user_id not in _user_limits and len(_user_limits) >= _MAX_RATELIMIT_USERS:
        _sweep_stale_user_records(now, window)


async def check_global_rate_limit() -> bool:
    cfg = _get_cfg()
    if not cfg.global_ratelimit_enable:
        return True
    async with _global_lock:
        now = time.time()
        while _global_requests and _global_requests[0] < now - cfg.global_ratelimit_window:
            _global_requests.popleft()
        if len(_global_requests) >= cfg.global_ratelimit_requests:
            return False
        _global_requests.append(now)
        return True


def _clear_global_requests():
    """清理全局 API 限流计数器（线程安全：写操作由 GIL 保护，asyncio 下无竞争）。"""
    old_count = len(_global_requests)
    _global_requests.clear()
    logger.debug(f"已清理全局 API 限流计数器，清除了 {old_count} 条记录")


# 注册清理函数
register_cache_cleaner(_clear_global_requests)


# ==================== 用户级限流 ====================


async def is_rate_limited(user_id: int) -> bool:
    cfg = _get_cfg()
    if not cfg.enable_ratelimit:
        return False
    if cfg.admin_ratelimit_exemption and user_id in cfg.admin_ids:
        return False
    async with _user_locks[user_id]:
        now = time.time()
        window = cfg.ratelimit_window
        max_req = cfg.ratelimit_max_requests
        _maybe_sweep_user_records(user_id, now, window)
        q = _user_limits[user_id]
        while q and q[0] < now - window:
            q.popleft()
        if len(q) >= max_req:
            return True
        q.append(now)
        return False


async def wait_for_capacity(user_id: int) -> None:
    """
    等待直到用户有可用配额（阻塞式，不拒绝消息）。

    与 is_rate_limited() 不同，此函数在配额不足时会 async sleep 等待，
    直到滑动窗口内释放出配额，然后记录时间戳并返回。
    实现"延迟发送"而非"吞消息"。

    Args:
        user_id: 用户 ID
    """
    cfg = _get_cfg()
    if not cfg.enable_ratelimit:
        return
    if cfg.admin_ratelimit_exemption and user_id in cfg.admin_ids:
        return

    while True:
        async with _user_locks[user_id]:
            now = time.time()
            window = cfg.ratelimit_window
            max_req = cfg.ratelimit_max_requests
            _maybe_sweep_user_records(user_id, now, window)
            q = _user_limits[user_id]
            while q and q[0] < now - window:
                q.popleft()
            if len(q) < max_req:
                q.append(now)
                return
            # 计算最旧的记录还需多久过期
            wait = q[0] + window - now

        # 在锁外 sleep，不阻塞其他协程处理该用户的配额检查
        await asyncio.sleep(max(wait, 0.1))


def _clear_user_limits():
    """清理用户级限流计数器"""
    old_users = len(_user_limits)
    _user_limits.clear()
    _user_locks.clear()
    logger.debug(f"已清理用户级限流计数器，清除了 {old_users} 个用户的记录")


register_cache_cleaner(_clear_user_limits)


# ==================== 全局消息发送限流 ====================

_send_requests: deque = deque()
_send_lock: asyncio.Lock = asyncio.Lock()

# 默认限流：每 10 秒最多 1 条（6 条/分钟）
# 防止触发 QQ 服务端频率限制 (retcode=1200, result=-13100)
# QQ NT 架构的限流通常在 5~10 条/分钟，取 6 条/分钟为保守值
SEND_RATE_WINDOW = 10.0
SEND_RATE_MAX = 1


async def wait_for_send_capacity() -> None:
    """
    等待直到有消息发送配额可用（阻塞式）。

    全局发送限流，确保向 QQ/OneBot 服务端的发送速率不超过其频率限制。
    在每次 bot_adapter.send_message() 前调用，防止 retcode=1200。

    使用滑动窗口算法：
    - 窗口内已有 SEND_RATE_MAX 条记录 → 等待最旧记录过期
    - 窗口内不足 SEND_RATE_MAX 条 → 立即返回
    """
    while True:
        async with _send_lock:
            now = time.time()
            while _send_requests and _send_requests[0] < now - SEND_RATE_WINDOW:
                _send_requests.popleft()
            if len(_send_requests) < SEND_RATE_MAX:
                _send_requests.append(now)
                return
            wait = _send_requests[0] + SEND_RATE_WINDOW - now
        await asyncio.sleep(max(wait, 0.1))


def _clear_send_requests():
    """清理全局发送限流计数器"""
    old_count = len(_send_requests)
    _send_requests.clear()
    logger.debug(f"已清理全局发送限流计数器，清除了 {old_count} 条记录")


register_cache_cleaner(_clear_send_requests)


# ==================== 限流状态访问函数（供测试/外部使用） ====================


def get_global_requests() -> deque:
    return _global_requests


def get_user_limits() -> defaultdict:
    return _user_limits


def get_user_locks() -> defaultdict:
    return _user_locks


def get_global_lock() -> asyncio.Lock:
    return _global_lock


def set_global_requests(value: deque) -> None:
    """替换全局请求窗口（供全局状态域 setter 委托，保持模块级状态一致）。"""
    global _global_requests
    _global_requests = value


def set_user_limits(value: defaultdict) -> None:
    """替换用户限流表（供全局状态域 setter 委托，保持模块级状态一致）。"""
    global _user_limits
    _user_limits = value


def set_user_locks(value: defaultdict) -> None:
    """替换用户限流锁表（供全局状态域 setter 委托，保持模块级状态一致）。"""
    global _user_locks
    _user_locks = value


# ==================== 重试条件定义 ====================
RETRYABLE_EXCEPTIONS = (
    httpx.TimeoutException,
    httpx.ConnectError,
    httpx.ReadTimeout,
    httpx.WriteTimeout,
    httpx.PoolTimeout,
    asyncio.TimeoutError,
    ConnectionError,
    TimeoutError,
)

NON_RETRYABLE_EXCEPTIONS = (
    NonRetryableError,
    BaiduAuditFailureError,
    BaiduImageInvalidError,
    BaiduPermissionError,
    BaiduParamError,
)


def _retry_if_http_5xx(exception):
    if isinstance(exception, httpx.HTTPStatusError):
        return 500 <= exception.response.status_code < 600
    # openai SDK 的 5xx 异常（InternalServerError/BadGatewayError 等）继承
    # openai.APIStatusError，并非 httpx.HTTPStatusError 实例；
    # 通过其 status_code 属性识别，否则 LLM 5xx 实际只重试一次就放弃，
    # 指数退避重试形同虚设。
    status_code = getattr(exception, "status_code", None)
    if isinstance(status_code, int):
        return 500 <= status_code < 600
    return False


def _retry_if_allowed(exception):
    if isinstance(exception, NON_RETRYABLE_EXCEPTIONS):
        return False
    if isinstance(exception, RETRYABLE_EXCEPTIONS):
        return True
    if _retry_if_http_5xx(exception):
        return True
    return False


def _make_retry(retry_condition):
    return retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
        retry=retry_condition,
        # 使用明确的 WARNING 级别：logger.level 是 NOTSET(0)，
        # 低于有效级别导致 before_sleep 日志永不输出
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True
    )

common_retry = _make_retry(retry_if_exception_type(RETRYABLE_EXCEPTIONS))
common_retry_with_5xx = _make_retry(_retry_if_allowed)
