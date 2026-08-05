#!/usr/bin/env python3
# tests/core/test_plugin_base.py
"""
测试插件基类（core/plugins/base.py）。

覆盖范围：
  - AgentPlugin 基类可实例化
  - 各钩子方法的默认空实现不报错
  - 子类正确重写钩子方法
  - 元数据属性（name、version、description）
  - 消息保护标记（_plugin_meta）
  - 各钩子参数签名正确
"""
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestAgentPluginBase(unittest.TestCase):
    """测试 AgentPlugin 抽象基类"""

    def setUp(self):
        from core.plugins.base import AgentPlugin
        self.AgentPlugin = AgentPlugin

    def test_can_instantiate_base(self):
        """AgentPlugin 可以直接实例化（所有钩子默认空实现）"""
        plugin = self.AgentPlugin()
        self.assertIsInstance(plugin, self.AgentPlugin)

    def test_default_empty_hooks_do_not_raise(self):
        """所有钩子默认空实现，调用不报错"""
        import asyncio
        plugin = self.AgentPlugin()
        messages = []
        ctx = {}

        async def run_hooks():
            await plugin.on_after_compaction(messages, ctx)
            await plugin.on_before_llm(messages, ctx)
            await plugin.on_before_tool("test_tool", {}, ctx)
            result = await plugin.on_after_tool("test_tool", "result", ctx)
            await plugin.on_before_output(messages, ctx)
            return result

        result = asyncio.run(run_hooks())
        self.assertIsNone(result)

    def test_subclass_with_custom_hooks(self):
        """子类重写钩子后正常执行"""
        import asyncio

        class CustomPlugin(self.AgentPlugin):
            name = "custom"
            description = "Custom test plugin"

            async def on_before_llm(self, messages, ctx):
                messages.append({"role": "user", "content": "injected"})

            async def on_after_tool(self, tool_name, result, ctx):
                return f"modified:{result}"

        plugin = CustomPlugin()
        self.assertEqual(plugin.name, "custom")
        self.assertEqual(plugin.version, "1.0.0")
        self.assertEqual(plugin.description, "Custom test plugin")

        messages = []
        ctx = {}

        async def run():
            await plugin.on_before_llm(messages, ctx)
            result = await plugin.on_after_tool("search", "原始结果", ctx)
            return messages, result

        msgs, result = asyncio.run(run())
        self.assertEqual(len(msgs), 1)
        self.assertEqual(msgs[0]["content"], "injected")
        self.assertEqual(result, "modified:原始结果")

    def test_name_empty_auto_set(self):
        """name 为空时归档代码自动设置"""
        # 注册表会在 register() 时自动填充 name
        # 测试默认 name 为空字符串
        plugin = self.AgentPlugin()
        self.assertEqual(plugin.name, "")

    def test_version_default(self):
        """version 默认值为 1.0.0"""
        plugin = self.AgentPlugin()
        self.assertEqual(plugin.version, "1.0.0")

    def test_metadata_override(self):
        """子类可覆盖所有元数据"""

        class SpecificPlugin(self.AgentPlugin):
            name = "specific"
            version = "2.1.0"
            description = "特定版本"

        plugin = SpecificPlugin()
        self.assertEqual(plugin.name, "specific")
        self.assertEqual(plugin.version, "2.1.0")
        self.assertEqual(plugin.description, "特定版本")

    def test_on_before_llm_receives_mutable_messages(self):
        """on_before_llm 接收的 messages 列表是可变的，插入操作生效"""
        import asyncio

        class InjectPlugin(self.AgentPlugin):
            name = "inject"

            async def on_before_llm(self, messages, ctx):
                messages.insert(1, {"role": "system", "content": "injected"})

        plugin = InjectPlugin()
        messages = [
            {"role": "system", "content": "原始提示"},
            {"role": "user", "content": "你好"},
        ]
        ctx = {}

        asyncio.run(plugin.on_before_llm(messages, ctx))
        self.assertEqual(len(messages), 3)
        self.assertEqual(messages[1]["role"], "system")
        self.assertEqual(messages[1]["content"], "injected")

    def test_on_before_tool_receives_mutable_arguments(self):
        """on_before_tool 接收的 arguments 字典可变"""
        import asyncio

        class ModifyArgsPlugin(self.AgentPlugin):
            name = "modify_args"

            async def on_before_tool(self, tool_name, arguments, ctx):
                arguments["max_results"] = 3

        plugin = ModifyArgsPlugin()
        args = {"query": "test", "max_results": 10}
        ctx = {}

        asyncio.run(plugin.on_before_tool("search", args, ctx))
        self.assertEqual(args["max_results"], 3)

    def test_on_after_tool_return_none_keeps_original(self):
        """on_after_tool 返回 None 时使用原始结果"""
        import asyncio

        class PassthroughPlugin(self.AgentPlugin):
            name = "passthrough"

        plugin = PassthroughPlugin()
        result = asyncio.run(
            plugin.on_after_tool("search", "原始结果", {})
        )
        self.assertIsNone(result)

    def test_on_after_tool_return_string_replaces_result(self):
        """on_after_tool 返回字符串时替换原始结果"""
        import asyncio

        class ReplacePlugin(self.AgentPlugin):
            name = "replace"

            async def on_after_tool(self, tool_name, result, ctx):
                return f"替换后:{result}"

        plugin = ReplacePlugin()
        result = asyncio.run(
            plugin.on_after_tool("fetch", "http://example.com", {})
        )
        self.assertEqual(result, "替换后:http://example.com")

    def test_plugin_meta_marker(self):
        """_plugin_meta 标记可被设定在消息字典中"""
        msg = {
            "role": "system",
            "content": "保护消息",
            "_plugin_meta": True,
        }
        self.assertTrue(msg.get("_plugin_meta"))

    def test_plugin_ctx_structure(self):
        """ctx 字典应包含 conversation_id、iteration、plugin_data"""
        import asyncio

        class CtxCheckPlugin(self.AgentPlugin):
            name = "ctx_check"

            async def on_before_llm(self, messages, ctx):
                assert "conversation_id" in ctx
                assert "iteration" in ctx
                assert "plugin_data" in ctx
                assert isinstance(ctx["plugin_data"], dict)

        plugin = CtxCheckPlugin()
        ctx = {
            "conversation_id": "test_conv",
            "iteration": 1,
            "plugin_data": {},
        }
        asyncio.run(plugin.on_before_llm([], ctx))


class TestPluginHookSignatures(unittest.TestCase):
    """验证钩子方法的参数签名正确性"""

    def setUp(self):
        from core.plugins.base import AgentPlugin
        self.AgentPlugin = AgentPlugin

    def test_on_after_compaction_signature(self):
        """on_after_compaction(self, messages, ctx)"""

        class TestPlugin(self.AgentPlugin):
            async def on_after_compaction(self, messages, ctx):
                pass

        import inspect
        sig = inspect.signature(TestPlugin.on_after_compaction)
        params = list(sig.parameters.keys())
        self.assertEqual(params, ["self", "messages", "ctx"])

    def test_on_before_llm_signature(self):
        """on_before_llm(self, messages, ctx)"""

        class TestPlugin(self.AgentPlugin):
            async def on_before_llm(self, messages, ctx):
                pass

        import inspect
        sig = inspect.signature(TestPlugin.on_before_llm)
        params = list(sig.parameters.keys())
        self.assertEqual(params, ["self", "messages", "ctx"])

    def test_on_before_tool_signature(self):
        """on_before_tool(self, tool_name, arguments, ctx)"""

        class TestPlugin(self.AgentPlugin):
            async def on_before_tool(self, tool_name, arguments, ctx):
                pass

        import inspect
        sig = inspect.signature(TestPlugin.on_before_tool)
        params = list(sig.parameters.keys())
        self.assertEqual(params, ["self", "tool_name", "arguments", "ctx"])

    def test_on_after_tool_signature(self):
        """on_after_tool(self, tool_name, result, ctx)"""

        class TestPlugin(self.AgentPlugin):
            async def on_after_tool(self, tool_name, result, ctx):
                pass

        import inspect
        sig = inspect.signature(TestPlugin.on_after_tool)
        params = list(sig.parameters.keys())
        self.assertEqual(params, ["self", "tool_name", "result", "ctx"])

    def test_on_before_output_signature(self):
        """on_before_output(self, messages, ctx)"""

        class TestPlugin(self.AgentPlugin):
            async def on_before_output(self, messages, ctx):
                pass

        import inspect
        sig = inspect.signature(TestPlugin.on_before_output)
        params = list(sig.parameters.keys())
        self.assertEqual(params, ["self", "messages", "ctx"])


if __name__ == "__main__":
    unittest.main()
