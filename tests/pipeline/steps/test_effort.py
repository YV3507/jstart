"""
测试 Effort 级别配置读取 (P0-1.8 / P0-1.9)

验证：
  - get_effort_config() 对每种 effort 级别返回正确的资源预算
  - 非法 effort 值降级到 "low"
  - 自定义配置覆盖默认预算
  - 边界情况（空字符串、None）
"""

import sys
import unittest
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from pipeline.steps.effort_utils import get_effort_config, EffortConfig


class MockConfig:
    """模拟配置视图，包含全部 EFFORT_* 字段。"""

    def __init__(self, **overrides):
        # 默认值（与 config/fields/llm.py 一致）
        defaults = {
            "effort_low_model": "deepseek-v4-flash",
            "effort_low_max_tokens": 512,
            "effort_low_temperature": 0.7,
            "effort_low_memory_top_k": 2,
            "effort_low_enable_query_rewrite": False,
            "effort_low_enable_ai_retrieval": False,
            "effort_medium_model": "deepseek-v4-flash",
            "effort_medium_max_tokens": 2048,
            "effort_medium_temperature": 0.7,
            "effort_medium_memory_top_k": 5,
            "effort_medium_enable_query_rewrite": True,
            "effort_medium_enable_ai_retrieval": True,
            "effort_high_model": "deepseek-v4-flash",
            "effort_high_max_tokens": 4096,
            "effort_high_temperature": 0.6,
            "effort_high_memory_top_k": 15,
            "effort_high_enable_query_rewrite": True,
            "effort_high_enable_ai_retrieval": True,
        }
        defaults.update(overrides)
        for k, v in defaults.items():
            object.__setattr__(self, k, v)


class TestGetEffortConfig(unittest.TestCase):
    """测试 get_effort_config() 基础映射"""

    def test_low_effort_mapping(self):
        """验证 effort="low" 返回低预算配置"""
        cfg = MockConfig()
        result = get_effort_config(cfg, "low")

        self.assertIsInstance(result, EffortConfig)
        self.assertEqual(result.model, "deepseek-v4-flash")
        self.assertEqual(result.max_tokens, 512)
        self.assertEqual(result.temperature, 0.7)
        self.assertEqual(result.memory_top_k, 2)
        self.assertFalse(result.enable_query_rewrite)
        self.assertFalse(result.enable_ai_retrieval)

    def test_medium_effort_mapping(self):
        """验证 effort="medium" 返回中等预算配置"""
        cfg = MockConfig()
        result = get_effort_config(cfg, "medium")

        self.assertEqual(result.max_tokens, 2048)
        self.assertEqual(result.memory_top_k, 5)
        self.assertTrue(result.enable_query_rewrite)
        self.assertTrue(result.enable_ai_retrieval)

    def test_high_effort_mapping(self):
        """验证 effort="high" 返回高预算配置"""
        cfg = MockConfig()
        result = get_effort_config(cfg, "high")

        self.assertEqual(result.max_tokens, 4096)
        self.assertEqual(result.temperature, 0.6)
        self.assertEqual(result.memory_top_k, 15)
        self.assertTrue(result.enable_query_rewrite)
        self.assertTrue(result.enable_ai_retrieval)

    def test_effort_levels_are_monotonic(self):
        """验证三种 effort 级别的资源预算单调递增"""
        cfg = MockConfig()
        low = get_effort_config(cfg, "low")
        medium = get_effort_config(cfg, "medium")
        high = get_effort_config(cfg, "high")

        self.assertLess(low.max_tokens, medium.max_tokens)
        self.assertLess(medium.max_tokens, high.max_tokens)
        self.assertLess(low.memory_top_k, medium.memory_top_k)
        self.assertLess(medium.memory_top_k, high.memory_top_k)


class TestEffortDegradationStrategy(unittest.TestCase):
    """测试非法 effort 值的降级策略"""

    def test_empty_string_degrades_to_low(self):
        """验证空字符串降级到 low"""
        cfg = MockConfig()
        result = get_effort_config(cfg, "")
        self.assertEqual(result.max_tokens, 512)
        self.assertEqual(result.memory_top_k, 2)

    def test_invalid_level_degrades_to_low(self):
        """验证非法 effort 名称降级到 low"""
        cfg = MockConfig()
        result = get_effort_config(cfg, "ultra")
        self.assertEqual(result.max_tokens, 512)
        self.assertEqual(result.memory_top_k, 2)

    def test_numeric_string_degrades_to_low(self):
        """验证数字字符串等非法值降级到 low"""
        cfg = MockConfig()
        result = get_effort_config(cfg, "123")
        self.assertEqual(result.max_tokens, 512)

    def test_case_sensitive_mismatch_degrades_to_low(self):
        """验证大小写不匹配（如 "High"）降级到 low"""
        cfg = MockConfig()
        result = get_effort_config(cfg, "High")
        self.assertEqual(result.max_tokens, 512)


class TestEffortCustomConfig(unittest.TestCase):
    """测试自定义配置覆盖默认预算"""

    def test_custom_model_per_effort(self):
        """验证每种 effort 级别可使用不同模型"""
        cfg = MockConfig(
            effort_low_model="fast-model",
            effort_medium_model="balanced-model",
            effort_high_model="reasoner-model",
        )
        self.assertEqual(get_effort_config(cfg, "low").model, "fast-model")
        self.assertEqual(get_effort_config(cfg, "medium").model, "balanced-model")
        self.assertEqual(get_effort_config(cfg, "high").model, "reasoner-model")

    def test_custom_max_tokens(self):
        """验证自定义 max_tokens 生效"""
        cfg = MockConfig(
            effort_low_max_tokens=128,
            effort_medium_max_tokens=1024,
            effort_high_max_tokens=8192,
        )
        self.assertEqual(get_effort_config(cfg, "low").max_tokens, 128)
        self.assertEqual(get_effort_config(cfg, "medium").max_tokens, 1024)
        self.assertEqual(get_effort_config(cfg, "high").max_tokens, 8192)

    def test_partial_custom_override(self):
        """验证只覆盖部分字段时其余字段保持默认"""
        cfg = MockConfig(effort_high_memory_top_k=30)
        result = get_effort_config(cfg, "high")
        self.assertEqual(result.memory_top_k, 30)
        # 其他字段应保持默认
        self.assertEqual(result.model, "deepseek-v4-flash")
        self.assertEqual(result.max_tokens, 4096)
        self.assertEqual(result.temperature, 0.6)

    def test_disable_features_per_effort(self):
        """验证可针对特定 effort 级别禁用功能"""
        cfg = MockConfig(
            effort_medium_enable_query_rewrite=False,
            effort_high_enable_query_rewrite=False,
        )
        self.assertFalse(get_effort_config(cfg, "medium").enable_query_rewrite)
        self.assertFalse(get_effort_config(cfg, "high").enable_query_rewrite)
        # low 默认就是 False，不应受影响
        self.assertFalse(get_effort_config(cfg, "low").enable_query_rewrite)


class TestEffortDataClass(unittest.TestCase):
    """测试 EffortConfig dataclass 完整性"""

    def test_effort_config_has_all_fields(self):
        """验证 EffortConfig 包含所有必要字段"""
        ec = EffortConfig(
            model="m",
            max_tokens=100,
            temperature=0.5,
            memory_top_k=3,
            enable_query_rewrite=False,
            enable_ai_retrieval=False,
        )
        self.assertEqual(ec.model, "m")
        self.assertEqual(ec.max_tokens, 100)
        self.assertEqual(ec.temperature, 0.5)
        self.assertEqual(ec.memory_top_k, 3)
        self.assertFalse(ec.enable_query_rewrite)
        self.assertFalse(ec.enable_ai_retrieval)

    def test_effort_config_is_dataclass(self):
        """验证 EffortConfig 是 dataclass（有 __dataclass_fields__）"""
        self.assertTrue(hasattr(EffortConfig, "__dataclass_fields__"))


if __name__ == "__main__":
    unittest.main()
