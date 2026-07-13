# utils/infra/errors.py
from typing import Any

"""
统一错误层次结构

所有业务异常集中在此定义，消除分散在各模块中的自定义异常。
各模块只需 from utils.infra.errors import XxxError 即可使用。

层次结构：
  JstartError                     ← BaseException 子类，所有业务异常的根
  ├── ServiceError                ← 服务相关错误
  │   └── ServiceNotFoundError    ← 服务未注册
  ├── RateLimitError              ← 限流相关错误
  │   └── RateLimitExceeded       ← 全局 API 限流触发
  ├── CircuitBreakerError         ← 熔断器相关错误
  │   └── CircuitBreakerOpenError ← 熔断器打开
  ├── NonRetryableError           ← 不可重试的错误（重试装饰器检查此类型）
  │   ├── BaiduAuditFailureError  ← 百度审核失败
  │   ├── BaiduImageInvalidError  ← 百度图片格式错误
  │   ├── BaiduPermissionError    ← 百度权限/配额错误
  │   └── BaiduParamError         ← 百度参数错误
  └── ConfigError                 ← 配置相关错误
"""


class JstartError(Exception):
    """所有 Jstart 业务异常的基类"""
    pass


class ServiceError(JstartError):
    """服务相关错误"""
    pass


class ServiceNotFoundError(ServiceError):
    """请求的服务未在 ServiceRegistry 中注册"""
    pass


class RateLimitError(JstartError):
    """限流相关错误"""
    pass


class RateLimitExceeded(RateLimitError):
    """全局 API 限流触发"""
    pass


class CircuitBreakerError(JstartError):
    """熔断器相关错误"""
    pass


class CircuitBreakerOpenError(CircuitBreakerError):
    """熔断器打开，请求被拒绝"""
    pass


class NonRetryableError(JstartError):
    """
    不可重试的错误基类。
    抛出此异常或其子类的调用将不会被 tenacity 重试。
    """
    pass


class BaiduAuditFailureError(NonRetryableError):
    """百度内容审核失败（282107）"""
    pass


class BaiduImageInvalidError(NonRetryableError):
    """百度图片格式/大小/空图片错误（216200-216202）"""
    pass


class BaiduPermissionError(NonRetryableError):
    """百度权限/配额/认证错误（6, 17, 18, 19, 110, 111）"""
    pass


class BaiduParamError(NonRetryableError):
    """百度 API 参数错误（3, 216100, 216101, 216102）"""
    pass


class ConfigError(JstartError):
    """配置相关错误"""
    pass


def is_api_error(result: Any) -> bool:
    """跨协议统一的 API 响应错误检测。

    覆盖以下协议的错误形态：
    - 微信桥接：返回 dict 含 "error" 字段
    - OneBot：retcode != 0 或 status == "failed"
    - 其他无关类型/正常响应：返回 False
    """
    if isinstance(result, dict):
        if "error" in result:
            return True
        if result.get("retcode") not in (None, 0):
            return True
        if result.get("status") == "failed":
            return True
    return False
