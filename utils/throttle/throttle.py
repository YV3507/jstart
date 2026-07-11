# utils/throttle/throttle.py
"""
限流与重试模块：
- 用户级限流（基于内存滑动窗口）
- 全局 API 限流（基于内存滑动窗口）
- 通用重试装饰器（基于 tenacity）
- 智能重试：对确定性错误（审核失败、权限等）不重试
- 自定义异常
"""

import time
import asyncio
import httpx
from collections import defaultdict, deque
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
    retry_if_not_exception_type,
    before_sleep_log,
)
from utils.infra.logger import logger
from core.config_view import NetworkConfig
from utils.infra.errors import (
    RateLimitExceeded,
    NonRetryableError,
    BaiduAuditFailureError,
    BaiduImageInvalidError,
    BaiduPermissionError,
    BaiduParamError,
)


def _get_cfg() -> NetworkConfig:
    return NetworkConfig.from_global()


from utils.infra.cache_registry import register_cache_cleaner


# ==================== 全局 API 限流（模块级状态） ====================

_global_requests: deque = deque()
_global_lock: asyncio.Lock = asyncio.Lock()
_user_limits: defaultdict = defaultdict(deque)
_user_locks: defaultdict = defaultdict(asyncio.Lock)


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
    """清理全局 API 限流计数器"""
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


# ==================== 限流状态访问函数（供测试/外部使用） ====================


def get_global_requests() -> deque:
    return _global_requests


def get_user_limits() -> defaultdict:
    return _user_limits


def get_user_locks() -> defaultdict:
    return _user_locks


def get_global_lock() -> asyncio.Lock:
    return _global_lock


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
        before_sleep=before_sleep_log(logger, logger.level),
        reraise=True
    )

common_retry = _make_retry(retry_if_exception_type(RETRYABLE_EXCEPTIONS))
common_retry_with_5xx = _make_retry(_retry_if_allowed)