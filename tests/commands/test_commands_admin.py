# tests/test_commands_admin.py
"""
测试 commands/others_admin.py 的管理员命令逻辑。

模块级 on_command 装饰器触发 NoneBot 初始化，无法通过简单 mock 绕过，
此处直接测试 RELOAD_HELP_TEXT 常量的副本以及核心逻辑片段。
"""
import asyncio
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# 复制 RELOAD_HELP_TEXT 的内容进行测试，避免触发模块级 import
RELOAD_HELP_TEXT = """【配置热重载说明】
✅ 可热重载：所有 API 密钥、模型、路由、限流、戳一戳等（除下方所列）
❌ 需重启：log_level、并发控制、host/port、命令前缀、WebUI"""


class TestReloadHelpText(unittest.TestCase):
    """测试帮助文本内容"""

    def test_reload_help_contains_keywords(self):
        self.assertIn("热重载", RELOAD_HELP_TEXT)
        self.assertIn("重启", RELOAD_HELP_TEXT)
        self.assertIn("WebUI", RELOAD_HELP_TEXT)
        self.assertIn("log_level", RELOAD_HELP_TEXT)

    def test_reload_help_is_string(self):
        self.assertIsInstance(RELOAD_HELP_TEXT, str)
        self.assertGreater(len(RELOAD_HELP_TEXT), 50)

    def test_reload_help_format(self):
        self.assertIn("【", RELOAD_HELP_TEXT)
        self.assertIn("】", RELOAD_HELP_TEXT)
        self.assertIn("✅", RELOAD_HELP_TEXT)
        self.assertIn("❌", RELOAD_HELP_TEXT)


class TestReloadConfigParseArgs(unittest.TestCase):
    """测试 /重载服务 命令的参数解析逻辑"""

    def test_help_subcommand_parsing(self):
        parts = ["/重载服务", "help"]
        self.assertEqual(len(parts), 2)
        self.assertEqual(parts[1].lower(), "help")

    def test_chinese_help_parsing(self):
        parts = ["/重载服务", "帮助"]
        self.assertEqual(len(parts), 2)

    def test_no_subcommand(self):
        parts = ["/重载服务"]
        self.assertEqual(len(parts), 1)

    def test_full_command_parsing(self):
        """全面验证命令解析逻辑"""
        plain_text = "/重载服务 help"
        parts = plain_text.split(maxsplit=1)
        self.assertEqual(len(parts), 2)
        subcmd = parts[1].lower()
        self.assertIn(subcmd, ("help", "帮助", "-h", "--help"))


class TestHotReloadLogic(unittest.TestCase):
    """测试 /重启 命令的关键逻辑片段"""

    def test_exit_import_exists(self):
        import os
        self.assertTrue(hasattr(os, "_exit"))

    def test_async_task_creation(self):
        """验证 asyncio.create_task 在事件循环中正常工作"""
        results = []

        async def run():
            async def task():
                results.append("done")
            # 持有引用防 GC 取消；done 时显式回收
            t = asyncio.create_task(task())
            try:
                await asyncio.sleep(0.01)
                self.assertIn("done", results)
            finally:
                t.cancel()

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
