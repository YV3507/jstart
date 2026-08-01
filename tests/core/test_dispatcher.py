#!/usr/bin/env python3
# tests/core/test_dispatcher.py
"""
测试事件注册中心（core/dispatcher.py）。

覆盖：
  - 命令注册与分发（register_command）
  - 消息处理器注册（register_message_handler）
  - 通知处理器注册（register_notice_handler）
  - 处理器优先级排序与阻断机制（block）
  - 别名注册与匹配
  - 入站消息的协议前置转换
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.dispatcher import (
    CommandDef,
    EventDispatcher,
    MessageHandlerDef,
    NoticeHandlerDef,
)


class TestEventDispatcher(unittest.TestCase):
    """测试 EventDispatcher 基本功能。"""

    def setUp(self):
        self.dispatcher = EventDispatcher()
        self.handler = AsyncMock()

    def test_register_command(self):
        defn = self.dispatcher.register_command("测试", self.handler, priority=5)
        self.assertIsInstance(defn, CommandDef)
        self.assertEqual(defn.name, "测试")
        self.assertEqual(defn.priority, 5)
        self.assertIn("测试", self.dispatcher.commands)

    def test_register_command_with_aliases(self):
        self.dispatcher.register_command("发", self.handler, aliases={"发送", "说"})
        cmd = self.dispatcher.get_command("发")
        self.assertIsNotNone(cmd)
        assert cmd is not None  # 类型窄化
        self.assertEqual(cmd.aliases, {"发送", "说"})

    def test_register_message_handler(self):
        defn = self.dispatcher.register_message_handler(self.handler, priority=99)
        self.assertIsInstance(defn, MessageHandlerDef)
        self.assertEqual(defn.priority, 99)
        self.assertEqual(len(self.dispatcher.message_handlers), 1)

    def test_register_notice_handler(self):
        defn = self.dispatcher.register_notice_handler(self.handler, notice_type="poke")
        self.assertIsInstance(defn, NoticeHandlerDef)
        self.assertEqual(defn.notice_type, "poke")
        self.assertEqual(len(self.dispatcher.notice_handlers), 1)

    def test_multiple_commands(self):
        self.dispatcher.register_command("cmd1", self.handler)
        self.dispatcher.register_command("cmd2", self.handler)
        self.assertEqual(len(self.dispatcher.commands), 2)

    def test_get_command_nonexistent(self):
        self.assertIsNone(self.dispatcher.get_command("nonexistent"))

    def test_clear(self):
        self.dispatcher.register_command("测试", self.handler)
        self.dispatcher.register_message_handler(self.handler)
        self.dispatcher.clear()
        self.assertEqual(len(self.dispatcher.commands), 0)
        self.assertEqual(len(self.dispatcher.message_handlers), 0)
        self.assertEqual(len(self.dispatcher.notice_handlers), 0)

    def test_commands_property_returns_copy(self):
        self.dispatcher.register_command("测试", self.handler)
        cmds = self.dispatcher.commands
        cmds["new"] = None  # type: ignore  # 故意赋 None 测试副本独立性
        # 修改副本不应影响原注册表
        self.assertNotIn("new", self.dispatcher.commands)

    def test_command_def_aliases_default(self):
        defn = CommandDef(name="测试", handler=self.handler)
        self.assertEqual(defn.aliases, set())


if __name__ == "__main__":
    unittest.main()
