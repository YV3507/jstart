#!/usr/bin/env python3
# tests/core/test_rtk_filter.py
"""
测试 RTK (Real-Time Tokenization Filter)

覆盖：
  - rtk_filter() 基本过滤功能
  - 各种冗余模式的处理
  - 边界情况（空文本、无冗余文本）
  - 节省字符数统计
  - estimate_tokens_saved() 估算
"""

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from utils.text.rtk_filter import estimate_tokens_saved, rtk_filter


class TestRTKFilterBasic(unittest.TestCase):
    """测试 rtk_filter 核心过滤功能"""

    def test_empty_text(self):
        filtered, saved = rtk_filter("")
        self.assertEqual(filtered, "")
        self.assertEqual(saved, 0)

    def test_no_redundancy(self):
        text = "这是一段正常的文本，没有冗余内容。"
        filtered, saved = rtk_filter(text)
        self.assertEqual(filtered, text)
        self.assertEqual(saved, 0)

    def test_collapses_multiple_newlines(self):
        text = "行1\n\n\n\n行2"
        filtered, saved = rtk_filter(text)
        self.assertNotIn("\n\n\n\n", filtered)
        self.assertIn("\n\n", filtered)
        self.assertGreater(saved, 0)

    def test_collapses_multiple_spaces(self):
        text = "这是    很多    空格"
        filtered, saved = rtk_filter(text)
        self.assertNotIn("    ", filtered)
        self.assertGreater(saved, 0)

    def test_collapses_multiple_ellipsis(self):
        text = "思考中…………"
        filtered, saved = rtk_filter(text)
        self.assertNotIn("…………", filtered)
        self.assertIn("…", filtered)

    def test_collapses_multiple_dots(self):
        text = "加载中...."
        filtered, saved = rtk_filter(text)
        self.assertNotIn("....", filtered)
        self.assertIn("...", filtered)

    def test_removes_leading_trailing_spaces_on_lines(self):
        text = "   \n内容\n   "
        filtered, saved = rtk_filter(text)
        self.assertEqual(filtered, "内容")

    def test_removes_separator_lines(self):
        text = "内容\n----\n更多内容"
        filtered, saved = rtk_filter(text)
        self.assertNotIn("----", filtered)

    def test_none_text(self):
        filtered, saved = rtk_filter(None)  # type: ignore
        self.assertEqual(filtered, None)  # type: ignore
        self.assertEqual(saved, 0)

    def test_whitespace_only(self):
        text = "   \n  \n   "
        filtered, saved = rtk_filter(text)
        self.assertEqual(filtered, "")
        self.assertGreater(saved, 0)


class TestRTKFilterIntegration(unittest.TestCase):
    """测试 rtk_filter 在真实场景中的表现"""

    def test_tool_output_with_redundancy(self):
        text = (
            "搜索结果如下：\n\n\n"
            "1. 结果一\n"
            "2. 结果二\n"
            "----\n"
            "以上是全部结果。\n"
        )
        filtered, saved = rtk_filter(text)
        self.assertIn("1. 结果一", filtered)
        self.assertIn("2. 结果二", filtered)
        self.assertNotIn("----", filtered)
        self.assertGreater(saved, 0)

    def test_multiple_redundancies(self):
        text = "\n\n\n标题\n\n内容1\n\n\n内容2\n\n\n\n....\n\n"
        filtered, saved = rtk_filter(text)
        self.assertEqual(filtered, "标题\n\n内容1\n\n内容2\n\n...")
        self.assertGreater(saved, 0)

    def test_very_long_text(self):
        text = "段落内容。\n" * 1000 + "\n" * 10 + "结尾。\n"
        filtered, saved = rtk_filter(text)
        self.assertIn("段落内容。", filtered)
        self.assertIn("结尾。", filtered)
        self.assertGreater(saved, 0)

    def test_chinese_punctuation_redundancy(self):
        text = "你好……世界…………"
        filtered, saved = rtk_filter(text)
        self.assertIn("…", filtered)
        self.assertNotIn("………", filtered)


class TestEstimateTokensSaved(unittest.TestCase):
    """测试 estimate_tokens_saved 估算函数"""

    def test_zero_length(self):
        self.assertEqual(estimate_tokens_saved(0), 0)

    def test_positive_length(self):
        self.assertGreater(estimate_tokens_saved(100), 0)

    def test_custom_chars_per_token(self):
        self.assertEqual(estimate_tokens_saved(100, 2.0), 50)

    def test_rounding(self):
        self.assertEqual(estimate_tokens_saved(5, 2.0), 2)

    def test_never_negative(self):
        self.assertEqual(estimate_tokens_saved(-10), 0)


if __name__ == "__main__":
    unittest.main()
