#!/usr/bin/env python3
# tests/core/test_skill_execution_tool.py
"""
测试 core/tools/skill_execution.py 中的 SkillExecutionTool。

使用 mock 替换 SkillRegistry 和 SkillProcessPool 单例，避免实际依赖。
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestSkillExecutionToolMetadata(unittest.TestCase):
    """测试 SkillExecutionTool 元数据"""

    def test_tool_name(self):
        """工具名为 execute_skill"""
        from core.tools.skill_execution import SkillExecutionTool

        tool = SkillExecutionTool()
        self.assertEqual(tool.name, "execute_skill")

    def test_tool_description(self):
        """工具描述不为空"""
        from core.tools.skill_execution import SkillExecutionTool

        tool = SkillExecutionTool()
        self.assertIsNotNone(tool.description)
        self.assertGreater(len(tool.description), 0)

    def test_tool_parameters(self):
        """参数包含 skill_name 和 args"""
        from core.tools.skill_execution import SkillExecutionTool

        tool = SkillExecutionTool()
        params = tool.parameters
        self.assertEqual(params["type"], "object")
        self.assertIn("skill_name", params["properties"])
        self.assertIn("args", params["properties"])
        self.assertIn("skill_name", params["required"])
        # args 不是 required（有默认值）
        self.assertNotIn("args", params["required"])

    def test_tool_requires_no_conversation_id(self):
        """不需要 conversation_id"""
        from core.tools.skill_execution import SkillExecutionTool

        tool = SkillExecutionTool()
        self.assertFalse(tool.requires_conversation_id)

    def test_tool_rtk_disabled(self):
        """Skills 输出禁用 RTK 裁剪"""
        from core.tools.skill_execution import SkillExecutionTool

        tool = SkillExecutionTool()
        self.assertFalse(tool.enable_rtk)

    def test_default_max_result_chars(self):
        """默认结果截断阈值为 5000 字符"""
        from core.tools.skill_execution import SkillExecutionTool

        tool = SkillExecutionTool()
        self.assertEqual(tool.DEFAULT_MAX_RESULT_CHARS, 5000)

    def test_to_openai_function_format(self):
        """to_openai_function 输出正确格式"""
        from core.tools.skill_execution import SkillExecutionTool

        tool = SkillExecutionTool()
        func = tool.to_openai_function()
        self.assertEqual(func["type"], "function")
        self.assertEqual(func["function"]["name"], "execute_skill")
        self.assertIn("skill_name", func["function"]["parameters"]["properties"])


class TestSkillExecutionToolExecute(unittest.IsolatedAsyncioTestCase):
    """测试 SkillExecutionTool 执行逻辑"""

    def setUp(self):
        # 保存原模块级单例引用，测试结束后恢复
        import core.tools.skill_execution as mod
        self._orig_registry = getattr(mod, "skill_registry", None)
        self._orig_pool = getattr(mod, "skill_process_pool", None)

    def tearDown(self):
        import core.tools.skill_execution as mod
        if self._orig_registry is not None:
            mod.skill_registry = self._orig_registry
        if self._orig_pool is not None:
            mod.skill_process_pool = self._orig_pool

    def _make_meta(self, name="test_skill", language="python", timeout=30, mode="executable"):
        """创建 mock 的 SkillMeta"""
        from pathlib import Path

        from skills.meta import SkillMeta

        return SkillMeta(
            name=name,
            description="A test skill",
            language=language,
            timeout=timeout,
            mode=mode,
            source_path=Path(f"data/skills/{name}/main.py"),
        )

    def _make_pool(self, result: dict | None = None):
        """构造进程池 Mock：async_execute 为 AsyncMock，其余方法为同步 Mock。

        AsyncMock 会把所有方法都变成协程，导致对同步方法（如 apply_config）
        的调用产生 "coroutine never awaited" 警告，故用 spec 限定真实方法集。
        """
        from skills.executor import SkillProcessPool

        pool = MagicMock(spec=SkillProcessPool)
        pool.async_execute = AsyncMock(
            return_value=(
                result if result is not None else {"ok": True, "result": "done"}
            )
        )
        return pool

    async def test_execute_skill_not_found(self):
        """不存在的 skill 返回友好错误"""
        from core.tools.skill_execution import SkillExecutionTool

        tool = SkillExecutionTool()
        mock_registry = MagicMock()
        mock_registry.get_skill.return_value = None
        mock_registry.discover.return_value = 0
        mock_registry.get_skill_names.return_value = ["existing_skill"]

        import core.tools.skill_execution as mod
        mod.skill_registry = mock_registry

        result = await tool.execute(skill_name="nonexistent_skill")
        self.assertIn("未找到技能", result)
        self.assertIn("nonexistent_skill", result)
        self.assertIn("existing_skill", result)

    async def test_execute_skill_not_found_no_skills(self):
        """不存在的 skill 且无可用技能时返回友好错误"""
        from core.tools.skill_execution import SkillExecutionTool

        tool = SkillExecutionTool()
        mock_registry = MagicMock()
        mock_registry.get_skill.return_value = None
        mock_registry.discover.return_value = 0
        mock_registry.get_skill_names.return_value = []

        import core.tools.skill_execution as mod
        mod.skill_registry = mock_registry

        result = await tool.execute(skill_name="ghost_skill")
        self.assertIn("未找到技能", result)
        self.assertIn("无可用技能", result)

    async def test_execute_skill_code_not_readable(self):
        """技能存在但源码不可读时返回错误"""
        from core.tools.skill_execution import SkillExecutionTool

        tool = SkillExecutionTool()
        meta = self._make_meta("read_error_skill")
        mock_registry = MagicMock()
        mock_registry.get_skill.return_value = meta
        mock_registry.get_skill_code.return_value = None

        import core.tools.skill_execution as mod
        mod.skill_registry = mock_registry

        result = await tool.execute(skill_name="read_error_skill")
        self.assertIn("无法读取", result)

    async def test_execute_skill_success(self):
        """成功执行 skill"""
        from core.tools.skill_execution import SkillExecutionTool

        tool = SkillExecutionTool()
        meta = self._make_meta("success_skill", timeout=30)
        mock_registry = MagicMock()
        mock_registry.get_skill.return_value = meta
        mock_registry.get_skill_code.return_value = 'def main(args): return "ok"'

        mock_pool = self._make_pool(result={"ok": True, "result": "hello from skill"})

        import core.tools.skill_execution as mod
        mod.skill_registry = mock_registry
        mod.skill_process_pool = mock_pool

        result = await tool.execute(skill_name="success_skill", args='{"input": "world"}')
        self.assertEqual(result, "hello from skill")
        # 验证 async_execute 被正确调用
        mock_pool.async_execute.assert_called_once()
        call_kwargs = mock_pool.async_execute.call_args[1]
        self.assertIn("code", call_kwargs)
        self.assertIn("args", call_kwargs)
        self.assertEqual(call_kwargs["args"], {"input": "world"})
        self.assertEqual(call_kwargs["timeout"], 30)

    async def test_execute_with_empty_args(self):
        """未传 args 时使用空字典"""
        from core.tools.skill_execution import SkillExecutionTool

        tool = SkillExecutionTool()
        meta = self._make_meta("no_args_skill")
        mock_registry = MagicMock()
        mock_registry.get_skill.return_value = meta
        mock_registry.get_skill_code.return_value = 'def main(args): return "done"'

        mock_pool = self._make_pool(result={"ok": True, "result": "done"})

        import core.tools.skill_execution as mod
        mod.skill_registry = mock_registry
        mod.skill_process_pool = mock_pool

        result = await tool.execute(skill_name="no_args_skill")
        self.assertEqual(result, "done")
        mock_pool.async_execute.assert_called_once()
        self.assertEqual(mock_pool.async_execute.call_args[1]["args"], {})

    async def test_execute_skill_failure(self):
        """技能执行失败时返回错误信息"""
        from core.tools.skill_execution import SkillExecutionTool

        tool = SkillExecutionTool()
        meta = self._make_meta("failing_skill")
        mock_registry = MagicMock()
        mock_registry.get_skill.return_value = meta
        mock_registry.get_skill_code.return_value = 'def main(args): raise ValueError("boom")'

        mock_pool = self._make_pool(
            result={"ok": False, "error": "ValueError", "stderr": "boom"}
        )

        import core.tools.skill_execution as mod
        mod.skill_registry = mock_registry
        mod.skill_process_pool = mock_pool

        result = await tool.execute(skill_name="failing_skill")
        self.assertIn("执行失败", result)
        self.assertIn("ValueError", result)
        self.assertIn("boom", result)

    async def test_execute_invalid_json_args(self):
        """无效的 JSON args 返回参数解析错误"""
        from core.tools.skill_execution import SkillExecutionTool

        tool = SkillExecutionTool()
        result = await tool.execute(skill_name="any_skill", args="not valid json{{{")
        self.assertIn("参数解析失败", result)

    async def test_execute_non_dict_args(self):
        """args 解析后不是 dict 时返回格式错误"""
        from core.tools.skill_execution import SkillExecutionTool

        tool = SkillExecutionTool()
        result = await tool.execute(skill_name="any_skill", args='"just_a_string"')
        self.assertIn("参数格式错误", result)

    async def test_execute_result_truncation(self):
        """超长结果被截断"""
        from core.tools.skill_execution import SkillExecutionTool

        tool = SkillExecutionTool()
        tool.DEFAULT_MAX_RESULT_CHARS = 10  # 缩小阈值便于测试

        meta = self._make_meta("long_output")
        mock_registry = MagicMock()
        mock_registry.get_skill.return_value = meta
        mock_registry.get_skill_code.return_value = 'def main(args): return "x" * 100'

        mock_pool = self._make_pool(result={"ok": True, "result": "x" * 100})

        import core.tools.skill_execution as mod
        mod.skill_registry = mock_registry
        mod.skill_process_pool = mock_pool

        result = await tool.execute(skill_name="long_output")
        self.assertIn("结果已截断", result)
        self.assertIn("100 字符", result)
        self.assertIn("10 字符", result)

    async def test_execute_result_is_none(self):
        """返回结果为 None 时显示无返回结果"""
        from core.tools.skill_execution import SkillExecutionTool

        tool = SkillExecutionTool()
        meta = self._make_meta("none_result")
        mock_registry = MagicMock()
        mock_registry.get_skill.return_value = meta
        mock_registry.get_skill_code.return_value = "def main(args): return None"

        mock_pool = self._make_pool(result={"ok": True, "result": None})

        import core.tools.skill_execution as mod
        mod.skill_registry = mock_registry
        mod.skill_process_pool = mock_pool

        result = await tool.execute(skill_name="none_result")
        self.assertEqual(result, "（无返回结果）")

    async def test_execute_instruction_skill(self):
        """instruction 模式的 skill 直接返回 Markdown 内容"""
        from core.tools.skill_execution import SkillExecutionTool

        tool = SkillExecutionTool()
        meta = self._make_meta("guide_skill", mode="instruction", language="")
        mock_registry = MagicMock()
        mock_registry.get_skill.return_value = meta
        mock_registry.get_skill_code.return_value = "# Guide Skill\n\nInstructions here."

        import core.tools.skill_execution as mod
        mod.skill_registry = mock_registry

        result = await tool.execute(skill_name="guide_skill")
        self.assertIn("Guide Skill", result)
        self.assertIn("Instructions", result)

    async def test_execute_instruction_skill_content_none(self):
        """instruction 模式但内容为空时返回错误"""
        from core.tools.skill_execution import SkillExecutionTool

        tool = SkillExecutionTool()
        meta = self._make_meta("empty_guide", mode="instruction", language="")
        mock_registry = MagicMock()
        mock_registry.get_skill.return_value = meta
        mock_registry.get_skill_code.return_value = None

        import core.tools.skill_execution as mod
        mod.skill_registry = mock_registry

        result = await tool.execute(skill_name="empty_guide")
        self.assertIn("无法读取", result)

    # ── 配置接线（SKILL_* 字段） ──────────────────────────────────

    async def test_execute_disabled_by_global_switch(self):
        """SKILL_ENABLED=False 时拒绝执行（热重载开关）"""
        from core.config_view import SkillConfig
        from core.tools.skill_execution import SkillExecutionTool

        tool = SkillExecutionTool()
        cfg = SkillConfig(
            skill_enabled=False,
            skill_dir="data/skills",
            skill_max_workers=0,
            skill_worker_timeout=60,
            skill_worker_memory_mb=64,
        )
        with patch("core.tools.skill_execution.get_skill_config", return_value=cfg):
            result = await tool.execute(skill_name="any_skill")
        self.assertIn("禁用", result)

    async def test_execute_global_timeout_cap(self):
        """SKILL_WORKER_TIMEOUT 作为全局上限，收紧 skill.json 指定超时"""
        from core.config_view import SkillConfig
        from core.tools.skill_execution import SkillExecutionTool

        tool = SkillExecutionTool()
        meta = self._make_meta("cap_timeout", timeout=30)
        mock_registry = MagicMock()
        mock_registry.get_skill.return_value = meta
        mock_registry.get_skill_code.return_value = 'def main(args): return "ok"'
        mock_pool = self._make_pool()

        import core.tools.skill_execution as mod
        mod.skill_registry = mock_registry
        mod.skill_process_pool = mock_pool

        cfg = SkillConfig(
            skill_enabled=True,
            skill_dir="data/skills",
            skill_max_workers=0,
            skill_worker_timeout=10,
            skill_worker_memory_mb=64,
        )
        with patch("core.tools.skill_execution.get_skill_config", return_value=cfg):
            await tool.execute(skill_name="cap_timeout")
        mock_pool.async_execute.assert_called_once()
        self.assertEqual(mock_pool.async_execute.call_args[1]["timeout"], 10)

    async def test_execute_global_memory_cap(self):
        """SKILL_WORKER_MEMORY_MB 作为全局上限，收紧 skill.json 指定内存"""
        from core.config_view import SkillConfig
        from core.tools.skill_execution import SkillExecutionTool

        tool = SkillExecutionTool()
        meta = self._make_meta("cap_memory", timeout=30)
        mock_registry = MagicMock()
        mock_registry.get_skill.return_value = meta
        mock_registry.get_skill_code.return_value = 'def main(args): return "ok"'
        mock_pool = self._make_pool()

        import core.tools.skill_execution as mod
        mod.skill_registry = mock_registry
        mod.skill_process_pool = mock_pool

        cfg = SkillConfig(
            skill_enabled=True,
            skill_dir="data/skills",
            skill_max_workers=0,
            skill_worker_timeout=60,
            skill_worker_memory_mb=16,
        )
        with (
            patch("core.tools.skill_execution.get_skill_config", return_value=cfg),
            patch(
                "skills.sandbox.apply_sandbox", return_value="safe"
            ) as m_sandbox,
        ):
            await tool.execute(skill_name="cap_memory")
        self.assertEqual(m_sandbox.call_args.kwargs["memory_mb"], 16)

    async def test_execute_applies_max_workers_config(self):
        """SKILL_MAX_WORKERS 通过 apply_config 应用到进程池"""
        from core.config_view import SkillConfig
        from core.tools.skill_execution import SkillExecutionTool

        tool = SkillExecutionTool()
        meta = self._make_meta("pool_cfg", timeout=30)
        mock_registry = MagicMock()
        mock_registry.get_skill.return_value = meta
        mock_registry.get_skill_code.return_value = 'def main(args): return "ok"'
        mock_pool = self._make_pool()

        import core.tools.skill_execution as mod
        mod.skill_registry = mock_registry
        mod.skill_process_pool = mock_pool

        cfg = SkillConfig(
            skill_enabled=True,
            skill_dir="data/skills",
            skill_max_workers=4,
            skill_worker_timeout=60,
            skill_worker_memory_mb=64,
        )
        with patch("core.tools.skill_execution.get_skill_config", return_value=cfg):
            await tool.execute(skill_name="pool_cfg")
        mock_pool.apply_config.assert_called_once_with(max_workers=4)


class TestSkillExecutionToolSingleton(unittest.TestCase):
    """测试模块级全局单例"""

    def test_global_singleton_exists(self):
        """模块级 skill_execution_tool 单例存在且是 SkillExecutionTool 实例"""
        from core.tools.skill_execution import SkillExecutionTool, skill_execution_tool

        self.assertIsInstance(skill_execution_tool, SkillExecutionTool)

    def test_global_skill_registry_exists(self):
        """模块级 skill_registry 单例存在"""
        from core.tools.skill_execution import skill_registry

        self.assertIsNotNone(skill_registry)

    def test_global_skill_process_pool_exists(self):
        """模块级 skill_process_pool 单例存在"""
        from core.services.skill_runner import skill_process_pool

        self.assertIsNotNone(skill_process_pool)


if __name__ == "__main__":
    unittest.main()
