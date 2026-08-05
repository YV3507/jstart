#!/usr/bin/env python3
# tests/utils/test_decorators.py
"""
测试权限检查纯函数测试
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestCheckAdmin(unittest.IsolatedAsyncioTestCase):

    async def test_admin_user_returns_true(self):
        from utils.infra.decorators import check_admin
        with patch("core.config_view.HandlerConfig") as mock_cfg_cls:
            mock_cfg_cls.from_global.return_value.admin_ids = [10001, 10002]
            self.assertTrue(await check_admin(user_id=10001))
            self.assertTrue(await check_admin(user_id=10002))

    async def test_non_admin_returns_false(self):
        from utils.infra.decorators import check_admin
        with patch("core.config_view.HandlerConfig") as mock_cfg_cls:
            mock_cfg_cls.from_global.return_value.admin_ids = [10001]
            self.assertFalse(await check_admin(user_id=99999))

    async def test_non_admin_calls_send_func(self):
        from utils.infra.decorators import check_admin
        with patch("core.config_view.HandlerConfig") as mock_cfg_cls:
            mock_cfg_cls.from_global.return_value.admin_ids = [10001]
            send_func = AsyncMock()
            result = await check_admin(user_id=99999, send_func=send_func)
            self.assertFalse(result)
            send_func.assert_awaited_once()
            self.assertIn("没有权限", send_func.await_args[0][0])  # type: ignore[index]

    async def test_admin_no_send_func_call(self):
        from utils.infra.decorators import check_admin
        with patch("core.config_view.HandlerConfig") as mock_cfg_cls:
            mock_cfg_cls.from_global.return_value.admin_ids = [10001]
            send_func = AsyncMock()
            result = await check_admin(user_id=10001, send_func=send_func)
            self.assertTrue(result)
            send_func.assert_not_awaited()


class TestCheckWhitelist(unittest.IsolatedAsyncioTestCase):

    def _make_cfg(self, group_ids=None, friend_ids=None, mode="whitelist"):
        cfg = MagicMock()
        cfg.allowed_group_ids = group_ids or [100]
        cfg.allowed_friend_ids = friend_ids or [50001]
        cfg.private_chat_list_mode = mode
        return cfg

    async def test_group_in_allowed_list(self):
        from utils.infra.decorators import check_whitelist
        with patch("core.config_view.HandlerConfig") as mock_cfg_cls:
            mock_cfg_cls.from_global.return_value = self._make_cfg()
            self.assertTrue(await check_whitelist(50001, 100, is_group=True))

    async def test_group_not_in_allowed_list(self):
        from utils.infra.decorators import check_whitelist
        with patch("core.config_view.HandlerConfig") as mock_cfg_cls:
            mock_cfg_cls.from_global.return_value = self._make_cfg()
            self.assertFalse(await check_whitelist(50001, 300, is_group=True))

    async def test_private_whitelist_allowed(self):
        from utils.infra.decorators import check_whitelist
        with patch("core.config_view.HandlerConfig") as mock_cfg_cls:
            mock_cfg_cls.from_global.return_value = self._make_cfg()
            self.assertTrue(await check_whitelist(50001, None, is_group=False))

    async def test_private_whitelist_denied(self):
        from utils.infra.decorators import check_whitelist
        with patch("core.config_view.HandlerConfig") as mock_cfg_cls:
            mock_cfg_cls.from_global.return_value = self._make_cfg()
            self.assertFalse(await check_whitelist(99999, None, is_group=False))

    async def test_private_denied_calls_send_func(self):
        from utils.infra.decorators import check_whitelist
        with patch("core.config_view.HandlerConfig") as mock_cfg_cls:
            mock_cfg_cls.from_global.return_value = self._make_cfg()
            send_func = AsyncMock()
            result = await check_whitelist(99999, None, is_group=False, send_func=send_func)
            self.assertFalse(result)
            send_func.assert_awaited_once()

    async def test_private_allowed_no_send_func_call(self):
        from utils.infra.decorators import check_whitelist
        with patch("core.config_view.HandlerConfig") as mock_cfg_cls:
            mock_cfg_cls.from_global.return_value = self._make_cfg()
            send_func = AsyncMock()
            result = await check_whitelist(50001, None, is_group=False, send_func=send_func)
            self.assertTrue(result)
            send_func.assert_not_awaited()


class TestCheckWhitelistBlacklistMode(unittest.IsolatedAsyncioTestCase):

    async def test_blacklisted_user_denied(self):
        from utils.infra.decorators import check_whitelist
        with patch("core.config_view.HandlerConfig") as mock_cfg_cls:
            mock_cfg_cls.from_global.return_value.allowed_group_ids = [100]
            mock_cfg_cls.from_global.return_value.allowed_friend_ids = [99999]
            mock_cfg_cls.from_global.return_value.private_chat_list_mode = "blacklist"
            self.assertFalse(await check_whitelist(99999, None, is_group=False))

    async def test_blacklisted_user_calls_send_func(self):
        from utils.infra.decorators import check_whitelist
        with patch("core.config_view.HandlerConfig") as mock_cfg_cls:
            mock_cfg_cls.from_global.return_value.allowed_group_ids = [100]
            mock_cfg_cls.from_global.return_value.allowed_friend_ids = [99999]
            mock_cfg_cls.from_global.return_value.private_chat_list_mode = "blacklist"
            send_func = AsyncMock()
            result = await check_whitelist(99999, None, is_group=False, send_func=send_func)
            self.assertFalse(result)
            send_func.assert_awaited_once()
            self.assertIn("禁止", send_func.await_args[0][0])  # type: ignore[index]

    async def test_non_blacklisted_user_allowed(self):
        from utils.infra.decorators import check_whitelist
        with patch("core.config_view.HandlerConfig") as mock_cfg_cls:
            mock_cfg_cls.from_global.return_value.allowed_group_ids = [100]
            mock_cfg_cls.from_global.return_value.allowed_friend_ids = [99999]
            mock_cfg_cls.from_global.return_value.private_chat_list_mode = "blacklist"
            self.assertTrue(await check_whitelist(11111, None, is_group=False))


if __name__ == "__main__":
    unittest.main()
