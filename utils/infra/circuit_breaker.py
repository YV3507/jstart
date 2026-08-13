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

import asyncio
import functools
import time
from collections import deque
from enum import Enum

from utils.infra.cache_registry import register_cache_cleaner
from utils.infra.logger import logger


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
        # 半开探测是否在进行中：HALF_OPEN 仅放行一个探测调用，
        # 其余并发请求在探测结果明确前继续快速失败，避免探测风暴。
        self._probe_in_flight = False
        # 探测开始时间与超时：防止探测调用无超时兜底永久挂起，
        # 导致 _probe_in_flight 恒为 True、熔断器卡死半开状态。
        self._probe_started_at: float | None = None
        self._probe_timeout = max(self.cooldown, 60.0)

    @property
    def is_open(self) -> bool:
        """当前是否处于熔断打开状态。"""
        return self.state == State.OPEN

    def _prune_old_failures(self):
        """丢弃超出失败计数窗口（window）的过期失败记录。"""
        now = time.time()
        while self._failures and self._failures[0] < now - self.window:
            self._failures.popleft()

    def _record_failure(self):
        """记录一次失败：更新失败计数，并决定是否打开/重新打开熔断。"""
        now = time.time()
        self._failures.append(now)
        self._total_failures += 1
        self._prune_old_failures()
        if self.state == State.OPEN:
            # 已在打开状态：不重复重置 _opened_at，避免无谓延长冷却时间
            return
        if self.state == State.HALF_OPEN:
            # 半开探测失败必须立即重开（不受 threshold/window 约束，
            # 否则当 cooldown >= window 时旧失败已过期，探测失败无法再次触发打开）
            self.state = State.OPEN
            self._opened_at = now
            self._probe_in_flight = False
            self._probe_started_at = None
            logger.warning(f"[{self.name}] 熔断器重新打开 — 半开探测失败")
            return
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
            self._probe_in_flight = False
            self._probe_started_at = None
            logger.info(f"[{self.name}] 熔断器恢复 — 探测调用成功")

    def _try_enter(self):
        """尝试进入调用。返回 True 表示允许执行，False 表示熔断拒绝。"""
        if self.state == State.CLOSED:
            return True
        if self.state == State.OPEN:
            if time.time() - self._opened_at >= self.cooldown:
                self.state = State.HALF_OPEN
                self._probe_in_flight = True
                self._probe_started_at = time.time()
                logger.info(f"[{self.name}] 熔断器进入半开状态，放行一次探测调用")
                return True
            return False
        if self.state == State.HALF_OPEN:
            # 仅放行一个探测调用，其余并发请求快速失败
            if self._probe_in_flight:
                # 探测长时间未返回（包装的调用无超时兜底），强制释放探测槽位
                if (
                    self._probe_started_at is not None
                    and time.time() - self._probe_started_at >= self._probe_timeout
                ):
                    logger.warning(
                        f"[{self.name}] 半开探测超时({self._probe_timeout}s)，"
                        f"释放探测槽位"
                    )
                    self._probe_in_flight = False
                else:
                    return False
            self._probe_in_flight = True
            self._probe_started_at = time.time()
            return True
        return False

    def on_success(self):
        """手动上报成功（用于非装饰器包装的调用路径）。"""
        self._record_success()

    def on_failure(self):
        """手动上报失败（用于非装饰器包装的调用路径）。"""
        self._record_failure()

    def get_stats(self) -> dict:
        """返回熔断器当前状态与累计成功/失败计数。"""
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
            except CircuitBreakerOpenError:
                # 同步包装内部嵌套调用同一熔断器抛出的拒绝异常不算失败，
                # 否则失败计数虚增、加速熔断（与 async_call 保持一致）。
                raise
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
            result = await coro_factory(*args, **kwargs)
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
    """按名称获取熔断器，不存在时按给定参数创建（带锁，线程/协程安全）。"""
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


def set_breakers(value: dict) -> None:
    """替换熔断器注册表（供全局状态域 setter 委托，保持模块级状态一致）。"""
    global _breakers
    _breakers = value


def get_cb_lock() -> asyncio.Lock:
    """返回熔断器注册表保护锁（供全局状态域 setter 复用）。"""
    return _cb_lock


def _clear_all_circuit_breakers():
    """清空全部熔断器实例（热重载清理回调）。"""
    old_count = len(_breakers)
    _breakers.clear()
    logger.debug(f"已清理 {old_count} 个熔断器实例")


register_cache_cleaner(_clear_all_circuit_breakers)
