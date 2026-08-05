#!/usr/bin/env python3
# tests/utils/test_throttle.py
"""
测试限流模块 (utils/throttle/throttle.py)

配置依赖：
  is_rate_limited / check_global_rate_limit 通过 _get_cfg() 读取 NetworkConfig。
  测试中 patch _get_cfg 返回 mock NetworkConfig 实例。
"""
import asyncio
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.config_view import NetworkConfig
from utils.infra.cache_registry import clear_all_caches
from utils.throttle.throttle import (
    get_global_requests,
    get_user_limits,
    get_user_locks,
)


class TestUserRateLimit(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        clear_all_caches()
        get_user_limits().clear()
        get_user_locks().clear()

    async def test_rate_limit_allows_requests_up_to_limit(self):
        user_id = 999001
        mock_cfg = NetworkConfig(
            enable_ratelimit=True,
            ratelimit_window=60,
            ratelimit_max_requests=3,
            admin_ratelimit_exemption=False,
            admin_ids=(),
        )
        with patch("utils.throttle.throttle._get_cfg", return_value=mock_cfg):
            for _ in range(3):
                self.assertFalse(await self._is_rate_limited(user_id))
            self.assertTrue(await self._is_rate_limited(user_id))

    async def test_rate_limit_reset_after_window(self):
        user_id = 999002
        mock_cfg = NetworkConfig(
            enable_ratelimit=True,
            ratelimit_window=1,
            ratelimit_max_requests=1,
            admin_ratelimit_exemption=False,
            admin_ids=(),
        )
        with patch("utils.throttle.throttle._get_cfg", return_value=mock_cfg):
            self.assertFalse(await self._is_rate_limited(user_id))
            self.assertTrue(await self._is_rate_limited(user_id))
            await asyncio.sleep(1.1)
            self.assertFalse(await self._is_rate_limited(user_id))

    async def test_admin_exempt_from_rate_limit(self):
        admin_id = 100001
        mock_cfg = NetworkConfig(
            enable_ratelimit=True,
            ratelimit_window=60,
            ratelimit_max_requests=1,
            admin_ratelimit_exemption=True,
            admin_ids=(admin_id,),
        )
        with patch("utils.throttle.throttle._get_cfg", return_value=mock_cfg):
            for _ in range(5):
                self.assertFalse(await self._is_rate_limited(admin_id))

    async def test_rate_limit_disabled(self):
        user_id = 999003
        mock_cfg = NetworkConfig(
            enable_ratelimit=False,
            ratelimit_window=60,
            ratelimit_max_requests=1,
            admin_ratelimit_exemption=False,
            admin_ids=(),
        )
        with patch("utils.throttle.throttle._get_cfg", return_value=mock_cfg):
            for _ in range(10):
                self.assertFalse(await self._is_rate_limited(user_id))

    @staticmethod
    async def _is_rate_limited(user_id):
        from utils.throttle import is_rate_limited
        return await is_rate_limited(user_id)


class TestGlobalRateLimit(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        clear_all_caches()
        get_global_requests().clear()

    async def test_global_limit_allows_and_blocks(self):
        mock_cfg = NetworkConfig(
            global_ratelimit_enable=True,
            global_ratelimit_window=60,
            global_ratelimit_requests=2,
            enable_ratelimit=False,
            ratelimit_window=60,
            ratelimit_max_requests=10,
            admin_ratelimit_exemption=False,
            admin_ids=(),
        )
        with patch("utils.throttle.throttle._get_cfg", return_value=mock_cfg):
            from utils.throttle import check_global_rate_limit
            self.assertTrue(await check_global_rate_limit())
            self.assertTrue(await check_global_rate_limit())
            self.assertFalse(await check_global_rate_limit())

    async def test_global_limit_disabled(self):
        mock_cfg = NetworkConfig(
            global_ratelimit_enable=False,
            global_ratelimit_window=60,
            global_ratelimit_requests=2,
            enable_ratelimit=False,
            ratelimit_window=60,
            ratelimit_max_requests=10,
            admin_ratelimit_exemption=False,
            admin_ids=(),
        )
        with patch("utils.throttle.throttle._get_cfg", return_value=mock_cfg):
            from utils.throttle import check_global_rate_limit
            for _ in range(5):
                self.assertTrue(await check_global_rate_limit())

    async def test_global_limit_reset_after_window(self):
        mock_cfg = NetworkConfig(
            global_ratelimit_enable=True,
            global_ratelimit_window=1,
            global_ratelimit_requests=1,
            enable_ratelimit=False,
            ratelimit_window=60,
            ratelimit_max_requests=10,
            admin_ratelimit_exemption=False,
            admin_ids=(),
        )
        with patch("utils.throttle.throttle._get_cfg", return_value=mock_cfg):
            from utils.throttle import check_global_rate_limit
            self.assertTrue(await check_global_rate_limit())
            self.assertFalse(await check_global_rate_limit())
            await asyncio.sleep(1.1)
            self.assertTrue(await check_global_rate_limit())


if __name__ == "__main__":
    unittest.main()
