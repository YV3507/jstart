#!/usr/bin/env python3
# tests/utils/test_hot_reload.py
"""
测试热重载流程

覆盖：
  - cache_registry 注册与清理机制
  - 服务定位器的清空与重新初始化
  - 配置重载后的值更新
  - 多个缓存清理器的协同工作
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from utils.infra.cache_registry import clear_all_caches, register_cache_cleaner
from utils.state.domains import GlobalState

_global_state = GlobalState()


class TestCacheRegistry(unittest.TestCase):

    def setUp(self):
        _global_state.cache_cleaners.clear()

    def tearDown(self):
        _global_state.cache_cleaners.clear()

    def test_register_single_cleaner(self):
        cleaned = []

        def my_cleaner():
            cleaned.append(True)

        register_cache_cleaner(my_cleaner)
        self.assertEqual(len(_global_state.cache_cleaners), 1)

        clear_all_caches()
        self.assertTrue(cleaned)

    def test_register_multiple_cleaners(self):
        results = []

        def cleaner_a():
            results.append("a")

        def cleaner_b():
            results.append("b")

        register_cache_cleaner(cleaner_a)
        register_cache_cleaner(cleaner_b)
        self.assertEqual(len(_global_state.cache_cleaners), 2)

        clear_all_caches()
        self.assertEqual(results, ["a", "b"])

    def test_duplicate_registration_prevented(self):
        cleaned_count = [0]

        def my_cleaner():
            cleaned_count[0] += 1

        register_cache_cleaner(my_cleaner)
        register_cache_cleaner(my_cleaner)
        self.assertEqual(len(_global_state.cache_cleaners), 1)

        clear_all_caches()
        self.assertEqual(cleaned_count[0], 1)

    def test_cleaner_failure_does_not_block_others(self):
        results = []

        def failing_cleaner():
            raise RuntimeError("模拟清理失败")

        def normal_cleaner():
            results.append("ok")

        register_cache_cleaner(failing_cleaner)
        register_cache_cleaner(normal_cleaner)

        clear_all_caches()
        self.assertEqual(results, ["ok"])

    def test_clear_all_caches_with_empty_registry(self):
        clear_all_caches()


class TestServiceReinitialization(unittest.TestCase):

    def setUp(self):
        _global_state.cache_cleaners.clear()

    def tearDown(self):
        _global_state.cache_cleaners.clear()

    def test_registry_clear_and_re_register(self):
        from base.service_registry import registry

        original_keys = set(registry._services.keys())

        registry._services.clear()
        self.assertEqual(len(registry._services), 0)

        class MockService:
            pass

        registry.register("test_svc", MockService())
        self.assertIn("test_svc", registry._services)
        self.assertIsInstance(registry.typed_get("test_svc", MockService), MockService)

        registry._services.clear()
        for key in original_keys:
            if key != "test_svc":
                registry._services[key] = MagicMock()

    def test_typed_get_or_none_returns_none_for_missing(self):
        from base.service_registry import registry
        result = registry.typed_get_or_none("nonexistent_service_xyz", object)
        self.assertIsNone(result)

    def test_has_service_check(self):
        from base.service_registry import registry
        registry.register("_test_has_svc", object())
        self.assertTrue(registry.has("_test_has_svc"))
        self.assertFalse(registry.has("_nonexistent_svc"))
        del registry._services["_test_has_svc"]


class TestConfigReload(unittest.TestCase):

    def test_settings_reload_preserves_structure(self):
        from config.config_loader import Settings
        settings = Settings()
        self.assertIsNotNone(settings.host)
        self.assertIsNotNone(settings.port)
        self.assertIsNotNone(settings.llm_model)

    def test_json_override_whitelist_filtering(self):
        """settings.json 中的非可写字段被 _load_json_overrides 过滤"""
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        from config import config_loader as loader
        from config.field_registry import WRITABLE_FIELDS, sync_webui_editable_fields

        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / "settings.json"
            # host 为 read_only（不在可写白名单），llm_model 为可写字段
            target.write_text(json.dumps({
                "llm_model": "gpt-4o-mini",
                "host": "127.0.0.1",
            }), encoding="utf-8")

            # 保存原始状态并在 finally 中还原：sync_webui_editable_fields 会原地填充
            # 全局 WRITABLE_FIELDS，若不还原会污染其他测试。
            original = set(WRITABLE_FIELDS)
            try:
                sync_webui_editable_fields()
                with patch.object(loader, "SETTINGS_JSON_PATH", target):
                    overrides = loader._load_json_overrides()
                self.assertIn("llm_model", overrides,
                              "可写字段应被加载")
                self.assertNotIn("host", overrides,
                                 "read_only 字段不在 WRITABLE_FIELDS 中，应被过滤")
            finally:
                WRITABLE_FIELDS.clear()
                WRITABLE_FIELDS.update(original)

    def test_convert_value_type_int_fields(self):
        from config.config_loader import _convert_value_type
        self.assertEqual(_convert_value_type("port", "8080"), 8080)
        self.assertEqual(_convert_value_type("port", 8080), 8080)
        self.assertEqual(_convert_value_type("llm_timeout", "60"), 60)

    def test_convert_value_type_float_fields(self):
        from config.config_loader import _convert_value_type
        self.assertAlmostEqual(_convert_value_type("routing_temperature", "0.5"), 0.5)
        self.assertAlmostEqual(_convert_value_type("memory_summary_task_pause", "2.0"), 2.0)

    def test_convert_value_type_numeric_list_fields(self):
        from config.config_loader import _convert_value_type
        result = _convert_value_type("admin_ids", "123,456,789")
        self.assertEqual(result, [123, 456, 789])

        result = _convert_value_type("admin_ids", [123, 456])
        self.assertEqual(result, [123, 456])

    def test_convert_value_type_passthrough(self):
        from config.config_loader import _convert_value_type
        self.assertEqual(_convert_value_type("system_prompt", "hello"), "hello")
        self.assertEqual(_convert_value_type("unknown_field", 123), 123)


class TestMetaGeneratedFields(unittest.TestCase):
    """从 test_hot_reload_config.py 合并而来"""

    def test_meta_generated_fields_exist(self):
        """验证自动生成的字段类型和默认值"""
        import config as default_config
        from config.config_loader import Settings
        s = Settings()
        self.assertEqual(s.host, default_config.HOST)
        self.assertEqual(s.port, default_config.PORT)
        self.assertEqual(s.llm_timeout, default_config.LLM_TIMEOUT)

    def test_lambda_captures_module_ref_not_value(self):
        """验证 lambda 捕获的是模块引用，不是值"""
        import config as default_config
        from config.config_loader import _create_settings
        old_host = default_config.HOST
        try:
            default_config.HOST = "_MODULE_REF_TEST_"
            new_settings = _create_settings()
            self.assertEqual(new_settings.host, "_MODULE_REF_TEST_")
        finally:
            default_config.HOST = old_host


if __name__ == "__main__":
    unittest.main()
