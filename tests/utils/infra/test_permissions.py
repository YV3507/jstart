#!/usr/bin/env python3
# tests/utils/infra/test_permissions.py
"""权限判定纯函数：命名空间 ID 与统一黑白名单。

覆盖「微信用户不再有独立白名单，统一由 ALLOWED_FRIEND_IDS /
BLACKLIST_USER_IDS 控制」后的关键行为，同时验证旧纯数字配置兼容。
"""

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from utils.infra.permissions import is_group_allowed, is_private_chat_allowed


class TestGroupAllowed(unittest.TestCase):
    def test_namespaced_group_whitelisted(self) -> None:
        self.assertTrue(is_group_allowed("qqbot:g:TEST_GROUP", {"qqbot:g:TEST_GROUP"}))
        self.assertTrue(is_group_allowed("qq:g:123456", {"qq:g:123456", "qq:g:999"}))

    def test_namespaced_group_not_whitelisted(self) -> None:
        self.assertFalse(is_group_allowed("qqbot:g:TEST_GROUP", {"qqbot:g:OTHER"}))
        self.assertFalse(is_group_allowed("qqbot:g:TEST_GROUP", set()))

    def test_empty_group_rejected(self) -> None:
        self.assertFalse(is_group_allowed(None, {"qqbot:g:X"}))
        self.assertFalse(is_group_allowed("", {"qqbot:g:X"}))

    def test_legacy_numeric_config_compatible(self) -> None:
        # 旧配置里是纯数字，pipeline 传入的可能是 int 或数字字符串
        self.assertTrue(is_group_allowed("qq:g:123456789", {123456789}))
        self.assertTrue(is_group_allowed(123456789, {"qq:g:123456789"}))


class TestPrivateChatAllowed(unittest.TestCase):
    def test_wechat_user_whitelisted_as_namespace(self) -> None:
        allowed = {"wechat:u:wx_test_user"}
        self.assertTrue(
            is_private_chat_allowed(
                "wechat:u:wx_test_user", allowed, "whitelist"
            )
        )

    def test_wechat_user_not_whitelisted(self) -> None:
        allowed = {"wechat:u:other"}
        self.assertFalse(
            is_private_chat_allowed(
                "wechat:u:wx_test_user", allowed, "whitelist"
            )
        )

    def test_legacy_numeric_config_compatible(self) -> None:
        self.assertTrue(is_private_chat_allowed(123456789, {123456789}, "whitelist"))
        self.assertTrue(is_private_chat_allowed("qq:u:123456789", {123456789}, "whitelist"))

    def test_blacklist_mode(self) -> None:
        self.assertFalse(is_private_chat_allowed("wechat:u:bad", {"wechat:u:bad"}, "blacklist"))
        self.assertTrue(is_private_chat_allowed("wechat:u:ok", {"wechat:u:bad"}, "blacklist"))


if __name__ == "__main__":
    unittest.main()
