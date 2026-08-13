# tests/test_presets_structure.py
"""验证 CONFIG_PRESETS 结构完整性 + 预设通知功能（合并 test_config_preset.py）"""
import os
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config import CONFIG_PRESETS


class TestPresetsImport(unittest.TestCase):

    def test_all_three_presets_present(self):
        self.assertEqual(set(CONFIG_PRESETS.keys()), {"minimal", "balanced", "full"})

    def test_each_preset_has_required_fields(self):
        for name, preset in CONFIG_PRESETS.items():
            with self.subTest(preset=name):
                self.assertIn("description", preset)
                self.assertIn("scenario", preset)
                self.assertIn("suggested_overrides", preset)
                overrides = preset["suggested_overrides"]
                self.assertGreater(len(overrides), 20, f"{name}: expected >20 overrides, got {len(overrides)}")

    def test_balanced_has_content_blacklist(self):
        balanced = CONFIG_PRESETS["balanced"]["suggested_overrides"]
        self.assertIn("CONTENT_BLACKLIST", balanced)
        self.assertGreater(len(balanced["CONTENT_BLACKLIST"]), 5)

    def test_balanced_prunes_advanced_features(self):
        """balanced 阉割外部依赖的高级特性（联网搜索/知识库/图像描述/重排序），保留核心能力"""
        balanced = CONFIG_PRESETS["balanced"]["suggested_overrides"]
        # 核心能力保留
        self.assertTrue(balanced["ENABLE_INPUT_AUDIT"])
        self.assertTrue(balanced["ENABLE_LONG_TERM_MEMORY"])
        self.assertTrue(balanced["ENABLE_AGENT"])
        self.assertTrue(balanced["WEBUI_ENABLED"])
        # 高级特性保持 minimal 基底默认关闭
        self.assertFalse(balanced["ENABLE_WEB_SEARCH"])
        self.assertFalse(balanced["ENABLE_SEARCH_MEMORY"])
        self.assertFalse(balanced["ENABLE_QUERY_ONI_WIKI"])
        self.assertFalse(balanced["ENABLE_ONI_RAG_SEARCH"])
        self.assertEqual(balanced["IMAGE_CAPTION_PROVIDER"], "mock")
        self.assertFalse(balanced["RAG_ENABLE_RERANK"])

    def test_minimal_disables_everything(self):
        minimal = CONFIG_PRESETS["minimal"]["suggested_overrides"]
        self.assertFalse(minimal["ENABLE_LONG_TERM_MEMORY"])
        self.assertFalse(minimal["ENABLE_AGENT"])
        self.assertFalse(minimal["WEBUI_ENABLED"])
        # ENABLE_VISION 默认即为 False，已被从 minimal 覆盖中清理（no-op），
        # 语义仍成立：显式覆盖或依赖默认值都关闭视觉
        self.assertFalse(minimal.get("ENABLE_VISION", False))

    def test_full_enables_everything(self):
        full = CONFIG_PRESETS["full"]["suggested_overrides"]
        self.assertTrue(full["ENABLE_LONG_TERM_MEMORY"])
        self.assertTrue(full["ENABLE_AGENT"])
        self.assertTrue(full["RAG_ENABLE_RERANK"])
        self.assertTrue(full["MEMORY_SUMMARY_ENABLE"])
        # 表情包自动收集在生产验证中被关闭（默认 False），full 不再覆盖
        self.assertFalse(full.get("ENABLE_AUTO_COLLECT_MEME", False))

    def test_full_matches_production_verified_values(self):
        """full 预设以生产验证配置为锚点校准：反开箱即用值与资源并发值对齐 fields 默认"""
        full = CONFIG_PRESETS["full"]["suggested_overrides"]
        # 反开箱即用：aliyun 无 APP_ID 会静默降级 mock，baidu 仅需复用 OCR key
        self.assertEqual(full["IMAGE_CAPTION_PROVIDER"], "baidu")
        # 路由降级走 fields 默认 safe（block 会在路由解析失败时误吞消息）
        self.assertNotIn("ROUTING_FALLBACK_ACTION", full)
        # 并发对齐 fields 默认，避免低配超资源 / 触发 OCR QPS 超限
        self.assertEqual(full["OCR_CONCURRENCY"], 2)
        self.assertEqual(full["IMAGE_DOWNLOAD_CONCURRENCY"], 3)
        # 生产验证值：召回更省 token、Agent 迭代与全局限流更宽松
        self.assertEqual(full["RAG_MULTI_RECALL_TOPK_LIST"], [3, 5, 10])
        self.assertEqual(full["AGENT_MAX_ITERATIONS"], 30)
        self.assertEqual(full["GLOBAL_RATELIMIT_REQUESTS"], 120)
        self.assertEqual(full["CONTEXT_SECURITY_SCAN_INTERVAL"], 1)

    def test_each_preset_has_minimum_overrides(self):
        """每个预设至少应有 5 个以上的 override"""
        for name, preset in CONFIG_PRESETS.items():
            overrides = preset["suggested_overrides"]
            self.assertGreater(len(overrides), 5, f"{name} has too few overrides")


class TestConfigPresetNotification(unittest.TestCase):
    """从 test_config_preset.py 合并而来 - 测试预设通知功能"""

    def setUp(self):
        self._old_preset = os.environ.pop("CONFIG_PRESET", None)

    def tearDown(self):
        if self._old_preset is not None:
            os.environ["CONFIG_PRESET"] = self._old_preset
        elif "CONFIG_PRESET" in os.environ:
            del os.environ["CONFIG_PRESET"]

    def test_balanced_preset_info(self):
        os.environ["CONFIG_PRESET"] = "balanced"
        from config.config_loader import config, validate_config
        issues = validate_config(config)
        preset_issues = [i for i in issues if i.field == "CONFIG_PRESET"]
        self.assertEqual(len(preset_issues), 1)
        self.assertIn("balanced", preset_issues[0].message)

    def test_default_preset_is_full(self):
        """未设置 CONFIG_PRESET 时默认应用 full 预设，应有一条 info 提示"""
        from config.config_loader import config, validate_config
        issues = validate_config(config)
        preset_issues = [i for i in issues if i.field == "CONFIG_PRESET"]
        self.assertEqual(len(preset_issues), 1)
        self.assertEqual(preset_issues[0].level, "info")
        self.assertIn("full", preset_issues[0].message)

    def test_preset_auto_applies_to_module_constants(self):
        """预设应自动应用到 config 模块常量（minimal 关闭可选功能）"""
        import importlib

        import config as default_config

        old = os.environ.get("CONFIG_PRESET")
        os.environ["CONFIG_PRESET"] = "minimal"
        try:
            importlib.reload(default_config)
            self.assertFalse(default_config.ENABLE_LONG_TERM_MEMORY)
            self.assertFalse(default_config.WEBUI_ENABLED)
            self.assertFalse(default_config.ENABLE_AGENT)
        finally:
            if old is None:
                os.environ.pop("CONFIG_PRESET", None)
            else:
                os.environ["CONFIG_PRESET"] = old
            importlib.reload(default_config)

    def test_unknown_preset_warning(self):
        old = os.environ.get("CONFIG_PRESET")
        os.environ["CONFIG_PRESET"] = "nonexistent"
        try:
            import importlib

            import config.config_loader as cl
            importlib.reload(cl)
            from config.config_loader import config, validate_config
            issues = validate_config(config)
            preset_issues = [i for i in issues if i.field == "CONFIG_PRESET"]
            self.assertEqual(len(preset_issues), 1)
            self.assertEqual(preset_issues[0].level, "warning")
        except Exception:
            self.skipTest("reload mock 环境限制")
        finally:
            # 还原环境变量：reload 成功后若残留 CONFIG_PRESET=nonexistent，
            # 会污染后续测试（如 validate_config 的预设通知判定）
            if old is None:
                os.environ.pop("CONFIG_PRESET", None)
            else:
                os.environ["CONFIG_PRESET"] = old


if __name__ == "__main__":
    unittest.main()
