#!/usr/bin/env python3
# tests/utils/test_errors.py
"""
测试统一错误层次结构测试
"""

import pytest

from utils.infra.errors import (
    BaiduAuditFailureError,
    BaiduImageInvalidError,
    BaiduParamError,
    BaiduPermissionError,
    CircuitBreakerError,
    CircuitBreakerOpenError,
    ConfigError,
    JstartError,
    NonRetryableError,
    RateLimitError,
    RateLimitExceeded,
    ServiceError,
    ServiceNotFoundError,
)


class TestErrorHierarchy:
    def test_jstart_error_is_base(self):
        assert issubclass(ServiceError, JstartError)
        assert issubclass(RateLimitError, JstartError)
        assert issubclass(CircuitBreakerError, JstartError)
        assert issubclass(NonRetryableError, JstartError)
        assert issubclass(ConfigError, JstartError)

    def test_service_error_hierarchy(self):
        assert issubclass(ServiceNotFoundError, ServiceError)

    def test_rate_limit_hierarchy(self):
        assert issubclass(RateLimitExceeded, RateLimitError)

    def test_circuit_breaker_hierarchy(self):
        assert issubclass(CircuitBreakerOpenError, CircuitBreakerError)

    def test_non_retryable_hierarchy(self):
        assert issubclass(BaiduAuditFailureError, NonRetryableError)
        assert issubclass(BaiduImageInvalidError, NonRetryableError)
        assert issubclass(BaiduPermissionError, NonRetryableError)
        assert issubclass(BaiduParamError, NonRetryableError)

    def test_no_cross_inheritance(self):
        """确保各分支不交叉继承"""
        assert not issubclass(RateLimitError, ServiceError)
        assert not issubclass(CircuitBreakerError, ServiceError)
        assert not issubclass(NonRetryableError, ServiceError)
        assert not issubclass(ConfigError, ServiceError)
        assert not issubclass(ServiceError, RateLimitError)

    def test_exception_can_be_raised_and_caught(self):
        """验证异常可正常抛出和捕获"""
        with pytest.raises(JstartError):
            raise ServiceNotFoundError("test")
        with pytest.raises(ServiceError):
            raise ServiceNotFoundError("test")
        with pytest.raises(JstartError):
            raise RateLimitExceeded()
        with pytest.raises(RateLimitError):
            raise RateLimitExceeded()
        with pytest.raises(JstartError):
            raise CircuitBreakerOpenError()
        with pytest.raises(CircuitBreakerError):
            raise CircuitBreakerOpenError()


class TestErrorInstantiation:
    def test_default_message(self):
        exc = RateLimitExceeded()
        assert str(exc) == ""

    def test_custom_message(self):
        msg = "自定义错误信息"
        exc = ServiceNotFoundError(msg)
        assert str(exc) == msg

    def test_baidu_errors_have_descriptive_names(self):
        assert BaiduAuditFailureError.__name__ == "BaiduAuditFailureError"
        assert BaiduImageInvalidError.__name__ == "BaiduImageInvalidError"
        assert BaiduPermissionError.__name__ == "BaiduPermissionError"
        assert BaiduParamError.__name__ == "BaiduParamError"
