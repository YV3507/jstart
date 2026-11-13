#!/usr/bin/env python3
# tests/core/test_agent_run_loop.py
"""
测试 Agent 主循环（core/services/agent.py _run_loop 各分支）。

覆盖范围：
  - 无工具调用直接返回最终回答
  - 工具调用迭代后返回（execute_tool 调用、结果注入消息序列）
  - _adjust_effort 自调节（冷却期通过时调整级别）
  - max_iterations 上限回退占位
  - RateLimitExceeded / OpenAIError / httpx.HTTPError 短路
  - 空 content 回退占位
  - run() 外层：LLM 未注册 / 整体超时取消

测试策略：
  - 构造器注入 AgentServiceConfig（Configurable 配置注入模式）
  - call_with_tools 返回带 model_dump 的 MagicMock（_ensure_dict 需真实 dict）
  - 插件钩子通过 patch _ensure_hook_registry 短路（空注册表）
  - 工具执行/结果处理细节 mock 掉，聚焦主循环分支
"""
import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import httpx
from openai._exceptions import OpenAIError

from base.service_registry import Services
from core.config_view import AgentServiceConfig
from utils.infra.errors import RateLimitExceeded

_AGENT_CFG = AgentServiceConfig(
    agent_max_iterations=5,
    agent_timeout=30,
    agent_tool_timeout=10,
    agent_tool_model="deepseek-v4-flash",
    llm_model="deepseek-chat",
    warm_cache_chars_threshold=100000,    # 避免触发缓存预热
    context_window_size=8000,
    auto_compact_pct=80.0,
    water_level_yellow_ratio=0.6,
    default_max_result_chars=100000,      # 避免触发工具结果卸载
    cumulative_offload_threshold=100000,  # 避免触发批次预算卸载
    effort_adjust_cooldown=2,
    effort_adjust_max_level="high",
    effort_low_model="deepseek-chat",
    effort_low_max_tokens=1024,
    effort_low_temperature=0.7,
    effort_low_memory_top_k=5,
    effort_low_enable_query_rewrite=False,
    effort_low_enable_ai_retrieval=False,
    effort_medium_model="deepseek-chat",
    effort_medium_max_tokens=2048,
    effort_medium_temperature=0.7,
    effort_medium_memory_top_k=8,
    effort_medium_enable_query_rewrite=True,
    effort_medium_enable_ai_retrieval=False,
    effort_high_model="deepseek-reasoner",
    effort_high_max_tokens=4096,
    effort_high_temperature=0.7,
    effort_high_memory_top_k=12,
    effort_high_enable_query_rewrite=True,
    effort_high_enable_ai_retrieval=True,
)


def _make_tool_call(name: str, arguments: str = "{}", call_id: str = "call_1"):
    """构造 OpenAI tool_call 对象 mock。"""
    return SimpleNamespace(
        id=call_id,
        function=SimpleNamespace(name=name, arguments=arguments),
    )


def _make_msg(content=None, tool_calls=None):
    """构造 ChatCompletionMessage mock。

    model_dump() 返回真实 dict（含 tool_calls），保证 _ensure_dict
    拿到结构化消息，_sanitize_messages / _micro_compact 能正确识别工具对。
    """
    tool_calls = list(tool_calls or [])
    msg = MagicMock()
    msg.content = content
    msg.role = "assistant"
    msg.tool_calls = tool_calls
    dump = {"role": "assistant", "content": content}
    if tool_calls:
        dump["tool_calls"] = [
            {
                "id": tc.id,
                "type": "function",
                "function": {
                    "name": tc.function.name,
                    "arguments": tc.function.arguments,
                },
            }
            for tc in tool_calls
        ]
    msg.model_dump.return_value = dump
    return msg


class TestAgentRunLoop(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        from core.services.agent import AgentService
        self.service = AgentService(cfg=_AGENT_CFG)

        self.llm_service = MagicMock()
        self.llm_service.call_with_tools = AsyncMock()

        # 插件钩子短路：_ensure_hook_registry 置空后 _trigger_* 直接返回
        p = patch.object(AgentService, "_ensure_hook_registry", new=AsyncMock())
        p.start()
        self.addCleanup(p.stop)

        # 工具执行与结果处理细节 mock 掉，聚焦主循环分支。
        # mock 保存为测试实例属性（self.execute_tool_mock）：基于pyright
        # 对 unittest setUp 仅推断 self.x 直接属性类型；self.service.execute_tool
        # 这类二级属性会被解析回类方法类型（MethodType），断言方法报未知属性。
        self.execute_tool_mock = AsyncMock(return_value="工具结果")
        self.service.execute_tool = self.execute_tool_mock
        self.service._tool_result_for_llm = AsyncMock(
            side_effect=lambda r, t, c, cfg: r
        )
        self.service._enforce_batch_budget = AsyncMock(
            side_effect=lambda r, c, cfg: r
        )

    def _tools(self):
        return [{"type": "function", "function": {"name": "f"}}]

    def _messages(self):
        return [{"role": "user", "content": "问题"}]

    async def _run(self, max_iterations: int = 5):
        return await self.service._run_loop(
            self.llm_service,
            self._messages(),
            self._tools(),
            "conv_1",
            max_iterations,
            initial_effort="low",
        )

    async def test_no_tools_returns_final_answer(self):
        self.llm_service.call_with_tools.return_value = _make_msg(content="最终回答")
        result = await self._run()
        self.assertEqual(result, "最终回答")
        self.llm_service.call_with_tools.assert_awaited_once()
        self.execute_tool_mock.assert_not_awaited()

    async def test_tool_iteration_then_final_answer(self):
        self.llm_service.call_with_tools.side_effect = [
            _make_msg(tool_calls=[_make_tool_call("web_search", '{"query":"x"}', "c1")]),
            _make_msg(content="答案"),
        ]
        result = await self._run()
        self.assertEqual(result, "答案")
        self.assertEqual(self.llm_service.call_with_tools.await_count, 2)
        self.execute_tool_mock.assert_awaited_once_with(
            "web_search", {"query": "x"}, "conv_1"
        )
        # 第二轮消息序列应包含工具结果
        second_msgs = self.llm_service.call_with_tools.await_args_list[1].kwargs["messages"]
        tool_msgs = [m for m in second_msgs if m.get("role") == "tool"]
        self.assertEqual(len(tool_msgs), 1)
        self.assertEqual(tool_msgs[0]["content"], "工具结果")

    async def test_tool_images_injected_as_user_message(self):
        """工具通过 emit_tool_image 附带的图片应作为多模态 user 消息注入。"""
        from base.tool_base import emit_tool_image

        async def _tool_with_image(*args, **kwargs):
            emit_tool_image(b"\x89PNG\r\n\x1a\nfake")
            return "工具结果"

        self.execute_tool_mock.side_effect = _tool_with_image
        self.llm_service.call_with_tools.side_effect = [
            _make_msg(tool_calls=[_make_tool_call("get_meme_image_by_id", '{"meme_id":1}', "c1")]),
            _make_msg(content="答案"),
        ]
        result = await self._run()
        self.assertEqual(result, "答案")
        second_msgs = self.llm_service.call_with_tools.await_args_list[1].kwargs["messages"]
        image_msgs = [
            m for m in second_msgs
            if m.get("role") == "user" and isinstance(m.get("content"), list)
        ]
        self.assertEqual(len(image_msgs), 1)
        url = image_msgs[0]["content"][1]["image_url"]["url"]
        self.assertTrue(url.startswith("data:image/png;base64,"))

    async def test_tool_invalid_json_degrades(self):
        """工具参数非法 JSON 时降级为错误结果，循环继续而非整轮失败。"""
        self.llm_service.call_with_tools.side_effect = [
            _make_msg(tool_calls=[_make_tool_call("web_search", "{bad json", "c1")]),
            _make_msg(content="答案"),
        ]
        result = await self._run()
        self.assertEqual(result, "答案")
        self.execute_tool_mock.assert_not_awaited()
        second_msgs = self.llm_service.call_with_tools.await_args_list[1].kwargs["messages"]
        tool_msgs = [m for m in second_msgs if m.get("role") == "tool"]
        self.assertIn("非法 JSON", tool_msgs[0]["content"])

    async def test_adjust_effort_changes_level(self):
        self.llm_service.call_with_tools.side_effect = [
            _make_msg(tool_calls=[
                _make_tool_call("_adjust_effort", '{"level":"medium","reason":"复杂"}', "e1")
            ]),
            _make_msg(content="答案"),
        ]
        result = await self._run()
        self.assertEqual(result, "答案")
        # _adjust_effort 不经过实际工具执行器
        self.execute_tool_mock.assert_not_awaited()
        # 第二轮消息序列包含 effort 调整结果（状态性标记开头）
        second_msgs = self.llm_service.call_with_tools.await_args_list[1].kwargs["messages"]
        tool_msgs = [m for m in second_msgs if m.get("role") == "tool"]
        self.assertEqual(len(tool_msgs), 1)
        self.assertIn("effort 已调整为: medium", tool_msgs[0]["content"])

    async def test_adjust_effort_cooldown_blocks_change(self):
        """冷却期内 _adjust_effort 不调整级别，如实告知当前级别。"""
        self.llm_service.call_with_tools.side_effect = [
            _make_msg(tool_calls=[
                _make_tool_call("_adjust_effort", '{"level":"medium"}', "e1")
            ]),
            _make_msg(tool_calls=[
                _make_tool_call("_adjust_effort", '{"level":"high"}', "e2")
            ]),
            _make_msg(content="答案"),
        ]
        result = await self._run()
        self.assertEqual(result, "答案")
        # 第一轮已调整 low→medium；第二轮在冷却期内（cooldown=1，迭代差=1）不调整
        third_msgs = self.llm_service.call_with_tools.await_args_list[2].kwargs["messages"]
        tool_msgs = [m for m in third_msgs if m.get("role") == "tool"]
        self.assertIn("未调整，当前仍为 medium", tool_msgs[-1]["content"])

    async def test_max_iterations_placeholder(self):
        self.llm_service.call_with_tools.return_value = _make_msg(
            tool_calls=[_make_tool_call("web_search", "{}", "c1")]
        )
        result = await self._run(max_iterations=2)
        self.assertEqual(result, "Agent 达到最大迭代次数，未能生成回答。")
        self.assertEqual(self.llm_service.call_with_tools.await_count, 2)

    async def test_rate_limit_returns_busy(self):
        self.llm_service.call_with_tools.side_effect = RateLimitExceeded("限流")
        result = await self._run()
        self.assertEqual(result, "系统繁忙，请稍后再试。")

    async def test_openai_error_returns_unavailable(self):
        self.llm_service.call_with_tools.side_effect = OpenAIError("boom")
        result = await self._run()
        self.assertEqual(result, "AI服务暂时不可用，请稍后再试。")

    async def test_http_error_returns_network(self):
        self.llm_service.call_with_tools.side_effect = httpx.HTTPError("net down")
        result = await self._run()
        self.assertEqual(result, "AI服务网络异常，请稍后再试。")

    async def test_empty_content_placeholder(self):
        self.llm_service.call_with_tools.return_value = _make_msg(content="   ")
        result = await self._run()
        self.assertEqual(result, "（模型未生成回复内容）")


class TestAgentRun(unittest.IsolatedAsyncioTestCase):
    """run() 外层包装（超时/取消/服务注册）。"""

    async def asyncSetUp(self):
        from core.services.agent import AgentService
        self.service = AgentService(cfg=_AGENT_CFG)
        self.llm_service = MagicMock()
        self.llm_service.call_with_tools = AsyncMock(return_value=_make_msg(content="ok"))

    async def test_run_llm_not_registered(self):
        with patch.object(Services, "llm", return_value=None):
            result = await self.service.run([], "conv_1")
        self.assertEqual(result, "AI服务不可用，请稍后再试")

    async def test_run_timeout_cancels_and_returns(self):
        async def hang(*_args, **_kwargs):
            await asyncio.sleep(30)
            return "x"

        with patch.object(Services, "llm", return_value=self.llm_service), \
             patch.object(self.service, "_run_loop", side_effect=hang):
            result = await self.service.run(
                [{"role": "user", "content": "q"}], "conv_1", timeout=1
            )
        self.assertEqual(result, "抱歉，处理时间过长，请稍后再试。")

    async def test_run_returns_loop_result(self):
        with patch.object(Services, "llm", return_value=self.llm_service), \
             patch.object(self.service, "_run_loop", new=AsyncMock(return_value="结果")):
            result = await self.service.run(
                [{"role": "user", "content": "q"}], "conv_1"
            )
        self.assertEqual(result, "结果")


if __name__ == "__main__":
    unittest.main()
