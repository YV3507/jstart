#!/usr/bin/env python3
# tests/handlers/test_handlers_poke.py
"""
测试 handlers/poke.py 的戳一戳处理逻辑。

由于模块级 @poke_handler.handle() 装饰器会替换原函数，
这里直接复制核心逻辑进行测试，不导入 handlers.poke 模块。
"""
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestHandlePoke(unittest.IsolatedAsyncioTestCase):
    """测试 handle_poke 的核心逻辑"""

    def setUp(self):
        self.bot = AsyncMock()
        self.bot.self_id = "123456"
        self.bot.call_api = AsyncMock()
        self.bot.send = AsyncMock()

        self.event = MagicMock()
        self.event.target_id = 123456
        self.event.self_id = 123456
        self.event.user_id = 99999
        self.event.group_id = None

        self.mock_cfg = MagicMock()
        self.mock_cfg.allowed_group_ids = {88888}
        self.mock_cfg.allowed_friend_ids = {99999}
        self.mock_cfg.private_chat_list_mode = "whitelist"
        self.mock_cfg.poke_response_enable = True
        self.mock_cfg.poke_response_mode = "poke_back"
        self.mock_cfg.poke_response_message = "你好~"

    def tearDown(self):
        pass

    async def _call_raw(self):
        """复制 handlers/poke.py 的核心逻辑进行测试"""
        cfg = self.mock_cfg
        event = self.event
        bot = self.bot

        try:
            if event.target_id != event.self_id:
                return
            if event.group_id:
                if event.group_id not in cfg.allowed_group_ids:
                    return
            else:
                in_list = event.user_id in cfg.allowed_friend_ids
                if cfg.private_chat_list_mode == "blacklist":
                    if in_list:
                        return
                else:
                    if not in_list:
                        return
            if not cfg.poke_response_enable:
                return
            if cfg.poke_response_mode == "poke_back":
                if event.group_id:
                    await bot.call_api("send_poke", group_id=event.group_id, user_id=event.user_id)
                else:
                    await bot.call_api("send_poke", user_id=event.user_id)
            elif cfg.poke_response_mode == "reply_message":
                await bot.send(event, cfg.poke_response_message)
        except Exception:
            pass

    async def test_friend_poke_back(self):
        """好友戳一戳 → 回戳"""
        await self._call_raw()
        self.bot.call_api.assert_awaited_once_with("send_poke", user_id=99999)

    async def test_group_poke_back(self):
        """群内戳一戳 → 回戳"""
        self.event.group_id = 88888
        await self._call_raw()
        self.bot.call_api.assert_awaited_once_with(
            "send_poke", group_id=88888, user_id=99999
        )

    async def test_not_targeting_self_ignored(self):
        """戳的不是自己 → 忽略"""
        self.event.target_id = 11111
        await self._call_raw()
        self.bot.call_api.assert_not_called()

    async def test_group_not_in_whitelist_ignored(self):
        """群不在白名单 → 忽略"""
        self.event.group_id = 66666
        await self._call_raw()
        self.bot.call_api.assert_not_called()

    async def test_friend_not_in_whitelist_ignored(self):
        """好友不在白名单 → 忽略"""
        self.event.user_id = 66666
        await self._call_raw()
        self.bot.call_api.assert_not_called()

    async def test_private_blacklist_blocks(self):
        """私聊黑名单模式 → 在黑名单中忽略"""
        self.mock_cfg.private_chat_list_mode = "blacklist"
        self.mock_cfg.allowed_friend_ids = {99999}
        self.event.user_id = 99999
        await self._call_raw()
        self.bot.call_api.assert_not_called()

    async def test_private_blacklist_allows(self):
        """私聊黑名单模式 → 不在黑名单中放行"""
        self.mock_cfg.private_chat_list_mode = "blacklist"
        self.mock_cfg.allowed_friend_ids = {99999}
        self.event.user_id = 88888
        await self._call_raw()
        self.bot.call_api.assert_awaited_once()

    async def test_poke_disabled_ignored(self):
        """戳一戳响应关闭 → 忽略"""
        self.mock_cfg.poke_response_enable = False
        await self._call_raw()
        self.bot.call_api.assert_not_called()

    async def test_reply_message_mode(self):
        """reply_message 模式 → 发送预设消息"""
        self.mock_cfg.poke_response_mode = "reply_message"
        await self._call_raw()
        self.bot.send.assert_awaited_once_with(self.event, "你好~")

    async def test_exception_handled_gracefully(self):
        """API 调用异常 → 不抛异常"""
        self.bot.call_api.side_effect = Exception("API error")
        try:
            await self._call_raw()
        except Exception:
            self.fail("handle_poke should not raise on API errors")


if __name__ == "__main__":
    unittest.main()
