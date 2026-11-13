#!/usr/bin/env python3
# tests/test_config_loader.py
"""
测试配置加载器 (config/config_loader.py) 的功能
使用环境变量模拟，避免修改只读的全局 config 对象。
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.config_loader import (
    Settings,
    _convert_value_type,
    get_numeric_type_sets,
    validate_config,
)

_DEFAULT_ENV = {
    "ADMIN_IDS": "123456",
    "LLM_API_KEY": "sk-real-key",
    "ENABLE_LONG_TERM_MEMORY": "false",
    "ENABLE_ADAPTIVE_ROUTING": "true",
    "ROUTING_MODEL": "deepseek-chat",
    "LLM_MODEL": "deepseek-chat",
    "RAG_ENABLE_RERANK": "false",
    "RERANK_API_KEY": "",
    "IMAGE_CAPTION_PROVIDER": "mock",
    "BAIDU_OCR_API_KEY": "your_ocr_api_key",
    "BAIDU_IMAGE_CAPTION_API_KEY": "",
    "DASHSCOPE_API_KEY": "",
    "ENABLE_AGENT": "false",
    "WEB_SEARCH_API_TYPE": "aliyun_iqs",
    "ALIYUN_IQS_API_KEY": "",
    "CONTEXT_MAX_TURNS": "5",
    "MAX_CONTEXT_LENGTH": "2000",
    "AGENT_MAX_ITERATIONS": "10",
    "POKE_RESPONSE_MODE": "poke_back",
    "AUDIT_SUSPICIOUS_ACTION": "reject",
    "ALIYUN_IMAGE_CAPTION_APP_ID": "",
    "ALLOWED_GROUP_IDS": "111",
    "ALLOWED_FRIEND_IDS": "222",
    "ENABLE_WEB_SEARCH": "false",
}


class TestConfigLoader(unittest.TestCase):

    def test_parse_admin_ids_from_env(self):
        """测试从环境变量解析 admin_ids 列表"""
        with patch.dict("os.environ", {"ADMIN_IDS": "123456,  789012"}):
            settings = Settings()
            self.assertEqual(settings.admin_ids, [123456, 789012])

    def test_parse_allowed_group_ids_from_env(self):
        """测试从环境变量解析 allowed_group_ids（返回 set 类型）"""
        with patch.dict("os.environ", {"ALLOWED_GROUP_IDS": "111, 222,333"}):
            settings = Settings()
            self.assertEqual(settings.allowed_group_ids, {111, 222, 333})

    def test_parse_empty_group_ids(self):
        """测试空的环境变量（返回空 set）"""
        with patch.dict("os.environ", {"ALLOWED_GROUP_IDS": ""}):
            settings = Settings()
            self.assertEqual(settings.allowed_group_ids, set())

    def test_settings_defaults(self):
        """测试 Settings 默认值"""
        with patch.dict("os.environ", _DEFAULT_ENV):
            settings = Settings()
            self.assertEqual(settings.host, "0.0.0.0")
            self.assertEqual(settings.port, 8080)
            self.assertFalse(settings.enable_long_term_memory)
            self.assertEqual(settings.llm_model, "deepseek-chat")

    def test_validate_default_admin_warning(self):
        """测试配置校验能发现 admin_ids 仍为默认值 [987654321]"""
        env = dict(_DEFAULT_ENV)
        env["ADMIN_IDS"] = "987654321"
        with patch.dict("os.environ", env):
            settings = Settings()
            issues = validate_config(settings)
            error_issues = [i for i in issues if i.level == "error" and "ADMIN_IDS" in i.field]
            self.assertTrue(len(error_issues) > 0, "应该检测到默认管理员ID错误")

    def test_validate_missing_llm_key_error(self):
        """测试缺失 LLM API Key 时应报错"""
        env = dict(_DEFAULT_ENV)
        env["LLM_API_KEY"] = "sk-XXX"  # 占位符值
        with patch.dict("os.environ", env):
            settings = Settings()
            issues = validate_config(settings)
            llm_errors = [i for i in issues if i.level == "error" and "LLM_API_KEY" in i.field]
            self.assertTrue(len(llm_errors) > 0, "LLM API Key 为占位符时应报错")

    def test_validate_empty_llm_key_no_error(self):
        """空 LLM_KEY 但环境变量提供了真实值时不报错"""
        env = dict(_DEFAULT_ENV)
        env["LLM_API_KEY"] = "sk-a-really-long-real-key-12345"
        with patch.dict("os.environ", env):
            settings = Settings()
            issues = validate_config(settings)
            llm_errors = [i for i in issues if i.level == "error" and "LLM_API_KEY" in i.field]
            self.assertEqual(len(llm_errors), 0)

    def test_validate_no_warnings_with_good_config(self):
        """良好的配置不应产生 error 级别的问题"""
        env = dict(_DEFAULT_ENV)
        env["LLM_API_KEY"] = "sk-real-deepseek-key-1234567890"
        with patch.dict("os.environ", env):
            settings = Settings()
            issues = validate_config(settings)
            error_issues = [i for i in issues if i.level == "error"]
            # ADMIN_IDS 是真实的 123456，LLM_KEY 是真实的，不应有 error
            admin_errors = [i for i in error_issues if "ADMIN" in i.field]
            llm_errors = [i for i in error_issues if "API" in i.field]
            self.assertEqual(len(admin_errors), 0)
            self.assertEqual(len(llm_errors), 0)

    def test_parse_bool_env_vars(self):
        """测试布尔类型环境变量的解析"""
        with patch.dict("os.environ", {
            "ENABLE_LONG_TERM_MEMORY": "true",
            "ENABLE_AGENT": "true",
            "ENABLE_VISION": "false",
        }):
            settings = Settings()
            self.assertTrue(settings.enable_long_term_memory)

    def test_validate_empty_ai_retrieval_model_warns(self):
        """启用 AI 检索但模型为空时应产生 warning"""
        env = dict(_DEFAULT_ENV)
        env["ENABLE_AI_RETRIEVAL"] = "true"
        env["AI_RETRIEVAL_MODEL"] = ""
        with patch.dict("os.environ", env):
            settings = Settings()
            issues = validate_config(settings)
            hits = [i for i in issues if "AI_RETRIEVAL_MODEL" in i.field]
            self.assertTrue(len(hits) > 0, "AI 检索模型为空时应触发 warning")

    def test_validate_brave_without_key_warns(self):
        """使用 Brave 搜索但未配置 API Key 时应产生 warning"""
        env = dict(_DEFAULT_ENV)
        env["ENABLE_WEB_SEARCH"] = "true"
        env["WEB_SEARCH_API_TYPE"] = "brave"
        env["BRAVE_SEARCH_API_KEY"] = ""
        with patch.dict("os.environ", env):
            settings = Settings()
            issues = validate_config(settings)
            hits = [i for i in issues if "BRAVE_SEARCH_API_KEY" in i.field]
            self.assertTrue(len(hits) > 0, "Brave 未配置 Key 时应触发 warning")

    def test_validate_brave_with_key_no_warning(self):
        """使用 Brave 搜索且已配置 API Key 时不产生对应 warning"""
        env = dict(_DEFAULT_ENV)
        env["ENABLE_WEB_SEARCH"] = "true"
        env["WEB_SEARCH_API_TYPE"] = "brave"
        env["BRAVE_SEARCH_API_KEY"] = "BSA-real-key"
        with patch.dict("os.environ", env):
            settings = Settings()
            issues = validate_config(settings)
            hits = [i for i in issues if "BRAVE_SEARCH_API_KEY" in i.field]
            self.assertEqual(len(hits), 0)

    def test_validate_tavily_without_key_warns(self):
        """使用 Tavily 搜索但未配置 API Key 时应产生 warning"""
        env = dict(_DEFAULT_ENV)
        env["ENABLE_WEB_SEARCH"] = "true"
        env["WEB_SEARCH_API_TYPE"] = "tavily"
        env["TAVILY_API_KEY"] = ""
        with patch.dict("os.environ", env):
            settings = Settings()
            issues = validate_config(settings)
            hits = [i for i in issues if "TAVILY_API_KEY" in i.field]
            self.assertTrue(len(hits) > 0, "Tavily 未配置 Key 时应触发 warning")

    def test_validate_zero_agent_tool_timeout_warns(self):
        """Agent 工具超时为 0 时应产生 warning（所有工具调用立即超时）"""
        env = dict(_DEFAULT_ENV)
        env["AGENT_TOOL_TIMEOUT"] = "0"
        with patch.dict("os.environ", env):
            settings = Settings()
            issues = validate_config(settings)
            hits = [i for i in issues if "AGENT_TOOL_TIMEOUT" in i.field]
            self.assertTrue(len(hits) > 0, "工具超时为 0 时应触发 warning")

    def test_validate_nonpositive_ratelimit_warns(self):
        """限流窗口非正时应产生 warning（运行时钳制回退 60s，行为与预期不符）"""
        env = dict(_DEFAULT_ENV)
        env["ENABLE_RATELIMIT"] = "true"
        env["RATELIMIT_WINDOW"] = "0"
        with patch.dict("os.environ", env):
            settings = Settings()
            issues = validate_config(settings)
            hits = [i for i in issues if "RATELIMIT_WINDOW" in i.field]
            self.assertTrue(len(hits) > 0, "限流窗口为 0 时应触发 warning")

    def test_parse_int_env_vars(self):
        """测试整数类型环境变量的解析"""
        with patch.dict("os.environ", {
            "PORT": "9090",
            "LLM_TIMEOUT": "120",
            "CONTEXT_MAX_TURNS": "10",
        }):
            settings = Settings()
            self.assertEqual(settings.port, 9090)
            self.assertEqual(settings.llm_timeout, 120)
            self.assertEqual(settings.context_max_turns, 10)

    def test_create_settings_from_env(self):
        """测试 Settings 从环境变量读取配置"""
        with patch("config.config_loader.dotenv_values", return_value={}), \
             patch.dict("os.environ", {"LLM_MODEL": "gpt-4"}):
            s = Settings()
            self.assertEqual(s.llm_model, "gpt-4")

    def test_get_settings_singleton(self):
        """测试 get_settings 返回同一实例"""
        from config.config_loader import get_settings
        s1 = get_settings()
        s2 = get_settings()
        self.assertIs(s1, s2)

    def test_numeric_type_sets_derived_from_annotations(self):
        """INT/FLOAT 集合应由 Settings 注解自动派生，且与字段真实类型一致"""
        int_fields, float_fields = get_numeric_type_sets()
        # 已知的 int/float 字段应被正确分类
        self.assertIn("port", int_fields)
        self.assertIn("max_context_length", int_fields)
        self.assertIn("routing_temperature", float_fields)
        self.assertIn("memory_rank_weight_sim", float_fields)
        # 浮点权重不得出现在 INT 集合（历史 Bug：双登记导致 int() 截断）
        self.assertNotIn("memory_rank_weight_sim", int_fields)
        self.assertNotIn("memory_rank_role_bonus", int_fields)
        # 注解为 int 的字段不得误入 FLOAT（历史误分类）
        self.assertNotIn("llm_http_keepalive_expiry", float_fields)

    def test_convert_value_type_float_not_truncated(self):
        """回归：WebUI 写入浮点权重 0.3 不应被 int() 截断为 0"""
        self.assertEqual(_convert_value_type("memory_rank_weight_sim", 0.3), 0.3)
        self.assertEqual(_convert_value_type("memory_rank_role_bonus", "0.1"), 0.1)

    def test_convert_numeric_list_keeps_namespaced_ids(self):
        """回归：数字列表字段含平台命名空间 ID 时不应抛 ValueError"""
        self.assertEqual(
            _convert_value_type("allowed_group_ids", ["123", "qqbot:g:abc"]),
            [123, "qqbot:g:abc"],
        )

    def test_load_json_overrides_tolerates_namespaced_lists(self):
        """回归：settings.json 的开关不应因列表里的命名空间 ID 被整体丢弃"""
        import json
        import tempfile

        from config import config_loader as cl

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "settings.json"
            path.write_text(
                json.dumps(
                    {
                        "qqbot_enable": True,
                        "allowed_group_ids": ["qqbot:g:abc", "123"],
                    }
                ),
                encoding="utf-8",
            )
            with patch.object(cl, "SETTINGS_JSON_PATH", path):
                data = cl._load_json_overrides()
        self.assertTrue(data.get("qqbot_enable"))
        self.assertEqual(data.get("allowed_group_ids"), ["qqbot:g:abc", 123])


if __name__ == "__main__":
    unittest.main()
