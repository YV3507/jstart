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

from base.config_view_base import get_config_view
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
    return get_config_view(NetworkConfig)


from utils.infra.cache_registry import register_cache_cleaner
from utils.throttle.sliding_window import SlidingWindowRateLimiter

# ==================== 限流器实例（统一滑动窗口实现） ====================

# 默认发送限流：每 10 秒最多 1 条（6 条/分钟）
# 防止触发 QQ 服务端频率限制 (retcode=1200, result=-13100)
# QQ NT 架构的限流通常在 5~10 条/分钟，取 6 条/分钟为保守值
SEND_RATE_WINDOW = 10.0
SEND_RATE_MAX = 1

# 全局 API 限流：窗口/配额来自运行时配置（每次调用动态传入）
_global_limiter = SlidingWindowRateLimiter()
# 消息发送限流：固定窗口（SEND_RATE_WINDOW / SEND_RATE_MAX）
_send_limiter = SlidingWindowRateLimiter(SEND_RATE_MAX, SEND_RATE_WINDOW)
# 用户级限流：per-user 实例，窗口/配额来自运行时配置
_user_limiters: defaultdict = defaultdict(SlidingWindowRateLimiter)

# 用户级限流状态条目的软上限，超过后触发失效记录清扫，防止无界增长
_MAX_RATELIMIT_USERS = 10000


def _sweep_stale_user_records(now: float, window: float) -> None:
    """移除所有记录均已过期的用户条目。

    仅在单线程 asyncio 事件循环中调用，不与其他协程持有的限流锁冲突。
    """
    for uid, limiter in list(_user_limiters.items()):
        if not limiter.records or limiter.records[-1] < now - window:
            del _user_limiters[uid]


def _maybe_sweep_user_records(user_id: int, now: float, window: float) -> None:
    """新用户首次触达且注册表过大时，清扫一次失效记录，防止无界增长。"""
    if user_id not in _user_limiters and len(_user_limiters) >= _MAX_RATELIMIT_USERS:
        _sweep_stale_user_records(now, window)


async def check_global_rate_limit() -> bool:
    """全局 API 限流检查：窗口/配额取自运行时配置，超限返回 False。"""
    cfg = _get_cfg()
    if not cfg.global_ratelimit_enable:
        return True
    return await _global_limiter.acquire(
        window_seconds=cfg.global_ratelimit_window,
        max_requests=cfg.global_ratelimit_requests,
    )


def _clear_global_requests():
    """清理全局 API 限流计数器（线程安全：写操作由 GIL 保护，asyncio 下无竞争）。"""
    old_count = _global_limiter.size()
    _global_limiter.clear()
    logger.debug(f"已清理全局 API 限流计数器，清除了 {old_count} 条记录")


register_cache_cleaner(_clear_global_requests)


# ==================== 用户级限流 ====================


def _is_admin_user(user_id: int | str) -> bool:
    """判断用户是否在管理员名单中（两侧规范化为命名空间 ID 后比较）。"""
    from base.identity import normalize_user_id

    cfg = _get_cfg()
    normalized = normalize_user_id(user_id)
    return any(normalize_user_id(item) == normalized for item in cfg.admin_ids)


async def is_rate_limited(user_id: int) -> bool:
    """用户级限流检查：超限返回 True；未启用/管理员豁免时返回 False。

    Args:
        user_id: 用户 ID
    """
    cfg = _get_cfg()
    if not cfg.enable_ratelimit:
        return False
    if cfg.admin_ratelimit_exemption and _is_admin_user(user_id):
        return False
    _maybe_sweep_user_records(user_id, time.time(), cfg.ratelimit_window)
    limiter = _user_limiters[user_id]
    allowed = await limiter.acquire(
        window_seconds=cfg.ratelimit_window,
        max_requests=cfg.ratelimit_max_requests,
    )
    return not allowed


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
    if cfg.admin_ratelimit_exemption and _is_admin_user(user_id):
        return
    await _user_limiters[user_id].wait_acquire(
        window_seconds=cfg.ratelimit_window,
        max_requests=cfg.ratelimit_max_requests,
    )


def _clear_user_limits():
    """清理用户级限流计数器"""
    old_users = len(_user_limiters)
    _user_limiters.clear()
    logger.debug(f"已清理用户级限流计数器，清除了 {old_users} 个用户的记录")


register_cache_cleaner(_clear_user_limits)


# ==================== 全局消息发送限流 ====================


async def wait_for_send_capacity() -> None:
    """
    等待直到有消息发送配额可用（阻塞式）。

    全局发送限流，确保向 QQ/OneBot 服务端的发送速率不超过其频率限制。
    在每次 bot_adapter.send_message() 前调用，防止 retcode=1200。
    """
    await _send_limiter.wait_acquire()


def _clear_send_requests():
    """清理全局发送限流计数器"""
    old_count = _send_limiter.size()
    _send_limiter.clear()
    logger.debug(f"已清理全局发送限流计数器，清除了 {old_count} 条记录")


register_cache_cleaner(_clear_send_requests)


# ==================== 限流状态访问函数（供测试/外部使用） ====================


def get_global_requests() -> deque:
    """返回全局限流窗口时间戳队列（供状态域/测试访问）。"""
    return _global_limiter.records


def get_user_limits() -> defaultdict:
    """返回用户限流器表（uid → SlidingWindowRateLimiter）。"""
    return _user_limiters


def get_user_locks() -> defaultdict:
    """兼容视图：每个用户 limiter 的锁表。

    锁归属各 limiter 内部，返回的视图仅供遍历/统计；
    对其 clear() 无实际效果（清空用户表请用 get_user_limits().clear()）。
    """
    return defaultdict(asyncio.Lock, {
        uid: limiter.lock for uid, limiter in _user_limiters.items()
    })


def get_global_lock() -> asyncio.Lock:
    """返回全局限流器内部锁（供外部持锁操作时使用）。"""
    return _global_limiter.lock


def set_global_requests(value: deque) -> None:
    """替换全局请求窗口（供全局状态域 setter 委托，保持模块级状态一致）。"""
    _global_limiter.replace_records(value)


def set_user_limits(value: defaultdict) -> None:
    """替换用户限流表（供全局状态域 setter 委托，保持模块级状态一致）。"""
    global _user_limiters
    _user_limiters = defaultdict(SlidingWindowRateLimiter, value or {})


def set_user_locks(value: defaultdict) -> None:
    """旧接口的锁表替换无意义（锁归属各 limiter 内部）。

    保留函数以兼容全局状态域委托；如需重置限流状态请清空用户表。
    """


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
    # 微信 SDK 的 ApiError 以 http_status 属性携带 iLink API 状态码，
    # 与 status_code 同源：5xx 为可重试的瞬时错误（发送失败重试）。
    http_status = getattr(exception, "http_status", None)
    if isinstance(http_status, int):
        return 500 <= http_status < 600
    return False


def _retry_if_allowed(exception):
    if isinstance(exception, NON_RETRYABLE_EXCEPTIONS):
        return False
    if isinstance(exception, RETRYABLE_EXCEPTIONS):
        return True
    return bool(_retry_if_http_5xx(exception))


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
"""仅重试网络/超时类异常的通用重试装饰器。"""
common_retry_with_5xx = _make_retry(_retry_if_allowed)
"""智能重试装饰器：5xx 可重试，确定性错误（审核/权限/参数）不重试。"""
