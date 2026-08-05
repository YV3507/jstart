#!/usr/bin/env python3
# tests/core/test_content_compressor.py
"""
测试 Pipeline 内容类型感知压缩。

覆盖：
  - detect_content_type() 类型检测
  - 各类型专用压缩器
  - PipelineCompressor 编排器
  - 边界情况（空内容、短内容、无效压缩回退）
"""

import json
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.tools.content_compressor import (
    CompressResult,
    PipelineCompressor,
    compress,
    compress_code,
    compress_command,
    compress_diff,
    compress_html,
    compress_json,
    compress_log,
    compress_search_result,
    compress_text,
    detect_content_type,
)


class TestDetectContentType(unittest.TestCase):
    """测试内容类型检测器"""

    def test_detect_json_object(self):
        self.assertEqual(detect_content_type('{"key": "value"}'), "json")

    def test_detect_json_array(self):
        self.assertEqual(detect_content_type("[1, 2, 3]"), "json")

    def test_detect_json_invalid(self):
        """以 { 开头但不是合法 JSON"""
        self.assertNotEqual(detect_content_type("{not json}"), "json")

    def test_detect_html(self):
        self.assertEqual(detect_content_type("<html><body>Hello</body></html>"), "html")

    def test_detect_html_doctype(self):
        self.assertEqual(detect_content_type("<!DOCTYPE html><html><p>hi</p></html>"), "html")

    def test_detect_diff(self):
        content = "diff --git a/file.py b/file.py\n--- a/file.py\n+++ b/file.py\n@@ -1,3 +1,4 @@\n"
        self.assertEqual(detect_content_type(content), "diff")

    def test_detect_command_git(self):
        content = "git log --oneline\ncommit abc123"
        self.assertEqual(detect_content_type(content), "command")

    def test_detect_command_npm(self):
        content = "npm test\n\nTests: 10 passed"
        self.assertEqual(detect_content_type(content), "command")

    def test_detect_command_pip(self):
        content = "pip list\nPackage    Version\n---------- -------\nclick      8.1.0"
        self.assertEqual(detect_content_type(content), "command")

    def test_detect_log(self):
        content = "2024-01-01 12:00:00 [INFO] Starting\n2024-01-01 12:01:00 [ERROR] Failed"
        self.assertEqual(detect_content_type(content), "log")

    def test_detect_code_python(self):
        self.assertEqual(detect_content_type("def foo():\n    pass"), "code")

    def test_detect_code_class(self):
        self.assertEqual(detect_content_type("class Foo:\n    pass"), "code")

    def test_detect_search_result(self):
        content = "path/to/file.py:10:def foo()\npath/to/file.py:15:    pass"
        self.assertEqual(detect_content_type(content), "search_result")

    def test_detect_text(self):
        self.assertEqual(detect_content_type("hello world, this is plain text"), "text")

    def test_detect_empty(self):
        self.assertEqual(detect_content_type(""), "text")

    def test_detect_short(self):
        self.assertEqual(detect_content_type("hi"), "text")


class TestCompressJson(unittest.TestCase):
    """测试 JSON 压缩器"""

    def test_basic_minify(self):
        result, strategy = compress_json('{"a": 1, "b": 2}')
        self.assertEqual(strategy, "json_minifier")
        self.assertNotIn(" ", result)

    def test_key_shorthand(self):
        result, strategy = compress_json('{"conversation_id": "123", "message": "hi"}')
        self.assertIn("cid", result)
        self.assertIn("msg", result)

    def test_array_truncation(self):
        long_array = list(range(50))
        result, strategy = compress_json(json.dumps(long_array))
        self.assertIn("items omitted", result)

    def test_invalid_json(self):
        result, strategy = compress_json("{invalid}")
        self.assertEqual(strategy, "json_minifier")
        self.assertEqual(result, "{invalid}")


class TestCompressHtml(unittest.TestCase):
    """测试 HTML 压缩器"""

    def test_basic_extract(self):
        result, strategy = compress_html("<html><body><p>Hello World</p></body></html>")
        self.assertEqual(strategy, "html_extract")
        self.assertIn("Hello", result)

    def test_script_removal(self):
        result, strategy = compress_html("<html><script>alert(1)</script><p>text</p></html>")
        self.assertNotIn("alert", result)
        self.assertIn("text", result)

    def test_style_removal(self):
        result, strategy = compress_html("<html><style>.cls{color:red}</style><p>visible</p></html>")
        self.assertNotIn("color", result)
        self.assertIn("visible", result)


class TestCompressCommand(unittest.TestCase):
    """测试命令压缩器"""

    def test_git_log(self):
        content = (
            "commit abc123def4567890\n"
            "Author: test\n"
            "Date:   Mon Jan 1 00:00:00 2024\n"
            "\n"
            "    Fix critical bug in parser\n"
            "\n"
            "commit def789abc1234567\n"
            "Author: test2\n"
            "Date:   Tue Jan 2 00:00:00 2024\n"
            "\n"
            "    Add new feature\n"
        )
        result, strategy = compress_command(content)
        self.assertEqual(strategy, "command_summary")
        self.assertIn("abc123de", result)
        self.assertIn("Fix critical bug", result)

    def test_pip_list(self):
        content = (
            "Package    Version\n"
            "---------- -------\n"
            "click      8.1.0\n"
            "flask      2.0.0\n"
            "requests   2.28.0\n"
        )
        result, strategy = compress_command(content)
        self.assertEqual(strategy, "command_summary")
        self.assertIn("click==8.1.0", result)

    def test_pytest_summary(self):
        content = (
            "test session starts\n"
            "tests/test_foo.py::test_bar PASSED\n"
            "10 passed, 2 failed in 2.34s\n"
        )
        result, strategy = compress_command(content)
        self.assertEqual(strategy, "command_summary")
        self.assertIn("Test Summary", result)


class TestCompressLog(unittest.TestCase):
    """测试日志压缩器"""

    def test_dedup_repeated(self):
        content = (
            "2024-01-01 INFO Starting service\n"
            "2024-01-01 INFO Starting service\n"
            "2024-01-01 INFO Starting service\n"
            "2024-01-01 ERROR Failed to connect\n"
        )
        result, strategy = compress_log(content)
        self.assertEqual(strategy, "log_dedup")
        self.assertIn("[pattern] × 3", result)
        self.assertIn("Failed to connect", result)


class TestCompressDiff(unittest.TestCase):
    """测试 Diff 压缩器"""

    def test_basic(self):
        content = (
            "diff --git a/test.py b/test.py\n"
            "--- a/test.py\n"
            "+++ b/test.py\n"
            "@@ -1,5 +1,6 @@\n"
            " line1\n"
            " line2\n"
            "+new_line\n"
            " line3\n"
            " line4\n"
        )
        result, strategy = compress_diff(content)
        self.assertEqual(strategy, "diff_context")
        self.assertIn("+new_line", result)
        self.assertIn("line1", result)

    def test_context_omitted(self):
        content = (
            "diff --git a/test.py b/test.py\n"
            "--- a/test.py\n"
            "+++ b/test.py\n"
            "@@ -1,10 +1,11 @@\n"
            " line1\n"
            " line2\n"
            " line3\n"
            " line4\n"
            " line5\n"
            " line6\n"
            " line7\n"
            " line8\n"
            " line9\n"
            " line10\n"
            "+new_line\n"
        )
        result, strategy = compress_diff(content)
        self.assertIn("context lines omitted", result)


class TestCompressCode(unittest.TestCase):
    """测试代码压缩器"""

    def test_remove_comment(self):
        result, strategy = compress_code("def foo():\n    # this is a comment\n    pass\n")
        self.assertNotIn("comment", result)
        self.assertIn("def foo()", result)
        self.assertIn("pass", result)

    def test_remove_blank_lines(self):
        result, strategy = compress_code("def a():\n    pass\n\n\n\n\ndef b():\n    pass\n")
        self.assertNotIn("\n\n\n", result)

    def test_keep_shebang(self):
        result, strategy = compress_code("#!/usr/bin/env python3\n# comment\nprint('hi')\n")
        self.assertIn("#!/usr/bin/env python3", result)
        self.assertNotIn("comment", result)
        self.assertIn("print('hi')", result)


class TestCompressSearchResult(unittest.TestCase):
    """测试搜索结果压缩器"""

    def test_basic(self):
        content = (
            "src/main.py:10:def foo():\n"
            "src/main.py:11:    pass\n"
            "src/utils.py:5:def helper():\n"
        )
        result, strategy = compress_search_result(content)
        self.assertEqual(strategy, "search_summary")
        self.assertIn("src/main.py", result)
        self.assertIn("def foo()", result)

    def test_merge_consecutive(self):
        content = (
            "src/main.py:10:def foo():\n"
            "src/main.py:11:    pass\n"
            "src/main.py:12:    return 1\n"
            "src/other.py:1:import os\n"
        )
        result, strategy = compress_search_result(content)
        self.assertIn("10-12", result)
        self.assertIn("src/other.py", result)


class TestCompressText(unittest.TestCase):
    """测试文本压缩器"""

    def test_headtail(self):
        lines = "\n".join([f"line {i}" for i in range(20)])
        result, strategy = compress_text(lines)
        self.assertEqual(strategy, "headtail")
        self.assertIn("lines omitted", result)
        self.assertIn("line 0", result)
        self.assertIn("line 19", result)

    def test_short_text(self):
        content = "line1\nline2\nline3"
        result, strategy = compress_text(content)
        self.assertEqual(result, content)


class TestPipelineCompressor(unittest.TestCase):
    """测试 PipelineCompressor 编排器"""

    def setUp(self):
        self.compressor = PipelineCompressor()

    def test_compress_json(self):
        items = [{"key": f"value_{i}"} for i in range(50)]
        content = json.dumps(items)
        result = self.compressor.compress(content)
        self.assertEqual(result.strategy, "json_minifier")
        self.assertLess(result.ratio, 0.5)

    def test_compress_empty(self):
        result = self.compressor.compress("")
        self.assertEqual(result.strategy, "passthrough")
        self.assertEqual(result.ratio, 1.0)

    def test_compress_short(self):
        result = self.compressor.compress("hi")
        self.assertEqual(result.strategy, "passthrough")

    def test_specify_content_type(self):
        content = "some json-like content"
        result = self.compressor.compress(content, content_type="json")
        self.assertEqual(result.content_type, "json")

    def test_compress_notice(self):
        items = [{"a": i} for i in range(30)]
        content = json.dumps(items)
        result = self.compressor.compress(content)
        notice = result.compressed_notice
        self.assertIn("compressed", notice)
        self.assertIn(result.strategy, notice)

    def test_compress_with_notice(self):
        items = [{"a": i} for i in range(30)]
        content = json.dumps(items)
        output = self.compressor.compress_with_notice(content)
        self.assertIn("<compressed:", output)

    def test_compress_text(self):
        lines = "\n".join([f"line {i}" for i in range(20)])
        result = self.compressor.compress(lines)
        self.assertEqual(result.content_type, "text")
        self.assertEqual(result.strategy, "headtail")


class TestConvenienceFunction(unittest.TestCase):
    """测试便捷函数 compress()"""

    def test_convenience(self):
        result = compress('{"a": 1}')
        self.assertIsInstance(result, CompressResult)


if __name__ == "__main__":
    unittest.main()
