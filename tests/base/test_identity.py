#!/usr/bin/env python3
# tests/base/test_identity.py
"""base.identity 单元测试：命名空间 ID 的构造、解析、规范化与兼容。"""

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from base.identity import (
    ALL_AT_TARGET,
    PLATFORM_QQBOT,
    PLATFORM_WECHAT,
    is_namespaced,
    make_bot_id,
    make_conversation_id,
    make_group_id,
    make_group_member_id,
    make_user_id,
    normalize_at_target,
    normalize_group_id,
    normalize_user_id,
    platform_of,
    raw_id,
    same_group_id,
    same_id,
    short_id,
    split_id,
)


class TestIdentityConstructors(unittest.TestCase):
    def test_make_user_and_group(self):
        self.assertEqual(make_user_id("qq", 123), "qq:u:123")
        self.assertEqual(make_user_id("wechat", "wx_abc"), "wechat:u:wx_abc")
        self.assertEqual(make_group_id("qq", 456), "qq:g:456")
        self.assertEqual(make_bot_id("wechat"), "wechat:bot")

    def test_make_group_member_id(self):
        value = make_group_member_id(PLATFORM_QQBOT, "group_openid", "member_openid")
        self.assertEqual(value, "qqbot:gu:group_openid:member_openid")
        self.assertEqual(split_id(value), ("qqbot", "gu", "group_openid:member_openid"))

    def test_make_conversation_id(self):
        self.assertEqual(
            make_conversation_id("qq:u:123"), "private_qq:u:123"
        )
        self.assertEqual(
            make_conversation_id("qq:u:123", "qq:g:456"), "group_qq:g:456"
        )


class TestIdentityParsing(unittest.TestCase):
    def test_is_namespaced(self):
        self.assertTrue(is_namespaced("qq:u:123"))
        self.assertTrue(is_namespaced("wechat:u:wx_abc"))
        self.assertTrue(is_namespaced("qqbot:g:abc"))
        self.assertTrue(is_namespaced("qqbot:bot"))
        self.assertFalse(is_namespaced("123456"))
        self.assertFalse(is_namespaced("wx_abc"))
        self.assertFalse(is_namespaced(None))
        self.assertFalse(is_namespaced(""))

    def test_split_id(self):
        self.assertEqual(split_id("qq:u:123"), ("qq", "u", "123"))
        self.assertEqual(split_id("wechat:bot"), ("wechat", "bot", ""))
        with self.assertRaises(ValueError):
            split_id("nope")

    def test_platform_of_and_raw_id(self):
        self.assertEqual(platform_of("qq:u:123"), "qq")
        self.assertEqual(platform_of("wechat:u:wx"), "wechat")
        self.assertIsNone(platform_of("123"))
        self.assertEqual(platform_of("123", "qq"), "qq")
        self.assertEqual(raw_id("qq:u:123"), "123")
        self.assertEqual(raw_id("wechat:u:wx_abc"), "wx_abc")
        self.assertEqual(raw_id(123), "123")
        self.assertEqual(raw_id(None), "")


class TestIdentityNormalization(unittest.TestCase):
    def test_int_and_digits_become_qq_user(self):
        self.assertEqual(normalize_user_id(123), "qq:u:123")
        self.assertEqual(normalize_user_id("123"), "qq:u:123")
        self.assertEqual(normalize_user_id("  123  "), "qq:u:123")

    def test_already_namespaced_untouched(self):
        self.assertEqual(normalize_user_id("qq:u:123"), "qq:u:123")
        self.assertEqual(
            normalize_user_id("wechat:u:wx_abc", "wechat"), "wechat:u:wx_abc"
        )

    def test_non_numeric_uses_platform(self):
        self.assertEqual(
            normalize_user_id("wx_abc", PLATFORM_WECHAT), "wechat:u:wx_abc"
        )

    def test_none_and_empty(self):
        self.assertEqual(normalize_user_id(None), "")
        self.assertEqual(normalize_user_id(""), "")
        self.assertEqual(normalize_group_id(None), "")

    def test_group_normalization(self):
        self.assertEqual(normalize_group_id(456), "qq:g:456")
        self.assertEqual(
            normalize_group_id("qqbot:g:group1", "qqbot"), "qqbot:g:group1"
        )

    def test_at_target(self):
        self.assertEqual(normalize_at_target(ALL_AT_TARGET), "all")
        self.assertEqual(normalize_at_target(123), "qq:u:123")
        self.assertEqual(normalize_at_target("qq:u:9"), "qq:u:9")

    def test_same_id(self):
        self.assertTrue(same_id(123, "qq:u:123"))
        self.assertTrue(same_id("123", 123))
        self.assertFalse(same_id(123, "qq:u:124"))
        self.assertFalse(same_id("qq:u:123", "wechat:u:123"))
        self.assertTrue(same_group_id(456, "qq:g:456"))

    def test_short_id_truncates_raw_part(self):
        self.assertEqual(
            short_id("qqbot:u:TEST_USER_OPENID_0000000000000000000001"),
            "qqbot:u:TEST_U…0001",
        )
        self.assertEqual(short_id("qqbot:g:12345"), "qqbot:g:12345")
        self.assertEqual(short_id(""), "")
        self.assertEqual(short_id(None), "")
        # 非命名空间值也裁断
        self.assertEqual(short_id("1234567890", head=3, tail=2), "123…90")


if __name__ == "__main__":
    unittest.main()
