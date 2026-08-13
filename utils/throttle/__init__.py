# utils/throttle/__init__.py
"""
限流与重试模块对外接口。

导出：
  check_global_rate_limit  — 全局 API 限流检查（超限返回 False）
  is_rate_limited          — 用户级限流检查（超限返回 True）
  wait_for_capacity        — 用户级限流阻塞等待
  wait_for_send_capacity   — 消息发送限流阻塞等待
  common_retry             — 通用重试装饰器（仅网络/超时类异常）
  common_retry_with_5xx    — 智能重试装饰器（5xx 可重试，确定性错误不重试）
"""
from utils.infra.errors import RateLimitExceeded

from .throttle import (
    check_global_rate_limit,
    common_retry,
    common_retry_with_5xx,
    is_rate_limited,
    wait_for_capacity,
)

__all__ = [
    "RateLimitExceeded",
    "check_global_rate_limit",
    "common_retry",
    "common_retry_with_5xx",
    "is_rate_limited",
    "wait_for_capacity",
]
