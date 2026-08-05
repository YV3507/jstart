#!/usr/bin/env python3
# tests/pipeline/steps/test_reply_generation.py
"""
复议生成步骤测试 — 测试纯函数及 mock 化后的核心逻辑

跨平台兼容：
  - 所有外部依赖（llm_service, agent_service, 配置文件等）均通过 mock 提供
  - 不依赖实际 LLM API 或数据库连接
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# 确保 core.services.agent 被加载，@patch('core.services.agent.agent_service') 依赖它


def _make_ctx(has_images=False, _use_agent=False):
    """创建 mock MessageContext 的工厂函数"""
    ctx = MagicMock()
    ctx.conversation_id = "conv_test_001"
    ctx.user_id = 10001
    ctx.user_name = "test_user"
    ctx.final_text = "你好"
    ctx._cfg.system_prompt = "你是一个测试助手。"
    ctx._cfg.llm_model = "gpt-4o-mini"
    ctx._cfg.deepseek_reasoner_model = "deepseek-reasoner"
    ctx._cfg.llm_timeout = 30
    ctx._cfg.agent_max_iterations = 5
    ctx._cfg.agent_timeout = 60
    ctx._cfg.enable_vision = has_images
    ctx.images_data = [b"fake_image"] if has_images else []
    ctx.llm_service = MagicMock()
    ctx.llm_service.call = AsyncMock(return_value="测试回复内容")
    ctx.memory_service = MagicMock()
    ctx.memory_service.get_personality_text = AsyncMock(return_value=None)
    return ctx


class TestBuildMemoryMessages(unittest.IsolatedAsyncioTestCase):
    """测试 _build_memory_messages 函数"""

    async def test_no_memories_returns_empty(self):
        from pipeline.steps.reply_generation import _build_memory_messages
        ctx = _make_ctx()
        result = await _build_memory_messages(ctx, long_term_memories=[])
        self.assertEqual(result, [])

    async def test_with_memories_returns_messages(self):
        from pipeline.steps.reply_generation import _build_memory_messages
        ctx = _make_ctx()
        ctx.memory_service.get_personality_text = AsyncMock(return_value="友善健谈")
        result = await _build_memory_messages(ctx, ["记忆1：用户喜欢猫", "记忆2：用户爱听音乐"])
        self.assertEqual(len(result), 2)  # 记忆 + 人格
        self.assertEqual(result[0]["role"], "assistant")
        self.assertEqual(result[0]["name"], "historical_context")
        self.assertIn("历史背景参考", result[0]["content"])
        self.assertEqual(result[1]["name"], "persona_context")

    async def test_long_memory_truncated(self):
        from pipeline.steps.reply_generation import _build_memory_messages
        ctx = _make_ctx()
        long_mem = "A" * 500
        result = await _build_memory_messages(ctx, [long_mem])
        # 应被截断
        self.assertIn("中间部分省略", result[0]["content"])

    async def test_personality_error_does_not_break(self):
        from pipeline.steps.reply_generation import _build_memory_messages
        ctx = _make_ctx()
        ctx.memory_service.get_personality_text = AsyncMock(side_effect=Exception("db error"))
        result = await _build_memory_messages(ctx, ["记忆测试"])
        # 记忆块应仍有，人格块因异常跳过
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["name"], "historical_context")

    async def test_no_memory_service(self):
        from pipeline.steps.reply_generation import _build_memory_messages
        ctx = _make_ctx()
        ctx.memory_service = None
        result = await _build_memory_messages(ctx, ["记忆测试"])
        self.assertEqual(len(result), 1)


class TestBuildUserMessage(unittest.TestCase):
    """测试 _build_user_message 函数"""

    def test_text_only(self):
        from pipeline.steps.reply_generation import _build_user_message
        ctx = _make_ctx(has_images=False)
        result = _build_user_message(ctx)
        self.assertEqual(result["role"], "user")
        self.assertEqual(result["name"], "test_user")
        self.assertEqual(result["content"], "你好")

    def test_vision_enabled_with_images(self):
        from pipeline.steps.reply_generation import _build_user_message
        ctx = _make_ctx(has_images=True)
        result = _build_user_message(ctx)
        self.assertEqual(result["role"], "user")
        self.assertIsInstance(result["content"], list)
        self.assertEqual(len(result["content"]), 2)  # text + image
        self.assertEqual(result["content"][0]["type"], "text")
        self.assertEqual(result["content"][1]["type"], "image_url")

    def test_vision_no_text(self):
        from pipeline.steps.reply_generation import _build_user_message
        ctx = _make_ctx(has_images=True)
        ctx.final_text = ""
        result = _build_user_message(ctx)
        self.assertIsInstance(result["content"], list)
        self.assertEqual(len(result["content"]), 1)  # only image
        self.assertEqual(result["content"][0]["type"], "image_url")


class TestMsgKey(unittest.TestCase):
    """测试 _msg_key 消息去重键"""

    def test_msg_key_format(self):
        from pipeline.steps.reply_generation import _msg_key
        msg = {"role": "assistant", "name": "bot", "content": "你好世界"}
        key = _msg_key(msg)
        self.assertIn("assistant", key)
        self.assertIn("bot", key)
        # 内容以 SHA-256 摘要形式参与键值（避免长前缀误判重复）
        self.assertEqual(len(key), len("assistant|bot|") + 64)

    def test_msg_key_hashes_content(self):
        """相同 role/name 但内容不同的消息键必须不同；内容相同则键相同"""
        from pipeline.steps.reply_generation import _msg_key
        msg_a = {"role": "user", "name": "u", "content": "A" * 100 + "x"}
        msg_b = {"role": "user", "name": "u", "content": "A" * 100 + "y"}
        msg_c = {"role": "user", "name": "u", "content": "A" * 100 + "x"}
        self.assertNotEqual(_msg_key(msg_a), _msg_key(msg_b))
        self.assertEqual(_msg_key(msg_a), _msg_key(msg_c))

    def test_msg_key_truncates_long_content(self):
        from pipeline.steps.reply_generation import _msg_key
        msg = {"role": "user", "content": "A" * 200}
        key = _msg_key(msg)
        self.assertLess(len(key), 150)


class TestBuildAgentMessages(unittest.IsolatedAsyncioTestCase):
    """测试 _build_agent_messages 消息序列构建"""

    async def test_basic_structure(self):
        from unittest.mock import AsyncMock

        from pipeline.steps.reply_generation import _build_agent_messages

        system_prompt = "你是助手"
        memory_msgs = [{"role": "assistant", "name": "historical_context", "content": "记忆"}]
        context_msgs = [
            {"role": "user", "content": "之前的消息", "name": "user1"},
        ]
        user_msg = {"role": "user", "name": "user1", "content": "你好"}

        with patch("pipeline.steps.reply_generation.get_agent_history", new_callable=AsyncMock) as mock_history, \
             patch("pipeline.steps.reply_generation.get_compressed_session", new_callable=AsyncMock) as mock_compressed:
            mock_compressed.return_value = []
            mock_history.return_value = []

            result = await _build_agent_messages(
                system_prompt, memory_msgs, context_msgs, user_msg, "conv_test"
            )

        # 顺序: system → memory → compressed → history → user
        self.assertEqual(result[0]["role"], "system")
        self.assertEqual(result[1], memory_msgs[0])
        # 最后一条是当前用户消息
        self.assertEqual(result[-1], user_msg)

    async def test_with_agent_history(self):
        from unittest.mock import AsyncMock, patch

        from pipeline.steps.reply_generation import _build_agent_messages

        system_prompt = "你是助手"
        memory_msgs = []
        context_msgs = [
            {"role": "user", "content": "之前说了什么", "name": "u1"},
        ]
        user_msg = {"role": "user", "name": "u1", "content": "继续"}

        with patch("pipeline.steps.reply_generation.get_agent_history", new_callable=AsyncMock) as mock_history, \
             patch("pipeline.steps.reply_generation.get_compressed_session", new_callable=AsyncMock) as mock_compressed:
            mock_compressed.return_value = []  # 没有压缩摘要
            mock_history.return_value = [
                {"role": "user", "content": "之前对话"},
                {"role": "assistant", "content": "之前回复"},
            ]

            result = await _build_agent_messages(
                system_prompt, memory_msgs, context_msgs, user_msg, "conv_test"
            )

        # system → agent_history[2] → new context from history dedup[0] → user
        # history 有 2 条，context 中的消息不在 history 中（内容不同），所以会添加为 1 条 new_msg
        self.assertEqual(result[0]["role"], "system")
        self.assertEqual(len(result), 5)  # system + 2 history + 1 new_msg + user

    async def test_with_compressed_summary(self):
        from unittest.mock import AsyncMock, patch

        from pipeline.steps.reply_generation import _build_agent_messages

        system_prompt = "你是助手"
        memory_msgs = []
        context_msgs = [{"role": "user", "content": "hi", "name": "u1"}]
        user_msg = {"role": "user", "name": "u1", "content": "继续"}

        with patch("pipeline.steps.reply_generation.get_agent_history", new_callable=AsyncMock) as mock_history, \
             patch("pipeline.steps.reply_generation.get_compressed_session", new_callable=AsyncMock) as mock_compressed:
            mock_compressed.return_value = [{"role": "assistant", "content": "之前的摘要"}]
            mock_history.return_value = []

            result = await _build_agent_messages(
                system_prompt, memory_msgs, context_msgs, user_msg, "conv_test"
            )

        # system → compressed → context → user
        self.assertEqual(result[0]["role"], "system")
        self.assertEqual(result[1]["content"], "之前的摘要")
        self.assertEqual(result[-1], user_msg)


class TestDirectReply(unittest.IsolatedAsyncioTestCase):
    """测试 _direct_reply 普通对话模式"""

    async def test_successful_reply(self):
        from pipeline.steps.reply_generation import _direct_reply
        ctx = _make_ctx()
        ctx.llm_service.call = AsyncMock(return_value="你好，测试回复")

        with patch("pipeline.steps.reply_generation.get_compressed_session", new_callable=AsyncMock) as mock_compressed:
            mock_compressed.return_value = []
            result = await _direct_reply(
                ctx, "system prompt", [], [], {"role": "user", "content": "你好"}, 0
            )

        self.assertEqual(result, "你好，测试回复")

    async def test_no_llm_service(self):
        from pipeline.steps.reply_generation import _direct_reply
        ctx = _make_ctx()
        ctx.llm_service = None

        with patch("pipeline.steps.reply_generation.get_compressed_session", new_callable=AsyncMock) as mock_compressed:
            mock_compressed.return_value = []
            result = await _direct_reply(
                ctx, "system prompt", [], [], {"role": "user", "content": "你好"}, 0
            )

        self.assertEqual(result, "AI服务不可用，请稍后再试")

    async def test_empty_reply(self):
        from pipeline.steps.reply_generation import _direct_reply
        ctx = _make_ctx()
        ctx.llm_service.call = AsyncMock(return_value="")

        with patch("pipeline.steps.reply_generation.get_compressed_session", new_callable=AsyncMock) as mock_compressed:
            mock_compressed.return_value = []
            result = await _direct_reply(
                ctx, "system prompt", [], [], {"role": "user", "content": "你好"}, 0
            )

        self.assertEqual(result, "（模型返回了空内容）")

    async def test_uses_reasoner_model_for_high_effort(self):
        from pipeline.steps.reply_generation import _direct_reply
        ctx = _make_ctx()
        call_mock = AsyncMock(return_value="推理回复")
        ctx.llm_service.call = call_mock

        with patch("pipeline.steps.reply_generation.get_compressed_session", new_callable=AsyncMock) as mock_compressed:
            mock_compressed.return_value = []
            await _direct_reply(
                ctx, "system prompt", [], [], {"role": "user", "content": "你好"}, "high"
            )

        # effort="high" 时应使用 deepseek_reasoner_model
        call_args = call_mock.call_args
        self.assertEqual(call_args[1]["model"], "deepseek-reasoner")


class TestGenerateReply(unittest.IsolatedAsyncioTestCase):
    """测试 generate_reply 顶层编排函数"""

    async def test_direct_reply_mode(self):
        from pipeline.steps.reply_generation import generate_reply
        ctx = _make_ctx()

        with patch("pipeline.steps.reply_generation.get_context_messages") as mock_get_ctx, \
             patch("pipeline.steps.reply_generation.retrieve_memories") as mock_retrieve, \
             patch("pipeline.steps.reply_generation.get_compressed_session", new_callable=AsyncMock) as mock_compressed, \
             patch("config.prompts.setup_default_sections"), \
             patch("config.prompts.get_prompt_registry") as mock_registry, \
             patch("pipeline.steps.reply_generation.markdown_to_text") as mock_md:

            mock_get_ctx.return_value = []
            mock_retrieve.return_value = []
            mock_compressed.return_value = []
            mock_registry.return_value.section_count = 5
            mock_registry.return_value.assemble.return_value = "enhanced prompt"
            mock_md.side_effect = lambda x: x

            result, pending = await generate_reply(ctx, use_agent=False, complexity=0, effort="low")

        self.assertIsNotNone(result)
        self.assertIsNone(pending)

    async def test_agent_reply_mode(self):
        from pipeline.steps.reply_generation import generate_reply
        ctx = _make_ctx()

        with patch("pipeline.steps.reply_generation.get_context_messages") as mock_get_ctx, \
             patch("pipeline.steps.reply_generation.retrieve_memories") as mock_retrieve, \
             patch("pipeline.steps.reply_generation.get_compressed_session", new_callable=AsyncMock) as mock_compressed, \
             patch("config.prompts.setup_default_sections"), \
             patch("config.prompts.get_prompt_registry") as mock_registry, \
             patch("base.service_registry.Services.agent") as mock_agent, \
             patch("pipeline.steps.reply_generation.markdown_to_text") as mock_md:

            mock_get_ctx.return_value = []
            mock_retrieve.return_value = []
            mock_compressed.return_value = []
            mock_registry.return_value.section_count = 5
            mock_registry.return_value.assemble.return_value = "enhanced prompt"
            mock_agent.return_value.run = AsyncMock(return_value="Agent回复内容")
            mock_md.side_effect = lambda x: x

            result, pending = await generate_reply(ctx, use_agent=True, complexity=1, effort="medium")

        self.assertEqual(result, "Agent回复内容")
        self.assertIsNotNone(pending)
        self.assertEqual(len(pending), 2)  # type: ignore[arg-type]

    async def test_agent_mode_failure(self):
        from pipeline.steps.reply_generation import generate_reply
        ctx = _make_ctx()

        with patch("pipeline.steps.reply_generation.get_context_messages") as mock_get_ctx, \
             patch("pipeline.steps.reply_generation.retrieve_memories") as mock_retrieve, \
             patch("pipeline.steps.reply_generation.get_compressed_session", new_callable=AsyncMock) as mock_compressed, \
             patch("config.prompts.setup_default_sections"), \
             patch("config.prompts.get_prompt_registry") as mock_registry, \
             patch("base.service_registry.Services.agent") as mock_agent, \
             patch("pipeline.steps.reply_generation.markdown_to_text") as mock_md:

            mock_get_ctx.return_value = []
            mock_retrieve.return_value = []
            mock_compressed.return_value = []
            mock_registry.return_value.section_count = 5
            mock_registry.return_value.assemble.return_value = "enhanced prompt"
            mock_agent.return_value.run = AsyncMock(side_effect=Exception("agent error"))
            mock_md.side_effect = lambda x: x

            result, pending = await generate_reply(ctx, use_agent=True, complexity=0, effort="low")

        self.assertIn("处理失败", result)
        self.assertIsNone(pending)
