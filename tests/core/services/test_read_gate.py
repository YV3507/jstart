#!/usr/bin/env python3
# tests/core/test_read_gate.py
"""
测试工具结果去重模块 ReadGate（core/services/read_gate.py）

覆盖：
  - 哈希一致性
  - 首次检查返回全量 / 缓存命中返回摘要 / 缓存未命中
  - 摘要格式
  - 会话清理、不同会话独立缓存、空内容处理
"""

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.services.read_gate import ReadGate


class TestReadGateHashConsistency(unittest.TestCase):
    """哈希一致性测试"""

    def setUp(self):
        self.gate = ReadGate()

    def test_read_gate_hash_consistency(self):
        """相同内容 hash 一致"""
        content = "Hello, World!"
        h1 = self.gate._compute_hash(content)
        h2 = self.gate._compute_hash(content)
        self.assertEqual(h1, h2)

    def test_read_gate_first_check(self):
        """首次检查返回全量"""
        content = "some tool result content"
        result, cached = self.gate.check("conv_1", content, "tool_1")
        self.assertEqual(result, content)
        self.assertFalse(cached)

    def test_read_gate_cache_hit(self):
        """相同内容命中缓存返回摘要"""
        content = "some tool result content"
        # 首次调用
        self.gate.check("conv_1", content, "tool_1")
        # 第二次相同内容
        result, cached = self.gate.check("conv_1", content, "tool_1")
        self.assertTrue(cached)
        self.assertTrue(result.startswith("[unchanged]"))

    def test_read_gate_cache_miss(self):
        """不同内容未命中"""
        # 首次调用
        self.gate.check("conv_1", "first content", "tool_1")
        # 不同内容，不同 key
        result, cached = self.gate.check("conv_1", "second content", "tool_2")
        self.assertFalse(cached)
        self.assertEqual(result, "second content")

    def test_read_gate_summary_format(self):
        """摘要格式为 \"[unchanged] ...\""""
        content = "some tool result content"
        self.gate.check("conv_1", content, "tool_1")
        result, cached = self.gate.check("conv_1", content, "tool_1")
        self.assertTrue(cached)
        self.assertEqual(result, "[unchanged] some tool result content")

    def test_read_gate_cleanup(self):
        """清理会话释放内存"""
        self.gate.check("conv_1", "some content", "tool_1")
        self.assertIn("conv_1", self.gate._caches)
        self.gate.cleanup("conv_1")
        self.assertNotIn("conv_1", self.gate._caches)

    def test_read_gate_different_conversations(self):
        """不同会话独立缓存"""
        content = "same content"
        # conv_1 首次
        self.gate.check("conv_1", content, "tool_key")
        # conv_2 首次也返回全量
        result, cached = self.gate.check("conv_2", content, "tool_key")
        self.assertFalse(cached)
        self.assertEqual(result, content)

    def test_read_gate_empty_content(self):
        """空内容处理"""
        result, cached = self.gate.check("conv_1", "", "empty_tool")
        self.assertEqual(result, "")
        self.assertFalse(cached)

    def test_read_gate_cache_hit_after_cleanup(self):
        """清理后重新缓存"""
        self.gate.check("conv_1", "content", "tool_1")
        self.gate.cleanup("conv_1")
        # 清理后再次调用相当于首次
        result, cached = self.gate.check("conv_1", "content", "tool_1")
        self.assertFalse(cached)
        self.assertEqual(result, "content")


if __name__ == "__main__":
    unittest.main()
