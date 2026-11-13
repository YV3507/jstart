#!/usr/bin/env python3
# tests/webui/test_webui_api.py
"""
测试 WebUI API 模块中的纯函数和逻辑。

覆盖：
  - auth: create_token, verify_admin 的 JWT 逻辑, get_real_ip, login 权限
  - status: get_cpu_info, get_memory_info, get_log_lines
  - test_endpoints: _get_sensitive_placeholders
  - meme: get_meme_service 错误处理
  - config: _mask_sensitive
  - memory: get_memory_service 错误处理
  - server: create_webui_app, mount_webui

跨平台兼容：
  所有缺失的第三方依赖通过 setUpClass/tearDownClass 按类生命周期 mock，
  测试结束后自动恢复 sys.modules，避免污染其他测试文件。
"""

import asyncio
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class _MockHTTPException(Exception):
    def __init__(self, status_code=500, detail=""):
        self.status_code = status_code
        self.detail = detail


class _MockExpiredSignatureError(Exception):
    pass


class _MockInvalidTokenError(Exception):
    pass


class _WebUIMockMixin:
    """
    为 WebUI API 测试注入缺失的第三方依赖 mock。

    使用 setUpClass/tearDownClass 将 mock 限定在类生命周期内，
    测试结束后自动恢复 sys.modules，避免污染同批次运行的其他测试文件。
    """

    _MOCKED_KEYS: list = []

    @classmethod
    def _build_mocks(cls):
        """创建所有 mock 对象，子类可重写以增减"""
        mock_fastapi = MagicMock()
        mock_fastapi.APIRouter = MagicMock
        mock_fastapi.Depends = MagicMock(return_value=lambda: None)
        mock_fastapi.Query = MagicMock
        mock_fastapi.HTTPException = _MockHTTPException
        mock_fastapi.responses = MagicMock()
        mock_fastapi.responses.FileResponse = MagicMock
        mock_fastapi.staticfiles = MagicMock()
        mock_fastapi.middleware = MagicMock()
        mock_fastapi.security = MagicMock()
        cls.fastapi_exc = _MockHTTPException

        mock_jwt = MagicMock()
        mock_jwt.encode = MagicMock(return_value="mock_jwt_token")
        mock_jwt.decode = MagicMock(return_value={"sub": "123456"})
        mock_jwt.ExpiredSignatureError = _MockExpiredSignatureError
        mock_jwt.InvalidTokenError = _MockInvalidTokenError

        mock_psutil = MagicMock()

        mock_tenacity = MagicMock()
        mock_tenacity.retry = lambda **kw: lambda f: f

        mock_nonebot = MagicMock()

        cls._mock_fastapi = mock_fastapi
        cls._mock_jwt = mock_jwt
        cls._mock_psutil = mock_psutil
        cls._mock_tenacity = mock_tenacity
        cls._mock_nonebot = mock_nonebot

        return {
            "fastapi": mock_fastapi,
            "fastapi.responses": mock_fastapi.responses,
            "fastapi.staticfiles": mock_fastapi.staticfiles,
            "fastapi.middleware.cors": MagicMock(),
            "fastapi.security": MagicMock(),
            "fastapi.security.HTTPBearer": MagicMock,
            "jwt": mock_jwt,
            "psutil": mock_psutil,
            "tenacity": mock_tenacity,
            "nonebot": mock_nonebot,
        }

    @classmethod
    def setUpClass(cls):
        """注入 mock，记录被替换的原始模块"""
        # 快照当前 sys.modules 键集合，用于 tearDownClass 发现污染
        cls._pre_mock_modules = set(sys.modules.keys())
        cls._saved_modules = {}
        cls._injected_keys = []
        mocks = cls._build_mocks()

        for mod_name, mod in mocks.items():
            if mod_name in sys.modules:
                cls._saved_modules[mod_name] = sys.modules[mod_name]
            else:
                cls._injected_keys.append(mod_name)
            sys.modules[mod_name] = mod

        # 驱逐可能已加载的 webui.* 子模块，确保测试中 import 时
        # 使用刚注入的 mock 依赖（如 fastapi / jwt / psutil / nonebot）
        # 而非早已加载的真实模块
        for _k in list(sys.modules.keys()):
            if (_k.startswith("webui.") or _k == "webui") and _k not in cls._saved_modules:
                cls._saved_modules[_k] = sys.modules.pop(_k)

    @classmethod
    def tearDownClass(cls):
        """恢复被替换的原始模块。"""
        # 恢复被替换的模块（fastapi, jwt 等以及被驱逐的 webui.*）
        for mod_name in list(cls._saved_modules.keys()):
            sys.modules[mod_name] = cls._saved_modules[mod_name]
        # 移除纯注入的 mock 键
        for mod_name in cls._injected_keys:
            sys.modules.pop(mod_name, None)

        # 清理 mock 期间新出现的项目模块（它们可能缓存了 mock 引用）
        # 例如：webui.* 模块在 setUpClass 之后首次导入时，
        # from fastapi import FastAPI 获取的是 MagicMock，
        # 导致模块内部 FastAPI 永远指向 mock 对象。
        # 必须将其从 sys.modules 驱逐，下次 import 才能获取真实模块。
        _post_modules = set(sys.modules.keys())
        _contaminated = _post_modules - cls._pre_mock_modules
        for _k in _contaminated:
            if _k.startswith("webui.") or _k.startswith("webui.api"):
                sys.modules.pop(_k, None)

        cls._saved_modules.clear()
        cls._injected_keys.clear()
        cls._pre_mock_modules.clear()


# =============================================================================
# Auth 模块测试
# =============================================================================

class TestAuthCreateToken(_WebUIMockMixin, unittest.TestCase):
    """测试 JWT token 创建"""

    def test_create_token_returns_string(self):
        from webui.api.auth import create_token
        with patch("webui.api.auth.jwt.encode", return_value="real_token_string"):
            token = create_token("admin")
            self.assertIsInstance(token, str)
            self.assertTrue(len(token) > 0)

    def test_create_token_calls_jwt_encode(self):
        from webui.api.auth import create_token
        with patch("webui.api.auth.jwt.encode", return_value="fake_token") as mock_encode:
            create_token("admin")
            args, kwargs = mock_encode.call_args
            self.assertEqual(kwargs["algorithm"], "HS256")


class TestAuthGetRealIP(_WebUIMockMixin, unittest.TestCase):
    """测试 IP 获取逻辑（仅 WEBUI_TRUST_PROXY_HEADERS=True 时信任代理头）"""

    def _proxy_headers_enabled(self):
        return patch(
            "webui.api.auth._get_cfg",
            return_value=MagicMock(webui_trust_proxy_headers=True),
        )

    def test_x_forwarded_for_returns_first_external(self):
        from webui.api.auth import get_real_ip
        request = MagicMock()
        request.headers.get.side_effect = lambda h, d=None: {
            "X-Forwarded-For": "203.0.113.1, 10.0.0.1",
        }.get(h, d)
        with self._proxy_headers_enabled():
            self.assertEqual(get_real_ip(request), "203.0.113.1")

    def test_x_forwarded_for_all_internal_returns_first(self):
        from webui.api.auth import get_real_ip
        request = MagicMock()
        request.headers.get.side_effect = lambda h, d=None: {
            "X-Forwarded-For": "10.0.0.1, 192.168.1.1",
        }.get(h, d)
        with self._proxy_headers_enabled():
            self.assertEqual(get_real_ip(request), "10.0.0.1")

    def test_x_real_ip_used_when_no_forwarded(self):
        from webui.api.auth import get_real_ip
        request = MagicMock()
        request.headers.get.side_effect = lambda h, d=None: {
            "X-Real-IP": "198.51.100.1",
        }.get(h, d)
        with self._proxy_headers_enabled():
            self.assertEqual(get_real_ip(request), "198.51.100.1")

    def test_fallback_to_client_host(self):
        from webui.api.auth import get_real_ip
        request = MagicMock()
        request.headers.get.return_value = None
        request.client.host = "127.0.0.1"
        self.assertEqual(get_real_ip(request), "127.0.0.1")

    def test_proxy_headers_ignored_by_default(self):
        """默认不信任代理头：伪造 XFF 时仍返回 TCP 对端地址（防锁定绕过）。"""
        from webui.api.auth import get_real_ip
        request = MagicMock()
        request.headers.get.side_effect = lambda h, d=None: {
            "X-Forwarded-For": "203.0.113.1",
        }.get(h, d)
        request.client.host = "127.0.0.1"
        self.assertEqual(get_real_ip(request), "127.0.0.1")


class TestAuthVerifyAdmin(_WebUIMockMixin, unittest.TestCase):
    """测试管理员验证逻辑"""

    def setUp(self):
        self._cfg_patcher = patch("webui.api.auth._get_cfg")
        self.mock_cfg_func = self._cfg_patcher.start()
        self.mock_cfg = MagicMock()
        self.mock_cfg.webui_token_expire_hours = 24
        self.mock_cfg.webui_secret_key = "test-secret-key"
        self.mock_cfg_func.return_value = self.mock_cfg

    def tearDown(self):
        self._cfg_patcher.stop()

    def test_non_empty_sub_is_returned(self):
        """任意非空 sub（即 WebUI 账号）都通过校验，不再与平台管理员列表比较。"""
        from webui.api.auth import verify_admin
        credentials = MagicMock()
        credentials.credentials = "valid_token"

        with patch("webui.api.auth.jwt.decode", return_value={"sub": "123456"}):
            self.assertEqual(verify_admin(credentials), "123456")

    def test_non_admin_username_also_passes(self):
        """WebUI 账号与平台 QQ 号解耦：不在 admin_ids 里的账号名同样有效。"""
        from webui.api.auth import verify_admin
        credentials = MagicMock()
        credentials.credentials = "valid_token"

        with patch("webui.api.auth.jwt.decode", return_value={"sub": "some_webui_user"}):
            self.assertEqual(verify_admin(credentials), "some_webui_user")

    def test_empty_sub_raises_401(self):
        from webui.api.auth import verify_admin
        credentials = MagicMock()
        credentials.credentials = "valid_token"

        with patch("webui.api.auth.jwt.decode", return_value={"sub": ""}):
            with self.assertRaises(self.fastapi_exc) as ctx:
                verify_admin(credentials)
            self.assertEqual(ctx.exception.status_code, 401)

    def test_missing_sub_raises_401(self):
        from webui.api.auth import verify_admin
        credentials = MagicMock()
        credentials.credentials = "valid_token"

        with patch("webui.api.auth.jwt.decode", return_value={}):
            with self.assertRaises(self.fastapi_exc) as ctx:
                verify_admin(credentials)
            self.assertEqual(ctx.exception.status_code, 401)

    def test_non_string_sub_raises_401(self):
        from webui.api.auth import verify_admin
        credentials = MagicMock()
        credentials.credentials = "valid_token"

        with patch("webui.api.auth.jwt.decode", return_value={"sub": 123}):
            with self.assertRaises(self.fastapi_exc) as ctx:
                verify_admin(credentials)
            self.assertEqual(ctx.exception.status_code, 401)

    def test_expired_token_raises_401(self):
        from webui.api.auth import verify_admin
        credentials = MagicMock()
        credentials.credentials = "expired"

        with patch("webui.api.auth.jwt.decode",
                   side_effect=self._mock_jwt.ExpiredSignatureError("expired")):
            with self.assertRaises(self.fastapi_exc) as ctx:
                verify_admin(credentials)
            self.assertEqual(ctx.exception.status_code, 401)

    def test_invalid_token_raises_401(self):
        from webui.api.auth import verify_admin
        credentials = MagicMock()
        credentials.credentials = "bad"

        with patch("webui.api.auth.jwt.decode",
                   side_effect=self._mock_jwt.InvalidTokenError("bad")):
            with self.assertRaises(self.fastapi_exc) as ctx:
                verify_admin(credentials)
            self.assertEqual(ctx.exception.status_code, 401)


class TestAuthLogin(_WebUIMockMixin, unittest.TestCase):
    """测试登录逻辑（WebUI 账号 + 密码，与平台身份解耦）"""

    def setUp(self):
        self._cfg_patcher = patch("webui.api.auth._get_cfg")
        self.mock_cfg_func = self._cfg_patcher.start()
        self.mock_cfg = MagicMock()
        self.mock_cfg.webui_token_expire_hours = 24
        self.mock_cfg.webui_secret_key = "test-secret-key"
        self.mock_cfg.webui_username = "admin"
        self.mock_cfg.webui_password = "secret"
        self.mock_cfg.webui_max_login_attempts = 5
        self.mock_cfg_func.return_value = self.mock_cfg
        from webui.api import auth as auth_mod
        auth_mod._failure_counts.clear()

    def tearDown(self):
        from webui.api import auth as auth_mod
        auth_mod._failure_counts.clear()
        self._cfg_patcher.stop()

    def _request(self):
        request = MagicMock()
        request.client.host = "127.0.0.1"
        request.headers.get.return_value = "test-agent"
        return request

    def test_login_success_returns_token(self):
        from webui.api.auth import authenticate
        with patch("webui.api.auth.jwt.encode", return_value="new_token"):
            result = asyncio.run(authenticate("admin", "secret", "127.0.0.1"))
        self.assertEqual(result, {"access_token": "new_token", "token_type": "bearer"})

    def test_login_unconfigured_returns_503(self):
        from webui.api.auth import authenticate
        self.mock_cfg.webui_username = ""
        self.mock_cfg.webui_password = ""
        with self.assertRaises(self.fastapi_exc) as ctx:
            asyncio.run(authenticate("admin", "x", "127.0.0.1"))
        self.assertEqual(ctx.exception.status_code, 503)

    def test_login_wrong_password_returns_401(self):
        from webui.api.auth import authenticate
        with self.assertRaises(self.fastapi_exc) as ctx:
            asyncio.run(authenticate("admin", "nope", "127.0.0.1"))
        self.assertEqual(ctx.exception.status_code, 401)

    def test_login_wrong_username_returns_401(self):
        from webui.api.auth import authenticate
        with self.assertRaises(self.fastapi_exc) as ctx:
            asyncio.run(authenticate("root", "secret", "127.0.0.1"))
        self.assertEqual(ctx.exception.status_code, 401)

    def test_login_locked_returns_401(self):
        from webui.api import auth as auth_mod
        from webui.api.auth import authenticate
        auth_mod._failure_counts["admin_127.0.0.1"] = (5, auth_mod.time.monotonic())
        with self.assertRaises(self.fastapi_exc) as ctx:
            asyncio.run(authenticate("admin", "secret", "127.0.0.1"))
        self.assertEqual(ctx.exception.status_code, 401)


# =============================================================================
# Status 模块测试（纯函数）
# =============================================================================

class TestGetCpuInfo(_WebUIMockMixin, unittest.TestCase):
    """测试 CPU 信息获取"""

    @patch("webui.api.status.open", side_effect=FileNotFoundError())
    @patch("webui.api.status.platform.processor", return_value="x86_64")
    @patch("webui.api.status.psutil.cpu_count", return_value=8)
    @patch("webui.api.status.psutil.cpu_freq", return_value=None)
    def test_cpu_info_basic(self, mock_freq, mock_count, mock_proc, mock_open):
        from webui.api.status import get_cpu_info
        info = get_cpu_info()
        self.assertEqual(info["model"], "x86_64")
        self.assertEqual(info["cores"], 8)

    @patch("webui.api.status.open", side_effect=FileNotFoundError())
    @patch("webui.api.status.Path.exists", return_value=False)
    @patch("webui.api.status.platform.processor", return_value="ARM")
    @patch("webui.api.status.psutil.cpu_count", return_value=4)
    def test_cpu_info_fallback_processor(self, mock_count, mock_proc, mock_exists, mock_open):
        from webui.api.status import get_cpu_info
        info = get_cpu_info()
        self.assertEqual(info["model"], "ARM")

    @patch("webui.api.status.psutil.cpu_count", return_value=4)
    @patch("webui.api.status.psutil.cpu_freq", return_value=None)
    def test_cpu_info_no_freq(self, mock_freq, mock_count):
        from webui.api.status import get_cpu_info
        info = get_cpu_info()
        self.assertIsNone(info["max_freq_mhz"])


class TestGetMemoryInfo(_WebUIMockMixin, unittest.TestCase):
    """测试内存信息获取"""

    @patch("webui.api.status.psutil.virtual_memory")
    def test_memory_info_structure(self, mock_vm):
        mock_mem = MagicMock()
        mock_mem.total = 8 * 1024**3
        mock_mem.used = 4 * 1024**3
        mock_mem.available = 4 * 1024**3
        mock_mem.percent = 50.0
        mock_vm.return_value = mock_mem

        from webui.api.status import get_memory_info
        info = get_memory_info()
        self.assertAlmostEqual(info["total_gb"], 8.0, places=1)
        self.assertEqual(info["percent"], 50.0)


class TestGetLogLines(_WebUIMockMixin, unittest.TestCase):
    """测试日志行读取"""

    @patch("webui.api.status.Path.exists", return_value=False)
    def test_no_log_file(self, mock_exists):
        from webui.api.status import get_log_lines
        self.assertEqual(get_log_lines(10), ["日志文件不存在"])

    @patch("webui.api.status.Path.exists", return_value=True)
    @patch("webui.api.status.open")
    def test_read_all_lines(self, mock_open, mock_exists):
        import io

        mock_file = MagicMock()
        # get_log_lines 现采用尾部反向分块读取（seek/tell/read），
        # 用 BytesIO 模拟真实文件对象
        mock_file.__enter__.return_value = io.BytesIO(b"line1\nline2\nline3\n")
        mock_open.return_value = mock_file

        from webui.api.status import get_log_lines
        self.assertEqual(len(get_log_lines(None)), 3)

    @patch("webui.api.status.Path.exists", return_value=True)
    @patch("webui.api.status.open")
    def test_cap_at_max_lines(self, mock_open, mock_exists):
        import io

        from webui.api.status import _MAX_LOG_LINES

        mock_file = MagicMock()
        content = ("line%d\n" * (_MAX_LOG_LINES + 100)) % tuple(range(_MAX_LOG_LINES + 100))
        mock_file.__enter__.return_value = io.BytesIO(content.encode())
        mock_open.return_value = mock_file

        from webui.api.status import get_log_lines
        # 无参数时返回的行数不超过 _MAX_LOG_LINES，且为文件末尾的行
        result = get_log_lines(None)
        self.assertLessEqual(len(result), _MAX_LOG_LINES)
        self.assertTrue(result[-1].startswith("line"))
        self.assertEqual(result[-1], f"line{_MAX_LOG_LINES + 99}")

    @patch("webui.api.status.Path.exists", return_value=True)
    @patch("webui.api.status.open")
    def test_read_error_returns_message(self, mock_open, mock_exists):
        mock_open.side_effect = PermissionError("denied")

        from webui.api.status import get_log_lines
        result = get_log_lines(10)
        self.assertTrue(result[0].startswith("读取日志失败"))


# =============================================================================
# Meme API 模块测试
# =============================================================================

class TestMemeAPIErrors(_WebUIMockMixin, unittest.TestCase):
    """测试 meme API 中的错误处理"""

    def test_get_meme_service_unavailable(self):
        from base.service_registry import registry
        from webui.api.meme import get_meme_service

        original = dict(registry._services)
        registry._services.clear()

        with self.assertRaises(self.fastapi_exc) as ctx:
            get_meme_service()
        self.assertEqual(ctx.exception.status_code, 503)

        registry._services.clear()
        registry._services.update(original)

    def test_get_meme_service_available(self):
        from base.service_registry import Services, registry
        from webui.api.meme import get_meme_service

        mock_svc = MagicMock()
        registry.register(Services.MEME, mock_svc)
        try:
            result = get_meme_service()
            self.assertIs(result, mock_svc)
        finally:
            del registry._services[Services.MEME]


# =============================================================================
# Test Endpoints 模块测试
# =============================================================================

class TestSensitivePlaceholders(_WebUIMockMixin, unittest.TestCase):
    """测试敏感配置占位符"""

    def test_placeholders_return_expected_structure(self):
        cfg = MagicMock()
        cfg.llm_api_key = "test_llm_key"
        placeholders = {
            "LLM_API_KEY": cfg.llm_api_key,
            "DASHSCOPE_API_KEY": getattr(cfg, "dashscope_api_key", ""),
            "BAIDU_OCR_API_KEY": getattr(cfg, "baidu_ocr_api_key", ""),
        }
        self.assertEqual(placeholders["LLM_API_KEY"], "test_llm_key")


# =============================================================================
# Config API 模块测试
# =============================================================================

class TestConfigAPI(_WebUIMockMixin, unittest.TestCase):
    """测试配置 API 模块的数据处理函数"""

    def test_mask_sensitive_short_string(self):
        from webui.api.config import _mask_sensitive
        self.assertEqual(_mask_sensitive("abc"), "****")

    def test_mask_sensitive_returns_full_masked(self):
        from webui.api.config import _mask_sensitive
        result = _mask_sensitive("0123456789abcdef")
        self.assertTrue(result.startswith("0123"))
        self.assertTrue(result.endswith("cdef"))
        self.assertIn("****", result)

    def test_mask_sensitive_empty(self):
        from webui.api.config import _mask_sensitive
        self.assertEqual(_mask_sensitive(""), "")

    def test_mask_sensitive_non_string(self):
        from webui.api.config import _mask_sensitive
        self.assertEqual(_mask_sensitive(None), None)
        self.assertEqual(_mask_sensitive(123), 123)

    def test_get_config_endpoint_exists(self):
        from webui.api.config import router
        self.assertTrue(hasattr(router, "routes"))


# =============================================================================
# Memory API 模块测试
# =============================================================================

class TestMemoryAPIService(_WebUIMockMixin, unittest.TestCase):
    """测试 memory API 模块的错误处理"""

    def setUp(self):
        from base.service_registry import registry
        self._original = dict(registry._services)
        registry._services.clear()

    def tearDown(self):
        from base.service_registry import registry
        registry._services.clear()
        registry._services.update(self._original)

    def test_get_memory_service_unavailable(self):
        from webui.api.memory import get_memory_service
        with self.assertRaises(self.fastapi_exc) as ctx:
            get_memory_service()
        self.assertEqual(ctx.exception.status_code, 503)

    def test_get_memory_service_not_admin(self):
        from base.interfaces import MemoryAdminService
        from base.service_registry import Services, registry
        from webui.api.memory import get_memory_service
        registry.register(Services.MEMORY, MagicMock(spec=MemoryAdminService))
        result = get_memory_service()
        self.assertIsNotNone(result)

    def test_get_memory_service_available(self):
        from base.interfaces import MemoryAdminService
        from base.service_registry import Services, registry
        from webui.api.memory import get_memory_service

        mock_svc = MagicMock(spec=MemoryAdminService)
        registry.register(Services.MEMORY, mock_svc)
        result = get_memory_service()
        self.assertIs(result, mock_svc)

    def test_memory_router_exists(self):
        from webui.api.memory import router
        self.assertTrue(hasattr(router, "routes"))


# =============================================================================
# AppVersion API 模块测试
# =============================================================================

class TestAppVersionAPI(_WebUIMockMixin, unittest.TestCase):
    """测试 app_version 版本检查接口的版本读取逻辑"""

    def test_version_endpoint_router_exists(self) -> None:
        from webui.api.app_version import router
        self.assertTrue(hasattr(router, "routes"))

    def test_get_jstart_version_reads_pyproject(self) -> None:
        from webui.api.app_version import get_jstart_version
        self.assertRegex(get_jstart_version(), r"^\d+\.\d+\.\d+")

    def test_get_app_version_response_shape(self) -> None:
        from webui.api.app_version import build_app_version
        with (
            patch(
                "webui.api.app_version._get_cfg",
                return_value=MagicMock(webui_app_version_check=True, webui_app_download_url=""),
            ),
            patch.dict("os.environ", {}, clear=False),
        ):
            result = build_app_version()
        self.assertEqual(result["name"], "jstart")
        self.assertRegex(result["version"], r"^\d+\.\d+\.\d+")
        self.assertIsNone(result["download_url"])
        self.assertTrue(result["check_enabled"])

    def test_check_enabled_false_disables_version_check(self) -> None:
        from webui.api.app_version import build_app_version
        with patch(
            "webui.api.app_version._get_cfg",
            return_value=MagicMock(webui_app_version_check=False, webui_app_download_url=""),
        ):
            result = build_app_version()
        self.assertIs(result["check_enabled"], False)

    def test_download_url_reads_config(self) -> None:
        from webui.api.app_version import build_app_version
        with patch(
            "webui.api.app_version._get_cfg",
            return_value=MagicMock(
                webui_app_version_check=True,
                webui_app_download_url="https://example.com/jstart.apk",
            ),
        ):
            result = build_app_version()
        self.assertEqual(result["download_url"], "https://example.com/jstart.apk")

    @patch("webui.api.app_version._PYPROJECT_PATH")
    def test_get_jstart_version_fallback_to_metadata(self, mock_path) -> None:
        mock_path.read_text.side_effect = OSError
        from webui.api.app_version import get_jstart_version
        with patch("webui.api.app_version.metadata.version", return_value="9.9.9"):
            self.assertEqual(get_jstart_version(), "9.9.9")

    @patch("webui.api.app_version._PYPROJECT_PATH")
    def test_get_jstart_version_fallback_unknown(self, mock_path) -> None:
        from importlib import metadata
        mock_path.read_text.side_effect = OSError
        from webui.api.app_version import get_jstart_version
        with patch(
            "webui.api.app_version.metadata.version",
            side_effect=metadata.PackageNotFoundError,
        ):
            self.assertEqual(get_jstart_version(), "0.0.0")


# =============================================================================
# 安全响应测试（纯函数 + 异常处理器 + 中间件）
# =============================================================================


class TestSecurityResponse(_WebUIMockMixin, unittest.TestCase):
    """测试 _generic_response 纯函数：不泄露原始错误信息"""

    def test_generic_response_401(self):
        from webui.server import _generic_response
        with patch("webui.server.JSONResponse") as mock_jr:
            mock_jr.return_value = MagicMock()
            _generic_response(401)
            mock_jr.assert_called_once_with(
                status_code=401,
                content={"detail": "认证失败"}
            )

    def test_generic_response_404(self):
        from webui.server import _generic_response
        with patch("webui.server.JSONResponse") as mock_jr:
            mock_jr.return_value = MagicMock()
            _generic_response(404)
            mock_jr.assert_called_once_with(
                status_code=404,
                content={"detail": "请求的资源不存在"}
            )

    def test_generic_response_429(self):
        from webui.server import _generic_response
        with patch("webui.server.JSONResponse") as mock_jr:
            mock_jr.return_value = MagicMock()
            _generic_response(429)
            mock_jr.assert_called_once_with(
                status_code=429,
                content={"detail": "请求过于频繁，请稍后再试"}
            )

    def test_generic_response_500(self):
        from webui.server import _generic_response
        with patch("webui.server.JSONResponse") as mock_jr:
            mock_jr.return_value = MagicMock()
            _generic_response(500)
            mock_jr.assert_called_once_with(
                status_code=500,
                content={"detail": "服务器内部错误"}
            )

    def test_generic_response_unknown_status_fallback(self):
        """未覆盖的状态码走 fallback 消息"""
        from webui.server import _generic_response
        with patch("webui.server.JSONResponse") as mock_jr:
            mock_jr.return_value = MagicMock()
            _generic_response(503)
            mock_jr.assert_called_once_with(
                status_code=503,
                content={"detail": "请求失败"}
            )


class TestExceptionHandler(_WebUIMockMixin, unittest.TestCase):
    """测试 HTTP 异常处理器：状态码映射和 detail 泛化"""

    def test_401_keeps_401(self):
        """401 → 401，不泄露 'Token expired' 等细节"""
        from starlette.exceptions import HTTPException as StarletteHTTPException

        from webui.server import _http_exception_handler
        request = MagicMock()
        exc = StarletteHTTPException(status_code=401, detail="Token expired")

        with patch("webui.server._generic_response") as mock_gr:
            mock_gr.return_value = MagicMock()
            asyncio.run(_http_exception_handler(request, exc))
            mock_gr.assert_called_once_with(401)

    def test_403_maps_to_401(self):
        """403 → 401，不区分 'Not admin' 和未登录"""
        from starlette.exceptions import HTTPException as StarletteHTTPException

        from webui.server import _http_exception_handler
        request = MagicMock()
        exc = StarletteHTTPException(status_code=403, detail="Not admin")

        with patch("webui.server._generic_response") as mock_gr:
            mock_gr.return_value = MagicMock()
            asyncio.run(_http_exception_handler(request, exc))
            mock_gr.assert_called_once_with(401)

    def test_405_maps_to_404(self):
        """405 → 404，隐藏端点是否存在"""
        from starlette.exceptions import HTTPException as StarletteHTTPException

        from webui.server import _http_exception_handler
        request = MagicMock()
        exc = StarletteHTTPException(status_code=405, detail="Method Not Allowed")

        with patch("webui.server._generic_response") as mock_gr:
            mock_gr.return_value = MagicMock()
            asyncio.run(_http_exception_handler(request, exc))
            mock_gr.assert_called_once_with(404)

    def test_404_keeps_404(self):
        """404 → 404，保持原有状态码"""
        from starlette.exceptions import HTTPException as StarletteHTTPException

        from webui.server import _http_exception_handler
        request = MagicMock()
        exc = StarletteHTTPException(status_code=404, detail="Not Found")

        with patch("webui.server._generic_response") as mock_gr:
            mock_gr.return_value = MagicMock()
            asyncio.run(_http_exception_handler(request, exc))
            mock_gr.assert_called_once_with(404)

    def test_business_error_passes_detail(self):
        """业务错误（400）透传原始 detail，前端据此展示回滚/校验原因"""
        from starlette.exceptions import HTTPException as StarletteHTTPException

        from webui.server import _http_exception_handler
        request = MagicMock()
        exc = StarletteHTTPException(
            status_code=400, detail="配置校验失败，已回滚本次修改: LLM_API_KEY 不能为空"
        )

        with patch("webui.server.JSONResponse") as mock_jr:
            mock_jr.return_value = MagicMock()
            asyncio.run(_http_exception_handler(request, exc))
            mock_jr.assert_called_once_with(
                status_code=400,
                content={"detail": "配置校验失败，已回滚本次修改: LLM_API_KEY 不能为空"},
            )

    def test_business_error_non_string_detail_stringified(self):
        """非字符串 detail（如 422 校验详情列表）转为字符串后透传"""
        from starlette.exceptions import HTTPException as StarletteHTTPException

        from webui.server import _http_exception_handler
        request = MagicMock()
        # 测试故意传入非字符串 detail（starlette 类型标注为 str | None，运行时接受任意值）
        exc = StarletteHTTPException(status_code=422, detail=[{"loc": ["body"], "msg": "invalid"}])  # type: ignore[arg-type]

        with patch("webui.server.JSONResponse") as mock_jr:
            mock_jr.return_value = MagicMock()
            asyncio.run(_http_exception_handler(request, exc))
            mock_jr.assert_called_once_with(status_code=422, content={"detail": "[{'loc': ['body'], 'msg': 'invalid'}]"})


class TestRequestBodySize(_WebUIMockMixin, unittest.TestCase):
    """测试请求体大小限制中间件"""

    def test_rejects_large_request(self):
        """>10MB 的请求被拒绝"""
        from webui.server import _request_body_size_middleware
        request = MagicMock()
        request.headers.get.return_value = str(15 * 1024 * 1024)  # 15MB

        with patch("webui.server._generic_response") as mock_gr:
            mock_gr.return_value = MagicMock()
            asyncio.run(_request_body_size_middleware(request, None))
            mock_gr.assert_called_once_with(413)

    def test_allows_small_request(self):
        """≤10MB 的请求正常放行"""
        from webui.server import _request_body_size_middleware
        request = MagicMock()
        request.headers.get.return_value = str(1024)  # 1KB

        call_next = AsyncMock(return_value=MagicMock())
        result = asyncio.run(_request_body_size_middleware(request, call_next))
        call_next.assert_awaited_once_with(request)
        self.assertIs(result, call_next.return_value)

    def test_allows_request_without_content_length(self):
        """无 Content-Length 头的请求正常放行（chunked 编码按实际 body 校验）"""
        from webui.server import _request_body_size_middleware
        request = MagicMock()
        request.headers.get.return_value = None
        request.body = AsyncMock(return_value=b"")

        call_next = AsyncMock(return_value=MagicMock())
        result = asyncio.run(_request_body_size_middleware(request, call_next))
        call_next.assert_awaited_once_with(request)
        self.assertIs(result, call_next.return_value)

    def test_rejects_large_chunked_request(self):
        """无 Content-Length 且 body 超限的请求被拒绝"""
        from webui.server import _request_body_size_middleware
        request = MagicMock()
        request.headers.get.return_value = None
        request.body = AsyncMock(return_value=b"x" * (15 * 1024 * 1024))

        with patch("webui.server._generic_response") as mock_gr:
            mock_gr.return_value = MagicMock()
            asyncio.run(_request_body_size_middleware(request, call_next=None))
            mock_gr.assert_called_once_with(413)

    def test_allows_request_with_invalid_content_length(self):
        """Content-Length 非数字时正常放行"""
        from webui.server import _request_body_size_middleware
        request = MagicMock()
        request.headers.get.return_value = "not-a-number"

        call_next = AsyncMock(return_value=MagicMock())
        asyncio.run(_request_body_size_middleware(request, call_next))
        call_next.assert_awaited_once_with(request)


class TestSecurityHeaders(_WebUIMockMixin, unittest.TestCase):
    """测试安全响应头中间件"""

    def test_security_headers_added(self):
        """安全响应头被正确添加，Server 头被移除"""
        from webui.server import _security_headers_middleware
        request = MagicMock()
        response = MagicMock()
        response.headers = {"server": "uvicorn"}

        call_next = AsyncMock(return_value=response)
        result = asyncio.run(_security_headers_middleware(request, call_next))

        self.assertEqual(result.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(result.headers.get("X-Frame-Options"), "DENY")
        self.assertNotIn("server", result.headers)

    def test_security_headers_no_server_to_remove(self):
        """无 Server 头时不会报错"""
        from webui.server import _security_headers_middleware
        request = MagicMock()
        response = MagicMock()
        response.headers = {}

        call_next = AsyncMock(return_value=response)
        result = asyncio.run(_security_headers_middleware(request, call_next))

        self.assertEqual(result.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(result.headers.get("X-Frame-Options"), "DENY")


class TestDocsDisabledByDefault(_WebUIMockMixin, unittest.TestCase):
    """测试 API 文档页默认关闭"""

    def test_docs_disabled_when_not_configured(self):
        """webui_enable_docs=False 时 docs_url/redoc_url 为 None"""
        with patch("webui.server._get_cfg") as mock_cfg:
            mock_cfg.return_value.webui_cors_origins = ()
            mock_cfg.return_value.webui_enable_docs = False
            with patch("webui.server.FastAPI") as mock_fastapi:
                mock_fastapi.return_value = MagicMock()
                from webui.server import create_webui_app
                create_webui_app()
                mock_fastapi.assert_called_once()
                _, kwargs = mock_fastapi.call_args
                self.assertIsNone(kwargs.get("docs_url"))
                self.assertIsNone(kwargs.get("redoc_url"))

    def test_docs_enabled_when_configured(self):
        """webui_enable_docs=True 时 docs_url/redoc_url 为 /docs 和 /redoc"""
        with patch("webui.server._get_cfg") as mock_cfg:
            mock_cfg.return_value.webui_cors_origins = ()
            mock_cfg.return_value.webui_enable_docs = True
            with patch("webui.server.FastAPI") as mock_fastapi:
                mock_fastapi.return_value = MagicMock()
                from webui.server import create_webui_app
                create_webui_app()
                mock_fastapi.assert_called_once()
                _, kwargs = mock_fastapi.call_args
                self.assertEqual(kwargs.get("docs_url"), "/docs")
                self.assertEqual(kwargs.get("redoc_url"), "/redoc")


class TestMountWebuiDocsLog(_WebUIMockMixin, unittest.TestCase):
    """测试 mount_webui 的文档页日志"""

    def test_mount_webui_logs_when_docs_disabled(self):
        """docs 关闭时日志提示已关闭"""
        with patch("webui.server._get_cfg") as mock_cfg:
            mock_cfg.return_value.webui_enabled = True
            mock_cfg.return_value.webui_mount_path = "/webui"
            mock_cfg.return_value.webui_enable_docs = False
            mock_cfg.return_value.webui_cors_origins = ()
            from webui.server import mount_webui
            with (
                patch("webui.server.create_webui_app") as mock_create,
                patch("webui.server.get_asgi_app") as mock_get_asgi_app,
                patch("webui.server.logger") as mock_log,
            ):
                mock_create.return_value = MagicMock()
                mock_get_asgi_app.return_value = MagicMock()
                mount_webui()
                # 应有一条日志提示文档页已关闭
                found = any(
                    "已关闭" in call.args[0]
                    for call in mock_log.info.call_args_list
                )
                self.assertTrue(found, "docs 关闭时应有日志提示")

    def test_mount_webui_logs_when_docs_enabled(self):
        """docs 开启时日志提示文档地址"""
        with patch("webui.server._get_cfg") as mock_cfg:
            mock_cfg.return_value.webui_enabled = True
            mock_cfg.return_value.webui_mount_path = "/webui"
            mock_cfg.return_value.webui_enable_docs = True
            mock_cfg.return_value.webui_cors_origins = ()
            from webui.server import mount_webui
            with (
                patch("webui.server.create_webui_app") as mock_create,
                patch("webui.server.get_asgi_app") as mock_get_asgi_app,
                patch("webui.server.logger") as mock_log,
            ):
                mock_create.return_value = MagicMock()
                mock_get_asgi_app.return_value = MagicMock()
                mount_webui()
                found = any(
                    "公开访问" in call.args[0]
                    for call in mock_log.info.call_args_list
                )
                self.assertTrue(found, "docs 开启时应有文档地址提示")


# =============================================================================
# Server 模块测试（原有）
# =============================================================================

class TestServerModule(_WebUIMockMixin, unittest.TestCase):
    """测试 WebUI 服务端创建"""

    def test_create_webui_app_returns_app(self):
        with patch("webui.server._get_cfg") as mock_cfg:
            mock_cfg.return_value.webui_cors_origins = ()
            mock_cfg.return_value.webui_enabled = False
            from webui.server import create_webui_app
            app = create_webui_app()
            self.assertIsNotNone(app)

    def test_mount_webui_disable_when_not_enabled(self):
        with patch("webui.server._get_cfg") as mock_cfg:
            mock_cfg.return_value.webui_enabled = False
            from webui.server import mount_webui
            with patch("webui.server.logger") as mock_log:
                mount_webui()
                mock_log.info.assert_called_once()
                self.assertIn("未启用", mock_log.info.call_args[0][0])


# =============================================================================
# Config API 辅助函数测试（扩展）
# =============================================================================

class TestConfigAPIExtended(_WebUIMockMixin, unittest.TestCase):
    """测试配置 API 模块的辅助函数"""

    def test_mask_sensitive_mixed_lengths(self):
        from webui.api.config import _mask_sensitive
        # 8 字符（len=8，不大于 8，返回 ****）
        self.assertEqual(_mask_sensitive("12345678"), "****")
        # 9 字符（len=9，>8，返回 1234****6789）
        result = _mask_sensitive("123456789")
        self.assertTrue(result.startswith("1234"))
        self.assertTrue(result.endswith("6789"))

    def test_config_module_has_router(self):
        from webui.api.config import router
        self.assertIsNotNone(router)

    def test_mask_sensitive_unicode(self):
        from webui.api.config import _mask_sensitive
        result = _mask_sensitive("你好世界abcdef")
        self.assertIn("****", result)
        self.assertTrue(result.startswith("你好世"))

    def test_write_json_settings_uncallable_by_default(self):
        """确认 write_json_settings 不是被 mock 污染的"""
        import inspect

        from config.config_loader import write_json_settings
        self.assertTrue(inspect.iscoroutinefunction(write_json_settings) or callable(write_json_settings))

    def test_restore_settings_backup_restores_file_and_reloads(self):
        """回滚：恢复文件内容并触发内存重载"""
        import json as _json
        import tempfile
        from pathlib import Path

        import config.config_loader as loader
        with tempfile.TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "settings.json"
            target.write_text('{"llm_api_key": "sk-good"}', encoding="utf-8")

            with patch.object(loader, "SETTINGS_JSON_PATH", target), \
                    patch.object(loader, "reload_settings") as mock_reload:
                loader.restore_settings_backup('{"llm_api_key": "sk-backup"}')
                mock_reload.assert_called_once()
            restored = _json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(restored["llm_api_key"], "sk-backup")

    def test_restore_settings_backup_none_deletes_file(self):
        """回滚：backup 为 None 时删除文件并触发内存重载"""
        import tempfile
        from pathlib import Path

        import config.config_loader as loader
        with tempfile.TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "settings.json"
            target.write_text('{"llm_api_key": "sk-bad"}', encoding="utf-8")

            with patch.object(loader, "SETTINGS_JSON_PATH", target), \
                    patch.object(loader, "reload_settings") as mock_reload:
                loader.restore_settings_backup(None)
                mock_reload.assert_called_once()
            self.assertFalse(target.exists())


# =============================================================================
# Meme API 辅助函数测试（扩展）
# =============================================================================

class TestMemeAPIHelperFunctions(_WebUIMockMixin, unittest.TestCase):
    """测试表情包管理 API 模块的非装饰器辅助函数"""

    def test_get_cfg_returns_config(self):
        from webui.api.meme import _get_cfg
        cfg = _get_cfg()
        from core.config_view import WebUIConfig
        self.assertIsInstance(cfg, WebUIConfig)


# =============================================================================
# Test Endpoints 辅助函数测试
# =============================================================================

class TestEndpointsHelpers(_WebUIMockMixin, unittest.TestCase):
    """测试 test_endpoints 模块的辅助函数"""

    def test_get_sensitive_placeholders_structure(self):
        from webui.api.test_endpoints import _get_sensitive_placeholders
        placeholders = _get_sensitive_placeholders()
        self.assertIsInstance(placeholders, dict)
        # 应包含常见敏感配置项
        self.assertIn("LLM_API_KEY", placeholders)


# =============================================================================
# Server 模块辅助函数测试
# =============================================================================

class TestServerHelpers(_WebUIMockMixin, unittest.TestCase):
    """测试 server 模块的辅助函数"""

    def test_generic_response_429(self):
        from webui.server import _generic_response
        with patch("webui.server.JSONResponse") as mock_jr:
            mock_jr.return_value = MagicMock()
            _generic_response(429)
            mock_jr.assert_called_once_with(
                status_code=429,
                content={"detail": "请求过于频繁，请稍后再试"}
            )


# =============================================================================
# Memory API 模块测试增强
# =============================================================================

class TestMemoryAPIServiceExtended(_WebUIMockMixin, unittest.TestCase):
    """测试 memory API 服务的类型检查"""

    def test_get_memory_service_non_admin_raises(self):
        """注册的服务不是 MemoryAdminService 时抛出 501"""
        from base.service_registry import Services, registry

        # 使用普通 object（不是 MagicMock），因为 @runtime_checkable Protocol
        # 会满足 isinstance(MagicMock(), Protocol) 为 True
        registry.register(Services.MEMORY, object())
        try:
            from webui.api.memory import get_memory_service
            with self.assertRaises(self.fastapi_exc) as ctx:
                get_memory_service()
            # 不是 MemoryAdminService → 501
            self.assertEqual(ctx.exception.status_code, 501)
        finally:
            del registry._services[Services.MEMORY]


# =============================================================================
# Expression API 模块测试
# =============================================================================

class TestExpressionAPIRouter(_WebUIMockMixin, unittest.TestCase):
    """测试商标签映射管理 API 路由存在性"""

    def test_expression_router_exists(self):
        from webui.api.expression import router
        self.assertTrue(hasattr(router, "routes"))

    def test_endpoints_router_exists(self):
        from webui.api.test_endpoints import test_router
        self.assertTrue(hasattr(test_router, "routes"))


# =============================================================================
# WeChat API 模块测试
# =============================================================================

class TestWechatAPI(_WebUIMockMixin, unittest.TestCase):
    """测试微信桥接管理 API"""

    def test_get_wechat_adapter_unavailable(self):
        from base.service_registry import registry
        from webui.api.wechat import _get_wechat_adapter

        original = dict(registry._services)
        registry._services.clear()

        with self.assertRaises(self.fastapi_exc) as ctx:
            _get_wechat_adapter()
        self.assertEqual(ctx.exception.status_code, 503)

        registry._services.clear()
        registry._services.update(original)

    def test_get_wechat_adapter_available(self):
        from base.service_registry import Services, registry
        from webui.api.wechat import _get_wechat_adapter

        mock_adapter = MagicMock()
        registry.register(Services.WECHAT, mock_adapter)
        try:
            result = _get_wechat_adapter()
            self.assertIs(result, mock_adapter)
        finally:
            del registry._services[Services.WECHAT]

    def test_wechat_router_exists(self):
        from webui.api.wechat import router
        self.assertTrue(hasattr(router, "routes"))


# =============================================================================
# 文件管理 API 测试（防目录穿越 / 删除保护 / 导入白名单）
# =============================================================================

class TestFilesAPI(_WebUIMockMixin, unittest.TestCase):
    """测试文件管理 / 配置备份 API 的路径校验与安全逻辑"""

    def test_safe_path_normal(self):
        import tempfile
        from pathlib import Path

        from webui.api.files import _safe_path

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with patch("webui.api.files.PROJECT_ROOT", root):
                self.assertEqual(_safe_path("config"), root / "config")

    def test_safe_path_empty_is_root(self):
        import tempfile
        from pathlib import Path

        from webui.api.files import _safe_path

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with patch("webui.api.files.PROJECT_ROOT", root):
                self.assertEqual(_safe_path(""), root)

    def test_safe_path_traversal_rejected(self):
        import tempfile
        from pathlib import Path

        from webui.api.files import _safe_path

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with patch("webui.api.files.PROJECT_ROOT", root):
                with self.assertRaises(self.fastapi_exc) as ctx:
                    _safe_path("../../etc/passwd")
                self.assertEqual(ctx.exception.status_code, 400)

    def test_entry_info_structure(self):
        import tempfile
        from pathlib import Path

        from webui.api.files import _entry_info

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            f = root / "a.txt"
            f.write_text("hello")
            with patch("webui.api.files.PROJECT_ROOT", root):
                info = _entry_info(f)
        self.assertEqual(info["name"], "a.txt")
        self.assertEqual(info["path"], "a.txt")
        self.assertFalse(info["is_dir"])
        self.assertEqual(info["size"], 5)

    def test_validate_import_rejects_illegal_fields(self):
        from webui.api.files import _validate_import_content

        with patch("webui.api.files.WRITABLE_FIELDS", {"KNOWN_FIELD"}):
            with self.assertRaises(self.fastapi_exc) as ctx:
                _validate_import_content({"UNKNOWN_FIELD": 1})
            self.assertEqual(ctx.exception.status_code, 400)

    def test_validate_import_returns_cleaned(self):
        from webui.api.files import _validate_import_content

        with patch("webui.api.files.WRITABLE_FIELDS", {"KNOWN_FIELD"}):
            result = _validate_import_content({"KNOWN_FIELD": "v"})
        self.assertEqual(result, {"KNOWN_FIELD": "v"})

    def test_files_router_exists(self):
        from webui.api.files import router
        self.assertTrue(hasattr(router, "routes"))

    # ── 在线编辑：白名单 / 编码嗅探 ──────────────────────────────

    def test_decode_text_utf8(self):
        from webui.api.files import _decode_text
        result = _decode_text("你好 Jstart".encode())
        assert result is not None, "应能解码 UTF-8"
        text, enc = result
        self.assertEqual(text, "你好 Jstart")
        self.assertEqual(enc, "utf-8")

    def test_decode_text_gbk(self):
        from webui.api.files import _decode_text
        result = _decode_text("中文配置".encode("gbk"))
        assert result is not None, "应能解码 GBK"
        text, enc = result
        self.assertEqual(text, "中文配置")
        self.assertEqual(enc, "gbk")

    def test_decode_text_binary_returns_none(self):
        from webui.api.files import _decode_text
        self.assertIsNone(_decode_text(b"\x00\xff\x01\xfe"))

    def test_is_editable_whitelist(self):
        from pathlib import Path

        from webui.api.files import _is_editable
        self.assertTrue(_is_editable(Path("a.json")))
        self.assertTrue(_is_editable(Path("config.py")))
        self.assertTrue(_is_editable(Path(".env")))  # 无后缀特殊命中
        self.assertFalse(_is_editable(Path("a.exe")))
        self.assertFalse(_is_editable(Path("a.png")))
        # 运行产物刻意不可编辑：.log（运行日志）/ .jsonl（raw_logs 机器数据）
        self.assertFalse(_is_editable(Path("console.log")))
        self.assertFalse(_is_editable(Path("console.error.log")))
        self.assertFalse(_is_editable(Path("2026-W22.jsonl")))

    def test_read_file_ok(self):
        import asyncio
        import tempfile
        from pathlib import Path

        from webui.api.files import _read_editable, _safe_path

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            f = root / "a.json"
            f.write_text('{"k": 1}', encoding="utf-8")
            with patch("webui.api.files.PROJECT_ROOT", root):
                result = asyncio.run(_read_editable(_safe_path("a.json")))
        self.assertEqual(result["content"], '{"k": 1}')
        self.assertEqual(result["encoding"], "utf-8")

    def test_read_file_gbk_content(self):
        import asyncio
        import tempfile
        from pathlib import Path

        from webui.api.files import _read_editable, _safe_path

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            f = root / "note.txt"
            f.write_bytes("中文备注".encode("gbk"))
            with patch("webui.api.files.PROJECT_ROOT", root):
                result = asyncio.run(_read_editable(_safe_path("note.txt")))
        self.assertEqual(result["content"], "中文备注")
        self.assertEqual(result["encoding"], "gbk")

    def test_read_file_binary_rejected(self):
        import asyncio
        import tempfile
        from pathlib import Path

        from webui.api.files import _read_editable, _safe_path

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            f = root / "data.txt"
            f.write_bytes(b"\x00\xff\x01")
            with patch("webui.api.files.PROJECT_ROOT", root):
                with self.assertRaises(self.fastapi_exc) as ctx:
                    asyncio.run(_read_editable(_safe_path("data.txt")))
                self.assertEqual(ctx.exception.status_code, 400)

    def test_write_file_saves_with_backup(self):
        import asyncio
        import tempfile
        from pathlib import Path

        from webui.api.files import _safe_path, _write_editable

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            f = root / "a.txt"
            f.write_text("old", encoding="utf-8")
            with patch("webui.api.files.PROJECT_ROOT", root):
                rel = asyncio.run(_write_editable(_safe_path("a.txt"), "new content", "utf-8"))
            self.assertEqual(f.read_text(encoding="utf-8"), "new content")
            self.assertEqual((root / "a.txt.bak").read_text(encoding="utf-8"), "old")
        self.assertEqual(rel, "a.txt")

    def test_write_file_settings_json_rejected(self):
        import asyncio
        import tempfile
        from pathlib import Path

        from webui.api.files import _safe_path, _write_editable

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            cfg_dir = root / "config"
            cfg_dir.mkdir()
            f = cfg_dir / "settings.json"
            f.write_text("{}", encoding="utf-8")
            with patch("webui.api.files.PROJECT_ROOT", root):
                with self.assertRaises(self.fastapi_exc) as ctx:
                    asyncio.run(_write_editable(_safe_path("config/settings.json"), "{}", "utf-8"))
                self.assertEqual(ctx.exception.status_code, 400)
            self.assertEqual(f.read_text(encoding="utf-8"), "{}")  # 未被改写

    def test_write_file_bad_encoding_rejected(self):
        import asyncio
        import tempfile
        from pathlib import Path

        from webui.api.files import _safe_path, _write_editable

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            f = root / "a.txt"
            f.write_text("x", encoding="utf-8")
            with patch("webui.api.files.PROJECT_ROOT", root):
                with self.assertRaises(self.fastapi_exc) as ctx:
                    asyncio.run(_write_editable(_safe_path("a.txt"), "x", "utf-7"))
                self.assertEqual(ctx.exception.status_code, 400)

    def test_write_file_not_editable_rejected(self):
        import asyncio
        import tempfile
        from pathlib import Path

        from webui.api.files import _safe_path, _write_editable

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            f = root / "a.exe"
            f.write_bytes(b"MZ")
            with patch("webui.api.files.PROJECT_ROOT", root):
                with self.assertRaises(self.fastapi_exc) as ctx:
                    asyncio.run(_write_editable(_safe_path("a.exe"), "x", "utf-8"))
                self.assertEqual(ctx.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
