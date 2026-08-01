#!/usr/bin/env python3
# tests/utils/network/test_baidu_auth.py
"""
百度 Token 管理器测试 — mock httpx 调用，不依赖网络
"""

import sys
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestBaiduTokenManager(unittest.IsolatedAsyncioTestCase):
    """测试 BaiduTokenManager 的 token 获取、缓存、刷新逻辑"""

    async def asyncSetUp(self):
        from utils.network.baidu_auth import BaiduTokenManager
        self.manager = BaiduTokenManager(api_key="test_key", secret_key="test_secret")

    def _mock_httpx_response(self, status_code=200, json_data=None):
        mock_resp = MagicMock()
        mock_resp.status_code = status_code
        mock_resp.json.return_value = json_data or {}
        return mock_resp

    async def test_get_token_success(self):
        """正常获取 token"""
        with patch("httpx.AsyncClient") as mock_client:
            client_instance = MagicMock()
            client_instance.__aenter__.return_value = client_instance
            client_instance.get = AsyncMock(return_value=self._mock_httpx_response(
                200, {"access_token": "real_token", "expires_in": 2592000}
            ))
            mock_client.return_value = client_instance

            token = await self.manager.get_token()

        self.assertEqual(token, "real_token")

    async def test_get_token_caches_valid_token(self):
        """有效 token 从缓存返回，不重复请求"""
        self.manager._token = "cached_token"
        self.manager._expire_time = time.time() + 7200  # 2小时后过期

        with patch("httpx.AsyncClient") as mock_client:
            token = await self.manager.get_token()
            mock_client.assert_not_called()

        self.assertEqual(token, "cached_token")

    async def test_get_token_refreshes_expired(self):
        """过期 token 自动刷新"""
        self.manager._token = "old_token"
        self.manager._expire_time = time.time() - 100  # 已过期

        with patch("httpx.AsyncClient") as mock_client:
            client_instance = MagicMock()
            client_instance.__aenter__.return_value = client_instance
            client_instance.get = AsyncMock(return_value=self._mock_httpx_response(
                200, {"access_token": "new_token", "expires_in": 2592000}
            ))
            mock_client.return_value = client_instance

            token = await self.manager.get_token()

        self.assertEqual(token, "new_token")

    async def test_get_token_api_failure(self):
        """API 返回错误（无 access_token）"""
        with patch("httpx.AsyncClient") as mock_client:
            client_instance = MagicMock()
            client_instance.__aenter__.return_value = client_instance
            client_instance.get = AsyncMock(return_value=self._mock_httpx_response(
                200, {"error": "invalid_client"}
            ))
            mock_client.return_value = client_instance

            token = await self.manager.get_token()

        self.assertIsNone(token)

    async def test_get_token_http_exception(self):
        """HTTP 请求异常"""
        with patch("httpx.AsyncClient") as mock_client:
            client_instance = MagicMock()
            client_instance.__aenter__.return_value = client_instance
            client_instance.get = AsyncMock(side_effect=Exception("connection error"))
            mock_client.return_value = client_instance

            token = await self.manager.get_token()

        self.assertIsNone(token)

    async def test_double_check_uses_cached_token(self):
        """双重检查锁：第二个协程应复用第一个协程获取的 token"""
        self.manager._token = "cached_token"
        self.manager._expire_time = time.time() + 7200

        with patch("httpx.AsyncClient") as mock_client:
            async with self.manager._lock:
                token = await self.manager.get_token()

        self.assertEqual(token, "cached_token")
        mock_client.assert_not_called()
