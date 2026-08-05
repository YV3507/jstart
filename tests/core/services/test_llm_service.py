#!/usr/bin/env python3
# tests/core/test_llm_service.py
"""
测试 LLM 服务主路径（core/services/llm.py）。

覆盖范围：
  - call()：正常返回（去空白）/ 全局限流抛 RateLimitExceeded / 用量基础计数
  - call_with_tools()：返回 message 对象 / 传入 tool_choice="auto" / 全局限流
  - _record_usage()：缓存命中 token 追踪 / 无 usage 时跳过追踪

测试策略：
  - patch core.services.llm.AsyncOpenAI 避免真实网络与连接池创建
  - patch core.services.llm.check_global_rate_limit 控制限流分支
  - 通过构造器注入 LLMServiceConfig（Configurable 配置注入模式）
  - 用量追踪用独立 _CacheUsageTracker 实例，避免污染全局 tracker 单例
"""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.config_view import LLMServiceConfig
from utils.infra.errors import RateLimitExceeded
from utils.state.cache_usage import _CacheUsageTracker

_LLM_CFG = LLMServiceConfig(
    llm_api_key="test-key",
    llm_api_base="https://api.test.local/v1",
    llm_timeout=10,
    llm_http_max_connections=10,
    llm_http_max_keepalive_connections=5,
    llm_http_keepalive_expiry=30.0,
    enable_cache_monitor=True,
    enable_cache_hit_warning=True,
    enable_cache_system_prompt_warning=True,
    cache_hit_rate_threshold=0.5,
    cache_hit_streak_limit=5,
    context_window_size=0,  # 短路 budget guard，聚焦主路径
    agent_tool_model="deepseek-v4-flash",
)


def _make_usage(
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    cached_tokens=None,
    deepseek_hit=None,
    deepseek_miss=None,
):
    """构造 usage mock（SimpleNamespace 避免 MagicMock 自动属性干扰字段解析）。

    cached_tokens / deepseek_hit / deepseek_miss 为 None 时对应字段为 None，
    显式区分"字段不存在"与"字段存在但为 None"。
    """
    usage = SimpleNamespace(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        prompt_tokens_details=None,
        prompt_cache_hit_tokens=deepseek_hit,
        prompt_cache_miss_tokens=deepseek_miss,
    )
    if cached_tokens is not None:
        usage.prompt_tokens_details = SimpleNamespace(cached_tokens=cached_tokens)
    return usage


def _make_response(content: str = "你好", usage=None):
    """构造 OpenAI 兼容的 ChatCompletion 响应 mock。"""
    response = MagicMock()
    response.choices = [MagicMock(message=MagicMock(content=content))]
    response.usage = usage
    return response


class TestLLMService(unittest.IsolatedAsyncioTestCase):
    """公共 setUp：构造注入配置的 OpenAIService。"""

    def setUp(self):
        patcher = patch("core.services.llm.AsyncOpenAI")
        self._mock_client_class = patcher.start()
        self.addCleanup(patcher.stop)

        # 用量追踪隔离：默认每个测试独立 tracker，避免污染全局单例
        # （test_cache_optimization.py 等对全局 tracker 状态有精确断言）
        self._tracker = _CacheUsageTracker()
        p = patch("core.services.llm._cache_tracker", self._tracker)
        p.start()
        self.addCleanup(p.stop)

        from core.services.llm import OpenAIService
        self.service = OpenAIService(cfg=_LLM_CFG)
        self.client = self._mock_client_class.return_value
        # 默认 AsyncMock：限流分支断言 assert_not_awaited 也需要它
        self.client.chat.completions.create = AsyncMock()

    def _stub_create(self, response):
        self.client.chat.completions.create = AsyncMock(return_value=response)


class TestCall(TestLLMService):
    """call() 主路径。"""

    async def test_call_returns_stripped_content(self):
        self._stub_create(_make_response(
            content="  你好  ", usage=_make_usage(prompt_tokens=10, completion_tokens=5)
        ))
        result = await self.service.call(
            [{"role": "user", "content": "hi"}], "deepseek-chat", temperature=0.7
        )
        self.assertEqual(result, "你好")
        create = self.client.chat.completions.create
        create.assert_awaited_once()
        self.assertEqual(create.await_args.kwargs["model"], "deepseek-chat")

    async def test_call_rate_limit_raises(self):
        with patch(
            "core.services.llm.check_global_rate_limit",
            new=AsyncMock(return_value=False),
        ):
            with self.assertRaises(RateLimitExceeded):
                await self.service.call([], "deepseek-chat")
        self.client.chat.completions.create.assert_not_awaited()

    async def test_call_records_usage_base_tokens(self):
        self._stub_create(_make_response(
            content="ok", usage=_make_usage(prompt_tokens=30, completion_tokens=12)
        ))
        tracker = _CacheUsageTracker()
        with patch("core.services.llm._cache_tracker", tracker):
            await self.service.call([{"role": "user", "content": "hi"}], "deepseek-chat")
        self.assertEqual(tracker.total_requests, 1)
        self.assertEqual(tracker.total_prompt_tokens, 30)
        self.assertEqual(tracker.total_completion_tokens, 12)


class TestCallWithTools(TestLLMService):
    """call_with_tools() 主路径。"""

    async def test_call_with_tools_returns_message(self):
        msg = MagicMock(tool_calls=[], content="好的")
        response = MagicMock()
        response.choices = [MagicMock(message=msg)]
        response.usage = None
        self._stub_create(response)
        result = await self.service.call_with_tools(
            [{"role": "user", "content": "hi"}],
            [{"type": "function", "function": {"name": "f"}}],
            model="tool-model",
        )
        self.assertIs(result, msg)
        create = self.client.chat.completions.create
        create.assert_awaited_once()
        self.assertEqual(create.await_args.kwargs["tool_choice"], "auto")

    async def test_call_with_tools_uses_agent_tool_model_default(self):
        msg = MagicMock(tool_calls=[], content=None)
        response = MagicMock()
        response.choices = [MagicMock(message=msg)]
        response.usage = None
        self._stub_create(response)
        await self.service.call_with_tools([{"role": "user", "content": "hi"}], [])
        create = self.client.chat.completions.create
        self.assertEqual(
            create.await_args.kwargs["model"], _LLM_CFG.agent_tool_model
        )

    async def test_call_with_tools_rate_limit_raises(self):
        with patch(
            "core.services.llm.check_global_rate_limit",
            new=AsyncMock(return_value=False),
        ):
            with self.assertRaises(RateLimitExceeded):
                await self.service.call_with_tools([], [])
        self.client.chat.completions.create.assert_not_awaited()


class TestRecordUsage(TestLLMService):
    """_record_usage() 用量追踪细节。"""

    async def test_cache_monitor_tracks_cache_tokens(self):
        self._stub_create(_make_response(
            content="ok",
            usage=_make_usage(prompt_tokens=100, completion_tokens=50, cached_tokens=70),
        ))
        tracker = _CacheUsageTracker()
        with patch("core.services.llm._cache_tracker", tracker):
            await self.service.call([{"role": "user", "content": "hi"}], "m")
        self.assertEqual(tracker.cache_read_tokens, 70)
        self.assertEqual(tracker.cache_miss_tokens, 30)

    async def test_deepseek_cache_fields_override(self):
        """DeepSeek 命名字段优先于通用 prompt_tokens_details。"""
        self._stub_create(_make_response(
            content="ok",
            usage=_make_usage(
                prompt_tokens=100, completion_tokens=50,
                cached_tokens=10, deepseek_hit=60, deepseek_miss=40,
            ),
        ))
        tracker = _CacheUsageTracker()
        with patch("core.services.llm._cache_tracker", tracker):
            await self.service.call([{"role": "user", "content": "hi"}], "m")
        self.assertEqual(tracker.cache_read_tokens, 60)
        self.assertEqual(tracker.cache_miss_tokens, 40)

    async def test_no_usage_skips_tracking(self):
        self._stub_create(_make_response(content="ok", usage=None))
        tracker = _CacheUsageTracker()
        with patch("core.services.llm._cache_tracker", tracker):
            await self.service.call([{"role": "user", "content": "hi"}], "m")
        self.assertEqual(tracker.total_requests, 0)
        self.assertEqual(tracker.total_prompt_tokens, 0)


if __name__ == "__main__":
    unittest.main()
