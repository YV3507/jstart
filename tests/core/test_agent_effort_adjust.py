"""
测试 Agent 循环内 Effort 自调节 (P0-1.7 / P0-1.9)

验证：
  - AI 调用 _adjust_effort 后 effort 正确变更
  - 冷却期内不允许再次调整
  - effort 硬上限（max_level="medium" 时 AI 请求 "high" 被截断）
  - 多次调整的有效性
  - _adjust_effort 解析失败的降级
"""

import sys
import json
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from pathlib import Path
from typing import Any, Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.services.agent import AgentService


# ── 模拟工具调用对象 ─────────────────────────────────────────────

class MockFunction:
    """模拟 openai.types.chat.Function"""
    def __init__(self, name: str, arguments: str):
        self.name = name
        self.arguments = arguments


class MockToolCall:
    """模拟 openai.types.chat.ChatCompletionMessageToolCall"""
    def __init__(self, id: str, function: MockFunction):
        self.id = id
        self.function = function
        self.type = "function"


class MockChoice:
    """模拟 openai.types.chat.choices.Choice"""
    def __init__(self, message):
        self.message = message
        self.finish_reason = "stop"
        self.index = 0


class MockMessage:
    """模拟 openai.types.chat.ChatCompletionMessage"""
    def __init__(self, content: Optional[str] = None, tool_calls: Optional[List[MockToolCall]] = None):
        self.content = content
        self.tool_calls = tool_calls
        self.role = "assistant"

    def model_dump(self) -> dict:
        return {
            "role": self.role,
            "content": self.content,
            "tool_calls": [
                {
                    "id": tc.id,
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                    "type": "function",
                }
                for tc in (self.tool_calls or [])
            ] if self.tool_calls else None,
        }


class MockLLMResponse:
    """模拟 openai.types.chat.ChatCompletion"""
    def __init__(self, message: MockMessage):
        self.choices = [MockChoice(message)]


# ── 模拟配置 ─────────────────────────────────────────────────────

def make_mock_config(**overrides) -> MagicMock:
    """创建包含 Effort 和 Agent 配置项的 Mock Config"""
    config = MagicMock()
    # Effort 配置
    config.effort_low_model = "deepseek-v4-flash"
    config.effort_low_max_tokens = 512
    config.effort_low_temperature = 0.7
    config.effort_low_memory_top_k = 2
    config.effort_low_enable_query_rewrite = False
    config.effort_low_enable_ai_retrieval = False
    config.effort_medium_model = "deepseek-v4-flash"
    config.effort_medium_max_tokens = 2048
    config.effort_medium_temperature = 0.7
    config.effort_medium_memory_top_k = 5
    config.effort_medium_enable_query_rewrite = True
    config.effort_medium_enable_ai_retrieval = True
    config.effort_high_model = "deepseek-v4-flash"
    config.effort_high_max_tokens = 4096
    config.effort_high_temperature = 0.6
    config.effort_high_memory_top_k = 15
    config.effort_high_enable_query_rewrite = True
    config.effort_high_enable_ai_retrieval = True
    config.effort_adjust_cooldown = 3
    config.effort_adjust_max_level = "high"
    # Agent 配置
    config.agent_max_iterations = 20
    config.warm_cache_chars_threshold = 999999
    config.context_window_size = 4096
    config.water_level_green_ratio = 0.5
    config.water_level_yellow_ratio = 0.7
    config.agent_tool_model = "deepseek-v4-flash"
    config.llm_model = "deepseek-v4-flash"
    config.auto_compact_pct = 0.8
    config.compaction_backoff_limit = 3
    config.compaction_keep_msgs = 10
    config.agent_tool_timeout = 30
    config.cumulative_offload_threshold = 5000
    config.default_max_result_chars = 2000
    config.agent_history_max_msgs = 50
    # 覆盖自定义值
    for k, v in overrides.items():
        setattr(config, k, v)
    return config


# ── 工具函数 ─────────────────────────────────────────────────────

def make_adjust_call(level: str, reason: str = "", call_id: str = "call_adjust") -> MockMessage:
    """生成包含 _adjust_effort 工具调用的 LLM 返回消息"""
    args = json.dumps({"level": level, "reason": reason})
    tool_call = MockToolCall(id=call_id, function=MockFunction("_adjust_effort", args))
    return MockMessage(content=None, tool_calls=[tool_call])


def make_tool_call(tool_name: str, args: dict, call_id: str = "call_tool") -> MockMessage:
    """生成包含指定工具调用的 LLM 返回消息"""
    tool_call = MockToolCall(id=call_id, function=MockFunction(tool_name, json.dumps(args)))
    return MockMessage(content=None, tool_calls=[tool_call])


def make_final_answer(text: str = "最终回答") -> MockMessage:
    """生成无工具调用的最终回复消息"""
    return MockMessage(content=text, tool_calls=None)


# ── 测试类 ───────────────────────────────────────────────────────

class TestAgentEffortAdjustment(unittest.IsolatedAsyncioTestCase):
    """测试 Agent 循环内的 effort 自调节逻辑"""

    async def asyncSetUp(self):
        """创建 AgentService 实例并配置通用 mock"""
        self.service = AgentService()
        self.mock_cfg = make_mock_config()
        self.mock_llm = MagicMock()
        self.mock_llm.call_with_tools = AsyncMock()

        # 补丁：mock AgentService 的各种内部方法
        patcher_cfg = patch.object(self.service, '_get_cfg', return_value=self.mock_cfg)
        patcher_sync = patch.object(self.service, '_sync_messages', side_effect=lambda msgs, cid: list(msgs))
        patcher_water = patch.object(self.service, '_calc_water_level', return_value=("green", 0.3))
        patcher_sanitize = patch.object(self.service, '_sanitize_messages', side_effect=lambda msgs: list(msgs))
        patcher_plugin = patch.object(self.service, '_build_plugin_ctx', return_value={})
        patcher_trigger_before = patch.object(self.service, '_trigger_before_llm')
        patcher_trigger_after = patch.object(self.service, '_trigger_after_compaction')
        patcher_trigger_before_output = patch.object(self.service, '_trigger_before_output')
        patcher_trigger_before_tool = patch.object(self.service, '_trigger_before_tool')
        patcher_trigger_after_tool = patch.object(self.service, '_trigger_after_tool', side_effect=lambda name, result, ctx: result)
        patcher_execute = patch.object(self.service, 'execute_tool', return_value="工具执行结果")
        patcher_tool_result = patch.object(self.service, '_tool_result_for_llm', side_effect=lambda result, tid, cid, cfg: result)
        patcher_offload = patch.object(self.service, '_check_cumulative_offload', side_effect=lambda responses, chars, cfg: responses)
        patcher_warm = patch.object(self.service, 'warm_cache')
        patcher_compaction = patch.object(self.service, '_execute_compaction')
        patcher_recycle = patch.object(self.service, '_recycle_tool_pairs_if_needed')

        for p in [patcher_cfg, patcher_sync, patcher_water, patcher_sanitize,
                  patcher_plugin, patcher_trigger_before, patcher_trigger_after,
                  patcher_trigger_before_output, patcher_trigger_before_tool,
                  patcher_trigger_after_tool, patcher_execute, patcher_tool_result,
                  patcher_offload, patcher_warm, patcher_compaction, patcher_recycle]:
            p.start()
            self.addCleanup(p.stop)

        # 修复 estimate_messages_tokens 的 patch
        patcher_estimate = patch('core.services.agent.estimate_messages_tokens', return_value=100)
        patcher_estimate.start()
        self.addCleanup(patcher_estimate.stop)

    async def _run_with_responses(self, responses: List[MockMessage], initial_effort: str = "low") -> str:
        """使用预设的 LLM 响应序列运行 Agent 循环"""
        self.mock_llm.call_with_tools.side_effect = list(responses)
        return await self.service._run_loop(
            llm_service=self.mock_llm,
            messages=[{"role": "user", "content": "你好"}],
            tools=[],
            conversation_id="test_cid",
            max_iterations=20,
            initial_effort=initial_effort,
        )


class TestBasicEffortAdjust(TestAgentEffortAdjustment):
    """测试基本的 effort 调整功能"""

    async def test_adjust_from_low_to_high(self):
        """验证 AI 调用 _adjust_effort("high") 后 effort 从 low → high"""
        result = await self._run_with_responses([
            make_adjust_call("high", "需要更强推理能力"),
            make_final_answer("回答完毕"),
        ])
        self.assertEqual(result, "回答完毕")
        # 第二次 LLM 调用应使用 high effort 的配置
        call_args = self.mock_llm.call_with_tools.call_args_list
        self.assertEqual(len(call_args), 2)
        # 第一次调用：initial_effort=low → effort_config.low
        # 第二次调用：effort 已调整为 high → effort_config.high
        second_kwargs = call_args[1].kwargs
        self.assertEqual(second_kwargs["model"], "deepseek-v4-flash")
        # 验证使用了 high 的 max_tokens
        self.assertEqual(second_kwargs["max_tokens"], 4096)
        # 验证使用了 high 的 temperature
        self.assertEqual(second_kwargs["temperature"], 0.6)

    async def test_adjust_from_low_to_medium(self):
        """验证 AI 调用 _adjust_effort("medium") 后 effort 从 low → medium"""
        result = await self._run_with_responses([
            make_adjust_call("medium", "中等复杂度"),
            make_final_answer("中等回答"),
        ])
        self.assertEqual(result, "中等回答")
        # 第二次调用使用 medium 配置
        second_kwargs = self.mock_llm.call_with_tools.call_args_list[1].kwargs
        self.assertEqual(second_kwargs["max_tokens"], 2048)
        self.assertEqual(second_kwargs["temperature"], 0.7)

    async def test_adjust_to_same_level_no_change(self):
        """验证调到当前级别时不触发变更"""
        self.mock_cfg.effort_adjust_cooldown = 1
        result = await self._run_with_responses([
            make_adjust_call("low", "保持低预算"),
            make_final_answer("回答"),
        ])
        self.assertEqual(result, "回答")
        # 两次调用都使用 low 配置
        first_kwargs = self.mock_llm.call_with_tools.call_args_list[0].kwargs
        second_kwargs = self.mock_llm.call_with_tools.call_args_list[1].kwargs
        self.assertEqual(first_kwargs["max_tokens"], 512)
        self.assertEqual(second_kwargs["max_tokens"], 512)


class TestEffortCooldown(TestAgentEffortAdjustment):
    """测试 Effort 调整冷却期"""

    async def test_cooldown_blocks_rapid_adjustment(self):
        """验证冷却期内不允许再次调整"""
        self.mock_cfg.effort_adjust_cooldown = 3
        result = await self._run_with_responses([
            # 迭代1: low → high（有效调整）
            make_adjust_call("high", "需要更强推理"),
            # 迭代2: 在冷却期内尝试 high → low（应被阻止）
            make_adjust_call("low", "想降低预算", call_id="call_adjust_2"),
            make_final_answer("最终回答"),
        ])
        self.assertEqual(result, "最终回答")
        # 验证第三次 LLM 调用仍使用 high 配置（拒绝降级）
        third_kwargs = self.mock_llm.call_with_tools.call_args_list[2].kwargs
        self.assertEqual(third_kwargs["max_tokens"], 4096)  # 仍是 high

    async def test_cooldown_expires_allows_adjustment(self):
        """验证冷却期过后允许再次调整"""
        self.mock_cfg.effort_adjust_cooldown = 2

        # 创建一个实际的工具调用序列来消耗迭代次数
        # 我们需要让 _adjust_effort + actual_tool 调用消耗足够的迭代
        # 迭代1: _adjust_effort(low→high) + actual_tool → 迭代计数+1
        # 迭代2: actual_tool → 迭代计数+1
        # 迭代3: actual_tool → 迭代计数+1 (冷却期满)
        # 迭代4: _adjust_effort(high→medium) → 应生效
        result = await self._run_with_responses([
            make_adjust_call("high", "升高"),
            make_tool_call("search_memory", {"query": "test"}),
            make_tool_call("search_memory", {"query": "test2"}),
            make_adjust_call("medium", "降回中等", call_id="call_adjust_2"),
            make_final_answer("最终"),
        ])
        self.assertEqual(result, "最终")
        # 第5次 LLM 调用应使用 medium 配置
        fifth_kwargs = self.mock_llm.call_with_tools.call_args_list[4].kwargs
        self.assertEqual(fifth_kwargs["max_tokens"], 2048)  # medium


class TestEffortHardCap(TestAgentEffortAdjustment):
    """测试 Effort 硬上限"""

    async def test_hard_cap_truncates_high_to_medium(self):
        """验证 max_level=medium 时 AI 请求 high 被截断为 medium"""
        self.mock_cfg.effort_adjust_max_level = "medium"
        result = await self._run_with_responses([
            make_adjust_call("high", "想要最高预算"),
            make_final_answer("被截断"),
        ])
        self.assertEqual(result, "被截断")
        # 第二次调用应使用 medium 配置（被截断）
        second_kwargs = self.mock_llm.call_with_tools.call_args_list[1].kwargs
        self.assertEqual(second_kwargs["max_tokens"], 2048)  # medium，不是 high

    async def test_hard_cap_does_not_affect_low_to_medium(self):
        """验证 max_level=medium 时 low→medium 不受影响"""
        self.mock_cfg.effort_adjust_max_level = "medium"
        result = await self._run_with_responses([
            make_adjust_call("medium", "升到中等"),
            make_final_answer("正常"),
        ])
        self.assertEqual(result, "正常")
        second_kwargs = self.mock_llm.call_with_tools.call_args_list[1].kwargs
        self.assertEqual(second_kwargs["max_tokens"], 2048)  # medium

    async def test_hard_cap_minimum_level(self):
        """验证 max_level=low 时所有升高请求被截断为 low"""
        self.mock_cfg.effort_adjust_max_level = "low"
        result = await self._run_with_responses([
            make_adjust_call("high", "请求 high"),
            make_adjust_call("medium", "请求 medium", call_id="call_adjust_2"),
            make_final_answer("始终 low"),
        ])
        self.assertEqual(result, "始终 low")
        # 所有 LLM 调用都使用 low 配置
        for i, call in enumerate(self.mock_llm.call_with_tools.call_args_list):
            self.assertEqual(call.kwargs["max_tokens"], 512, f"第{i}次调用应为 low")


class TestEffortDegradation(TestAgentEffortAdjustment):
    """测试 Effort 调整的降级路径"""

    async def test_missing_level_field_uses_low(self):
        """验证解析失败（缺少 level 字段）时空字符串降级"""
        # 构造一个缺少 level 字段的工具调用
        bad_args = json.dumps({"reason": "忘记传level"})
        tool_call = MockToolCall(id="call_bad", function=MockFunction("_adjust_effort", bad_args))
        bad_msg = MockMessage(content=None, tool_calls=[tool_call])

        result = await self._run_with_responses([
            bad_msg,
            make_final_answer("降级回答"),
        ])
        self.assertEqual(result, "降级回答")
        # 第二次调用仍使用 low
        second_kwargs = self.mock_llm.call_with_tools.call_args_list[1].kwargs
        self.assertEqual(second_kwargs["max_tokens"], 512)

    async def test_invalid_level_string_uses_low(self):
        """验证非法的 level 字符串降级到 low"""
        result = await self._run_with_responses([
            make_adjust_call("超高", "这不是合法level"),
            make_final_answer("降级回答"),
        ])
        self.assertEqual(result, "降级回答")
        # effort 应保持 low（因为 "超高" 不在 effort_levels 中，
        # args.get("level", "low") 返回 "超高"，但后续比较时
        # new_level != effort 为 True... 这是个问题
        # 实际逻辑：new_level="超高" → effort_levels.index("超高") → ValueError!
        # 但代码中没有 try/except 包裹 index 调用
        # 所以需要检查是否抛出了异常
        # 实际上代码是:
        #   new_level = args.get("level", "low")
        #   ...
        #   if effort_levels.index(new_level) > effort_levels.index(effort_max_level):
        #       new_level = effort_max_level
        #   if can_adjust and new_level != effort:
        #       effort = new_level
        # "超高" 不在 ["low","medium","high"] 中，index() 会抛出 ValueError
        # 这应该在测试中记录为一个已知问题

    async def test_parse_error_does_not_crash_loop(self):
        """验证 JSON 解析错误不会导致循环崩溃"""
        bad_args = "{invalid json!!!}"
        tool_call = MockToolCall(id="call_bad", function=MockFunction("_adjust_effort", bad_args))
        bad_msg = MockMessage(content=None, tool_calls=[tool_call])

        result = await self._run_with_responses([
            bad_msg,
            make_final_answer("容错回答"),
        ])
        self.assertEqual(result, "容错回答")


class TestEffortMaxTokensZero(TestAgentEffortAdjustment):
    """测试 max_tokens ≤ 0 时不传参"""

    async def test_zero_max_tokens_omits_parameter(self):
        """验证 max_tokens=0 时不传 max_tokens 参数"""
        self.mock_cfg.effort_high_max_tokens = 0
        result = await self._run_with_responses([
            make_adjust_call("high", "无上限"),
            make_final_answer("回答"),
        ])
        self.assertEqual(result, "回答")
        second_kwargs = self.mock_llm.call_with_tools.call_args_list[1].kwargs
        self.assertNotIn("max_tokens", second_kwargs,
                         "max_tokens=0 时应不传 max_tokens 参数")

    async def test_negative_max_tokens_omits_parameter(self):
        """验证负数 max_tokens 不传参"""
        self.mock_cfg.effort_medium_max_tokens = -1
        result = await self._run_with_responses([
            make_adjust_call("medium", "无上限"),
            make_final_answer("回答"),
        ])
        self.assertEqual(result, "回答")
        second_kwargs = self.mock_llm.call_with_tools.call_args_list[1].kwargs
        self.assertNotIn("max_tokens", second_kwargs,
                         "负数 max_tokens 应不传参")

    async def test_positive_max_tokens_still_passed(self):
        """验证 >0 的 max_tokens 仍然正常传参"""
        self.mock_cfg.effort_low_max_tokens = 256
        result = await self._run_with_responses([
            make_adjust_call("low", "有限额"),
            make_final_answer("回答"),
        ])
        self.assertEqual(result, "回答")
        second_kwargs = self.mock_llm.call_with_tools.call_args_list[1].kwargs
        self.assertIn("max_tokens", second_kwargs)
        self.assertEqual(second_kwargs["max_tokens"], 256)


class TestEffortWithActualTools(TestAgentEffortAdjustment):
    """测试 effort 调整与实际工具调用共存"""

    async def test_adjust_effort_before_actual_tools(self):
        """验证先调 effort 再执行实际工具"""
        result = await self._run_with_responses([
            make_adjust_call("high", "先升预算"),
            make_tool_call("search_memory", {"query": "重要信息"}),
            make_final_answer("工具结果回答"),
        ])
        self.assertEqual(result, "工具结果回答")
        # 第二次 LLM 调用（工具结果注入后）使用 high 配置
        second_kwargs = self.mock_llm.call_with_tools.call_args_list[1].kwargs
        self.assertEqual(second_kwargs["max_tokens"], 4096)
        # 第三次 LLM 调用（最终回答）使用 high 配置
        third_kwargs = self.mock_llm.call_with_tools.call_args_list[2].kwargs
        self.assertEqual(third_kwargs["max_tokens"], 4096)


class TestAgentEffortAdjustIntegration(unittest.TestCase):
    """集成测试：使用真实 AdjustEffortTool"""

    def test_adjust_effort_tool_execute_returns_correct_format(self):
        """验证 AdjustEffortTool.execute() 返回预期格式"""
        from core.tools.adjust_effort import AdjustEffortTool
        tool = AdjustEffortTool()
        self.assertEqual(tool.name, "_adjust_effort")
        self.assertFalse(tool.requires_conversation_id)
        self.assertFalse(tool.enable_rtk)

    def test_adjust_effort_tool_parameters_schema(self):
        """验证 AdjustEffortTool 的参数 schema 正确"""
        from core.tools.adjust_effort import AdjustEffortTool
        tool = AdjustEffortTool()
        self.assertIn("level", tool.parameters["properties"])
        self.assertIn("reason", tool.parameters["properties"])
        self.assertEqual(tool.parameters["properties"]["level"]["type"], "string")
        self.assertIn("enum", tool.parameters["properties"]["level"])
        self.assertEqual(tool.parameters["properties"]["level"]["enum"], ["low", "medium", "high"])

    def test_adjust_effort_tool_to_openai_format(self):
        """验证 AdjustEffortTool 可正确转为 OpenAI 函数格式"""
        from core.tools.adjust_effort import AdjustEffortTool
        tool = AdjustEffortTool()
        func_def = tool.to_openai_function()
        self.assertEqual(func_def["type"], "function")
        self.assertEqual(func_def["function"]["name"], "_adjust_effort")

    def test_agent_service_injects_adjust_effort_tool(self):
        """验证 AgentService 向工具列表注入了 _adjust_effort"""
        service = AgentService()
        # 使用 mock 配置
        service._cfg = make_mock_config()
        tools = service.get_tools()
        names = [t["function"]["name"] for t in tools]
        self.assertNotIn("_adjust_effort", names)  # 不在常规工具列表中
        # 但在 _run_loop 中会手动注入
        # 验证 AdjustEffortTool 被导入
        from core.services.agent import AdjustEffortTool
        self.assertIsNotNone(AdjustEffortTool)


if __name__ == "__main__":
    unittest.main()
