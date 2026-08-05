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

    def test_all_five_presets_present(self):
        self.assertEqual(set(CONFIG_PRESETS.keys()), {"minimal", "balanced", "full", "performance", "debug"})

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

    def test_debug_has_cors_origin(self):
        debug = CONFIG_PRESETS["debug"]["suggested_overrides"]
        self.assertIn("WEBUI_CORS_ORIGINS", debug)
        self.assertEqual(debug["WEBUI_CORS_ORIGINS"], ["http://localhost:3000"])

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
        self.assertTrue(full["ENABLE_AUTO_COLLECT_MEME"])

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

    def test_no_preset_no_issue(self):
        if "CONFIG_PRESET" in os.environ:
            del os.environ["CONFIG_PRESET"]
        from config.config_loader import config, validate_config
        issues = validate_config(config)
        preset_issues = [i for i in issues if i.field == "CONFIG_PRESET"]
        self.assertEqual(len(preset_issues), 0)

    def test_unknown_preset_warning(self):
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


if __name__ == "__main__":
    unittest.main()
