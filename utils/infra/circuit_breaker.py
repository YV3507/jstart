# utils/infra/circuit_breaker.py
"""
轻量级熔断器 (Circuit Breaker)

用于保护对外部服务的调用（ChromaDB、DashScope 等），
在连续失败时快速失败，避免请求堆积和级联故障。

状态机:
  CLOSED    → 正常工作，累计失败计数
  OPEN      → 熔断打开，直接拒绝请求
  HALF_OPEN → 冷却期满，放行一次探测调用

用法:
    cb = CircuitBreaker("chromadb", threshold=3, cooldown=30)

    @cb
    async def query_chromadb(...):
        ...
"""

import time
import asyncio
import functools
from enum import Enum
from collections import deque
from utils.infra.logger import logger
from utils.infra.cache_registry import register_cache_cleaner


class State(Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    """
    熔断器：状态 CLOSED → OPEN → HALF_OPEN → CLOSED（恢复）或 OPEN（再次失败）

    参数:
        name:      标识名，用于日志
        threshold: 在窗口中累计多少次失败后打开熔断
        window:    失败计数窗口（秒）
        cooldown:  熔断打开后的冷却时间（秒）
    """

    def __init__(self, name: str, threshold: int = 3, window: float = 60.0, cooldown: float = 30.0):
        self.name = name
        self.threshold = threshold
        self.window = window
        self.cooldown = cooldown

        self.state = State.CLOSED
        self._failures = deque()
        self._opened_at = 0.0
        self._total_failures = 0
        self._total_successes = 0

    @property
    def is_open(self) -> bool:
        return self.state == State.OPEN

    def _prune_old_failures(self):
        now = time.time()
        while self._failures and self._failures[0] < now - self.window:
            self._failures.popleft()

    def _record_failure(self):
        now = time.time()
        self._failures.append(now)
        self._total_failures += 1
        self._prune_old_failures()
        if len(self._failures) >= self.threshold:
            self.state = State.OPEN
            self._opened_at = now
            logger.warning(
                f"[{self.name}] 熔断器打开 — {len(self._failures)} 次/ {self.window}s "
                f"(冷却 {self.cooldown}s)"
            )

    def _record_success(self):
        self._total_successes += 1
        if self.state == State.HALF_OPEN:
            self.state = State.CLOSED
            self._failures.clear()
            logger.info(f"[{self.name}] 熔断器恢复 — 探测调用成功")

    def _try_enter(self):
        """尝试进入调用。返回 True 表示允许执行，False 表示熔断拒绝。"""
        if self.state == State.CLOSED:
            return True
        if self.state == State.OPEN:
            if time.time() - self._opened_at >= self.cooldown:
                self.state = State.HALF_OPEN
                logger.info(f"[{self.name}] 熔断器进入半开状态，放行一次探测调用")
                return True
            return False
        if self.state == State.HALF_OPEN:
            return True
        return False

    def on_success(self):
        self._record_success()

    def on_failure(self):
        self._record_failure()

    def get_stats(self) -> dict:
        return {
            "state": self.state.value,
            "total_failures": self._total_failures,
            "total_successes": self._total_successes,
        }

    def __call__(self, func):
        """
        装饰器模式 — 仅适用于同步函数。
        异步函数请使用 async_call() 上下文管理器。
        """
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            if not self._try_enter():
                raise CircuitBreakerOpenError(
                    f"[{self.name}] 服务熔断中，请稍后重试"
                )
            try:
                result = func(*args, **kwargs)
                self._record_success()
                return result
            except Exception:
                self._record_failure()
                raise
        return wrapper

    async def async_call(self, coro_factory, *args, **kwargs):
        """
        异步调用包装器。

        用法:
            result = await cb.async_call(lambda: some_async_func(arg1, arg2))
        """
        if not self._try_enter():
            raise CircuitBreakerOpenError(
                f"[{self.name}] 服务熔断中，请稍后重试"
            )
        try:
            result = await coro_factory()
            self._record_success()
            return result
        except CircuitBreakerOpenError:
            raise
        except Exception:
            self._record_failure()
            raise


from utils.infra.errors import CircuitBreakerOpenError


# ==================== 全局熔断器注册表（模块级状态） ====================

# ── 共享熔断器名称常量 ─────────────────────────────────────────────
# 同一外部服务的不同端点共享同一熔断器。例如所有百度 API（OCR / 审核 / 图像描述）
# 使用 "baidu" 熔断器，一个端点连续失败时自动阻断所有百度 API 调用，
# 减少无效重试和配额消耗。
BAIDU_CB_NAME = "baidu"
"""百度云服务共享熔断器名（OCR / 审核 / 图像描述 共用）。"""

_breakers: dict = {}
_cb_lock: asyncio.Lock = asyncio.Lock()


async def get_or_create_cb(
    name: str,
    threshold: int = 3,
    window: float = 60.0,
    cooldown: float = 30.0
) -> CircuitBreaker:
    async with _cb_lock:
        if name not in _breakers:
            _breakers[name] = CircuitBreaker(
                name=name, threshold=threshold, window=window, cooldown=cooldown
            )
        return _breakers[name]


def get_all_cb_stats() -> dict:
    return {name: cb.get_stats() for name, cb in _breakers.items()}


def register_cb(name: str, cb: CircuitBreaker) -> None:
    _breakers[name] = cb


def get_breakers() -> dict:
    """返回熔断器字典引用（供旧版兼容 / 测试用）。"""
    return _breakers


def get_cb_lock() -> asyncio.Lock:
    return _cb_lock


def _clear_all_circuit_breakers():
    old_count = len(_breakers)
    _breakers.clear()
    logger.debug(f"已清理 {old_count} 个熔断器实例")


register_cache_cleaner(_clear_all_circuit_breakers)
