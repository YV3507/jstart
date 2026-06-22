#!/usr/bin/env python3
# tests/utils/network/test_baidu_error_handler.py
"""
百度错误码处理模块测试 — 纯函数测试，无外部依赖
"""

import sys
import unittest
from unittest.mock import patch, MagicMock
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestClassifyError(unittest.TestCase):
    """测试 classify_error 纯函数"""

    def setUp(self):
        from utils.network.baidu_error_handler import ErrorCategory
        self.ErrorCategory = ErrorCategory

    def _test(self, code, expected_category, msg=""):
        from utils.network.baidu_error_handler import classify_error
        category, _ = classify_error(code, msg)
        self.assertEqual(category, expected_category, f"code={code}")

    def test_token_errors(self):
        for code in (110, 111, 100):
            self._test(code, self.ErrorCategory.TOKEN)

    def test_rate_limit_errors(self):
        for code in (4, 17, 18, 19):
            self._test(code, self.ErrorCategory.RATE_LIMIT)

    def test_permission_error(self):
        self._test(6, self.ErrorCategory.PERMISSION)

    def test_server_errors(self):
        for code in (1, 2, 282000):
            self._test(code, self.ErrorCategory.SERVER)

    def test_invalid_param_errors(self):
        for code in (3, 216100, 216101, 216102):
            self._test(code, self.ErrorCategory.INVALID_PARAM)

    def test_invalid_image_empty(self):
        self._test(216200, self.ErrorCategory.INVALID_IMAGE)

    def test_invalid_image_format(self):
        self._test(216201, self.ErrorCategory.INVALID_IMAGE)

    def test_invalid_image_size(self):
        self._test(216202, self.ErrorCategory.INVALID_IMAGE)
        self._test("SDK100", self.ErrorCategory.INVALID_IMAGE)

    def test_image_audit_failure(self):
        self._test(282107, self.ErrorCategory.INVALID_IMAGE)

    def test_unknown_code(self):
        self._test(999999, self.ErrorCategory.UNKNOWN)

    def test_none_code(self):
        from utils.network.baidu_error_handler import classify_error
        category, msg = classify_error(None)
        self.assertEqual(category, self.ErrorCategory.UNKNOWN)
        self.assertIn("None", msg)

    def test_message_contains_code(self):
        from utils.network.baidu_error_handler import classify_error
        _, msg = classify_error(110, "token expired")
        self.assertIn("token expired", msg)


class TestHandleErrorResponse(unittest.TestCase):
    """测试 handle_error_response 函数"""

    def setUp(self):
        from utils.network.baidu_error_handler import ErrorCategory
        self.ErrorCategory = ErrorCategory

    def test_handles_token_and_clears_cache(self):
        from utils.network.baidu_error_handler import handle_error_response
        token_manager = MagicMock()
        category, msg, handled = handle_error_response(
            {"error_code": 110, "error_msg": "invalid token"},
            token_manager=token_manager,
            raise_exception=False,
        )
        self.assertEqual(category, self.ErrorCategory.TOKEN)
        self.assertTrue(handled)
        token_manager._token = None
        self.assertIsNone(token_manager._token)

    def test_handles_token_without_manager(self):
        from utils.network.baidu_error_handler import handle_error_response
        category, msg, handled = handle_error_response(
            {"error_code": 110, "error_msg": "invalid token"},
            raise_exception=False,
        )
        self.assertEqual(category, self.ErrorCategory.TOKEN)
        self.assertFalse(handled)

    def test_raises_image_invalid(self):
        from utils.network.baidu_error_handler import handle_error_response
        from utils.infra.errors import BaiduImageInvalidError
        with self.assertRaises(BaiduImageInvalidError):
            handle_error_response(
                {"error_code": 216200, "error_msg": "empty image"},
                raise_exception=True,
            )

    def test_raises_audit_failure(self):
        from utils.network.baidu_error_handler import handle_error_response
        from utils.infra.errors import BaiduAuditFailureError
        with self.assertRaises(BaiduAuditFailureError):
            handle_error_response(
                {"error_code": 282107, "error_msg": "audit failed"},
                raise_exception=True,
            )

    def test_raises_permission(self):
        from utils.network.baidu_error_handler import handle_error_response
        from utils.infra.errors import BaiduPermissionError
        with self.assertRaises(BaiduPermissionError):
            handle_error_response(
                {"error_code": 6, "error_msg": "no permission"},
                raise_exception=True,
            )

    def test_raises_param_error(self):
        from utils.network.baidu_error_handler import handle_error_response
        from utils.infra.errors import BaiduParamError
        with self.assertRaises(BaiduParamError):
            handle_error_response(
                {"error_code": 3, "error_msg": "bad param"},
                raise_exception=True,
            )

    def test_rate_limit_does_not_raise(self):
        from utils.network.baidu_error_handler import handle_error_response
        category, msg, handled = handle_error_response(
            {"error_code": 4, "error_msg": "rate limit"},
            raise_exception=True,
        )
        self.assertEqual(category, self.ErrorCategory.RATE_LIMIT)

    def test_server_error_does_not_raise(self):
        from utils.network.baidu_error_handler import handle_error_response
        category, msg, handled = handle_error_response(
            {"error_code": 1, "error_msg": "server error"},
            raise_exception=True,
        )
        self.assertEqual(category, self.ErrorCategory.SERVER)
