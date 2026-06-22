#!/usr/bin/env python3
# tests/commands/test_actions_base.py
"""
测试 commands/actions_base.py 的协议无关业务逻辑。

全部为纯函数测试，无需 mock 任何外部依赖。
"""
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from commands.actions_base import (
    parse_poke_targets,
    _strip_command_prefix,
    _extract_number_targets,
    _has_invalid_token,
)


class TestStripCommandPrefix(unittest.TestCase):
    """测试 _strip_command_prefix 命令前缀剥离"""

    def test_strip_slash_prefix(self):
        result = _strip_command_prefix("/戳 123", "戳", ("/",))
        self.assertEqual(result, "123")

    def test_strip_slash_prefix_no_space(self):
        result = _strip_command_prefix("/戳123", "戳", ("/",))
        self.assertEqual(result, "123")

    def test_no_prefix_match(self):
        result = _strip_command_prefix("戳 123", "戳", ("/",))
        self.assertEqual(result, "123")

    def test_starts_with_command_name(self):
        result = _strip_command_prefix("戳 123", "戳", ("/",))
        self.assertEqual(result, "123")

    def test_multiple_prefixes(self):
        result = _strip_command_prefix("!戳 456", "戳", ("/", "!"))
        self.assertEqual(result, "456")

    def test_empty_params(self):
        result = _strip_command_prefix("/戳", "戳", ("/",))
        self.assertEqual(result, "")

    def test_no_command(self):
        result = _strip_command_prefix("/help", "戳", ("/",))
        self.assertEqual(result, "help")


class TestExtractNumberTargets(unittest.TestCase):
    """测试 _extract_number_targets 数字提取"""

    def test_single_number(self):
        self.assertEqual(_extract_number_targets("123"), [123])

    def test_multiple_numbers(self):
        self.assertEqual(_extract_number_targets("123 456 789"), [123, 456, 789])

    def test_mixed_text_and_numbers(self):
        self.assertEqual(_extract_number_targets("hello 123 world 456"), [123, 456])

    def test_no_numbers(self):
        self.assertEqual(_extract_number_targets("hello world"), [])

    def test_empty_string(self):
        self.assertEqual(_extract_number_targets(""), [])

    def test_negative_numbers(self):
        self.assertEqual(_extract_number_targets("-123"), [-123])

    def test_large_numbers(self):
        self.assertEqual(_extract_number_targets("12345678901"), [12345678901])


class TestHasInvalidToken(unittest.TestCase):
    """测试 _has_invalid_token 非法 token 检测"""

    def test_pure_numbers(self):
        self.assertFalse(_has_invalid_token("123 456"))

    def test_contains_text(self):
        self.assertTrue(_has_invalid_token("123 abc 456"))

    def test_empty_string(self):
        self.assertFalse(_has_invalid_token(""))

    def test_special_characters(self):
        self.assertTrue(_has_invalid_token("12a"))

    def test_all_invalid(self):
        self.assertTrue(_has_invalid_token("abc def"))


class TestParsePokeTargets(unittest.TestCase):
    """测试 parse_poke_targets 核心逻辑"""

    def test_single_number_target(self):
        targets, msg = parse_poke_targets(
            plain_text="/戳 123",
            at_targets=[],
            self_id=10000,
            sender_id=55555,
            command_starts=("/",),
        )
        self.assertEqual(targets, [123])
        self.assertEqual(msg, "")

    def test_at_targets_only(self):
        targets, msg = parse_poke_targets(
            plain_text="/戳",
            at_targets=[22222, 33333],
            self_id=10000,
            sender_id=55555,
            command_starts=("/",),
        )
        self.assertEqual(targets, [22222, 33333])
        self.assertEqual(msg, "")

    def test_self_id_excluded(self):
        targets, msg = parse_poke_targets(
            plain_text="/戳 10000",
            at_targets=[],
            self_id=10000,
            sender_id=55555,
            command_starts=("/",),
        )
        self.assertEqual(targets, [])
        self.assertIn("不能戳自己哦", msg)

    def test_fallback_to_sender(self):
        targets, msg = parse_poke_targets(
            plain_text="/戳",
            at_targets=[],
            self_id=10000,
            sender_id=55555,
            command_starts=("/",),
        )
        self.assertEqual(targets, [55555])
        self.assertEqual(msg, "")

    def test_invalid_token_error(self):
        targets, msg = parse_poke_targets(
            plain_text="/戳 abc",
            at_targets=[],
            self_id=10000,
            sender_id=55555,
            command_starts=("/",),
        )
        self.assertEqual(targets, [])
        self.assertIn("必须为数字", msg)

    def test_dedup_at_and_number(self):
        targets, msg = parse_poke_targets(
            plain_text="/戳 123 123",
            at_targets=[123],
            self_id=10000,
            sender_id=55555,
            command_starts=("/",),
        )
        self.assertEqual(targets, [123])
        self.assertEqual(msg, "")

    def test_invalid_token_with_at_targets_passes(self):
        """有 @ 目标时，非法 token 不报错"""
        targets, msg = parse_poke_targets(
            plain_text="/戳 abc",
            at_targets=[22222],
            self_id=10000,
            sender_id=55555,
            command_starts=("/",),
        )
        self.assertEqual(targets, [22222])
        self.assertEqual(msg, "")

    def test_no_command_starts_has_text(self):
        targets, msg = parse_poke_targets(
            plain_text="戳 123",
            at_targets=[],
            self_id=10000,
            sender_id=55555,
            command_starts=("/",),
        )
        self.assertEqual(targets, [123])

    def test_self_id_in_at_targets(self):
        targets, msg = parse_poke_targets(
            plain_text="/戳",
            at_targets=[10000],
            self_id=10000,
            sender_id=55555,
            command_starts=("/",),
        )
        self.assertEqual(targets, [])
        self.assertIn("不能戳自己哦", msg)

    def test_empty_command_starts(self):
        targets, msg = parse_poke_targets(
            plain_text="戳 123",
            at_targets=[],
            self_id=10000,
            sender_id=55555,
            command_starts=tuple(),
        )
        self.assertEqual(targets, [123])

    def test_multiple_prefixes_with_bang(self):
        targets, msg = parse_poke_targets(
            plain_text="!戳 789",
            at_targets=[],
            self_id=10000,
            sender_id=55555,
            command_starts=("/", "!"),
        )
        self.assertEqual(targets, [789])


if __name__ == "__main__":
    unittest.main()
