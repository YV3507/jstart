#!/usr/bin/env python3
# tests/core/test_agent_hook_mixin.py
"""
测试 AgentHookMixin（core/services/agent_hook_mixin.py）。

覆盖范围：
  - 各钩子的安全触发（异常隔离、超时降级）
  - on_before_llm 修改 messages
  - on_before_tool 修改 arguments
  - on_after_tool 链式返回值
  - on_before_output 修改最终消息
  - 异常插件不影响后续插件
  - 超时插件被跳过
  - 插件未启用时不触发任何钩子
"""
import asyncio
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.config_view import AgentServiceConfig

# ── 测试用插件 ─────────────────────────────────────────────────

class SimpleInjectPlugin:
    """模拟插件：在 before_llm 中注入消息"""
    name = "inject"

    async def on_after_compaction(self, messages, ctx):
        pass

    async def on_before_llm(self, messages, ctx):
        messages.append({"role": "user", "content": "from_plugin"})

    async def on_before_tool(self, tool_name, arguments, ctx):
        arguments["plugin_modified"] = True

    async def on_after_tool(self, tool_name, result, ctx):
        return f"modified:{result}"

    async def on_before_output(self, messages, ctx):
        if messages:
            last = messages[-1]
            if last.get("content"):
                last["content"] += "\n[插件附加]"


class FailingPlugin:
    """模拟插件：所有钩子都抛异常"""
    name = "failing"

    async def on_after_compaction(self, messages, ctx):
        raise RuntimeError("Intentional failure")

    async def on_before_llm(self, messages, ctx):
        raise RuntimeError("Intentional failure")

    async def on_before_tool(self, tool_name, arguments, ctx):
        raise RuntimeError("Intentional failure")

    async def on_after_tool(self, tool_name, result, ctx):
        raise RuntimeError("Intentional failure")

    async def on_before_output(self, messages, ctx):
        raise RuntimeError("Intentional failure")


class TimeoutPlugin:
    """模拟插件：所有钩子都超时"""
    name = "timeout"

    async def on_after_compaction(self, messages, ctx):
        await asyncio.sleep(10)

    async def on_before_llm(self, messages, ctx):
        await asyncio.sleep(10)

    async def on_before_tool(self, tool_name, arguments, ctx):
        await asyncio.sleep(10)

    async def on_after_tool(self, tool_name, result, ctx):
        await asyncio.sleep(10)
        return "should_not_reach"

    async def on_before_output(self, messages, ctx):
        await asyncio.sleep(10)


class ChainPluginA:
    """模拟插件：在 after_tool 链中加前缀"""
    name = "chain_a"

    async def on_after_tool(self, tool_name, result, ctx):
        return f"A:{result}"


class ChainPluginB:
    """模拟插件：在 after_tool 链中再加前缀"""
    name = "chain_b"

    async def on_after_tool(self, tool_name, result, ctx):
        return f"B:{result}"


# ── 测试宿主 ───────────────────────────────────────────────────

_MOCK_PLUGIN_CFG = AgentServiceConfig(
    enable_plugin_system=True,
    plugin_enable_list=[],
    plugin_disable_list=[],
    plugin_hook_timeout=1.0,  # 1秒超时便于测试
)


def make_mock_registry(plugins: list):
    """创建一个带有指定插件列表的模拟注册表"""
    registry = MagicMock()
    registry.get_enabled.return_value = plugins
    return registry


# ── 测试主体 ────────────────────────────────────────────────────

class TestAgentHookMixin(unittest.TestCase):
    """AgentHookMixin 钩子触发测试"""

    def setUp(self):
        from core.services.agent_hook_mixin import AgentHookMixin

        class TestHost(AgentHookMixin):
            def _get_cfg(self):
                return _MOCK_PLUGIN_CFG

        self.host = TestHost()
        # 跳过插件目录发现，直接设置模拟注册表
        self.host._hook_registry = make_mock_registry([SimpleInjectPlugin()])

    # ── before_llm ──────────────────────────────────────────

    def test_before_llm_modifies_messages(self):
        """on_before_llm 可向 messages 注入内容"""
        messages = [{"role": "user", "content": "你好"}]
        ctx = {"conversation_id": "test", "iteration": 1, "plugin_data": {}}

        asyncio.run(self.host._trigger_before_llm(messages, ctx))
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[1]["content"], "from_plugin")

    # ── before_tool ─────────────────────────────────────────

    def test_before_tool_modifies_arguments(self):
        """on_before_tool 可修改 arguments 字典"""
        arguments = {"query": "test"}
        ctx = {"conversation_id": "test", "iteration": 1, "plugin_data": {}}

        asyncio.run(
            self.host._trigger_before_tool("search", arguments, ctx)
        )
        self.assertTrue(arguments.get("plugin_modified"))

    # ── after_tool ──────────────────────────────────────────

    def test_after_tool_modifies_result(self):
        """on_after_tool 可修改工具返回结果"""
        ctx = {"conversation_id": "test", "iteration": 1, "plugin_data": {}}

        result = asyncio.run(
            self.host._trigger_after_tool("search", "原始结果", ctx)
        )
        self.assertEqual(result, "modified:原始结果")

    # ── before_output ───────────────────────────────────────

    def test_before_output_modifies_last_message(self):
        """on_before_output 可修改最终消息"""
        messages = [
            {"role": "assistant", "content": "这是回复"},
        ]
        ctx = {
            "conversation_id": "test",
            "iteration": 1,
            "plugin_data": {},
            "final_answer": "这是回复",
        }

        asyncio.run(self.host._trigger_before_output(messages, ctx))
        self.assertIn("[插件附加]", messages[-1]["content"])


class TestHookExceptionIsolation(unittest.TestCase):
    """异常隔离测试：单个插件故障不影响其他插件"""

    def setUp(self):
        from core.services.agent_hook_mixin import AgentHookMixin

        class TestHost(AgentHookMixin):
            def _get_cfg(self):
                return _MOCK_PLUGIN_CFG

        self.host = TestHost()

    def test_failing_plugin_does_not_block_others(self):
        """异常插件不阻塞后续正常插件"""
        self.host._hook_registry = make_mock_registry([
            FailingPlugin(),
            SimpleInjectPlugin(),
        ])
        messages = [{"role": "user", "content": "你好"}]
        ctx = {"conversation_id": "test", "iteration": 1, "plugin_data": {}}

        # 不抛出异常
        asyncio.run(self.host._trigger_before_llm(messages, ctx))
        # 正常插件的修改仍生效
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[1]["content"], "from_plugin")

    def test_after_tool_fallback_on_exception(self):
        """on_after_tool 异常时回退到原始值"""
        self.host._hook_registry = make_mock_registry([
            FailingPlugin(),
        ])
        ctx = {"conversation_id": "test", "iteration": 1, "plugin_data": {}}

        result = asyncio.run(
            self.host._trigger_after_tool("search", "原始结果", ctx)
        )
        # 异常时返回原始结果
        self.assertEqual(result, "原始结果")

    def test_timeout_plugin_is_skipped(self):
        """超时插件被静默跳过"""
        self.host._hook_registry = make_mock_registry([
            TimeoutPlugin(),
            SimpleInjectPlugin(),
        ])
        messages = [{"role": "user", "content": "你好"}]
        ctx = {"conversation_id": "test", "iteration": 1, "plugin_data": {}}

        # 超时后正常插件的修改仍生效
        asyncio.run(self.host._trigger_before_llm(messages, ctx))
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[1]["content"], "from_plugin")


class TestHookChain(unittest.TestCase):
    """链式钩子测试"""

    def setUp(self):
        from core.services.agent_hook_mixin import AgentHookMixin

        class TestHost(AgentHookMixin):
            def _get_cfg(self):
                return _MOCK_PLUGIN_CFG

        self.host = TestHost()

    def test_after_tool_chaining(self):
        """多个 on_after_tool 插件链式传递结果"""
        self.host._hook_registry = make_mock_registry([
            ChainPluginA(),
            ChainPluginB(),
        ])
        ctx = {"conversation_id": "test", "iteration": 1, "plugin_data": {}}

        result = asyncio.run(
            self.host._trigger_after_tool("search", "原始结果", ctx)
        )
        # A 先处理为 "A:原始结果"，B 再处理为 "B:A:原始结果"
        self.assertEqual(result, "B:A:原始结果")

    def test_after_tool_chain_passthrough_on_none(self):
        """插件返回 None 时传递上一步结果不变"""
        # ChainPluginA 返回 "A:原始结果"，用 PassThroughPlugin（返回None）看结果
        class PassThroughPlugin:
            name = "passthrough"
            async def on_after_tool(self, tool_name, result, ctx):
                return None

        self.host._hook_registry = make_mock_registry([
            ChainPluginA(),
            PassThroughPlugin(),
        ])
        ctx = {"conversation_id": "test", "iteration": 1, "plugin_data": {}}

        result = asyncio.run(
            self.host._trigger_after_tool("search", "原始结果", ctx)
        )
        self.assertEqual(result, "A:原始结果")


class TestInternalMessageFieldsStripped(unittest.TestCase):
    """插件注入消息的内部字段不得发往 Provider。

    契约：插件用 `_plugin_meta=True` 声明"受保护、不被压缩回收"
    （core/plugins/base.py），该标记是**本地字段**。若随消息一起发给 Provider，
    会污染请求序列化与前缀缓存键，部分严格 Provider 直接报错。
    """

    def test_plugin_meta_and_created_at_stripped(self):
        from core.services.agent import _strip_internal_fields

        messages = [
            {"role": "system", "content": "系统提示"},
            {"role": "user", "content": "插件注入", "_plugin_meta": True},
            {"role": "tool", "content": "结果", "tool_call_id": "t1", "_created_at": 123.0},
        ]
        stripped = _strip_internal_fields(messages)

        self.assertEqual(len(stripped), 3)
        for msg in stripped:
            self.assertNotIn("_plugin_meta", msg)
            self.assertNotIn("_created_at", msg)
        # 业务字段必须原样保留（浅拷贝，不改原列表）
        self.assertEqual(stripped[1]["content"], "插件注入")
        self.assertEqual(stripped[2]["tool_call_id"], "t1")
        self.assertIn("_plugin_meta", messages[1])
        self.assertIsNot(messages[0], stripped[0])

    def test_disabled_system_registry_is_empty(self):
        """插件系统关闭 → 钩子可调用但没有任何插件（空注册表）"""
        from core.services.agent_hook_mixin import AgentHookMixin

        class TestHost(AgentHookMixin):
            def _get_cfg(self):
                return AgentServiceConfig(enable_plugin_system=False)

        host = TestHost()
        asyncio.run(host._ensure_hook_registry())
        assert host._hook_registry is not None
        self.assertEqual(host._hook_registry.get_enabled(), [])


class TestHookDisabledSystem(unittest.TestCase):
    """插件系统关闭时测试"""

    def setUp(self):
        from core.services.agent_hook_mixin import AgentHookMixin

        class TestHost(AgentHookMixin):
            def _get_cfg(self):
                return AgentServiceConfig(
                    enable_plugin_system=False,
                )

        self.host = TestHost()
        # _hook_registry 保持 None，_ensure_hook_registry 会创建空的
        asyncio.run(self.host._ensure_hook_registry())

    def test_disabled_no_crash(self):
        """插件系统关闭时钩子调用不崩溃"""
        messages = [{"role": "user", "content": "你好"}]
        ctx = {"conversation_id": "test", "iteration": 1, "plugin_data": {}}

        asyncio.run(self.host._trigger_before_llm(messages, ctx))
        asyncio.run(self.host._trigger_after_compaction(messages, ctx))
        result = asyncio.run(
            self.host._trigger_after_tool("search", "result", ctx)
        )
        asyncio.run(self.host._trigger_before_output(messages, ctx))

        # 结果不变
        self.assertEqual(result, "result")
        self.assertEqual(len(messages), 1)


if __name__ == "__main__":
    unittest.main()
