#!/usr/bin/env python3
# tests/pipeline/test_pipeline_steps.py
"""
测试 pipeline/steps/ 中的各步骤逻辑。

覆盖：
  - audit: audit_input / audit_output 审核流
  - image_processing: extract_images / process_images / build_final_text
  - routing: route 自适应路由
  - memory_steps: retrieve_memories / store_memories

所有外部依赖通过 mock 注入，tearDownModule 清理。
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# ---------------------------------------------------------------------------
# Module-level mocks
# ---------------------------------------------------------------------------
# 【2026-08】pipeline/steps/* 已改用 TYPE_CHECKING 导入 nonebot 类型，
# 模块级 mock 注入已不再必要。移除注入以避免 pytest 收集后续测试模块时
# sys.modules["nonebot"] 被 MagicMock 污染（导致 commands 等模块级
# import nonebot 的收集报错）。若未来 steps 恢复模块级 nonebot 依赖，
# 请恢复此注入。
# _MOCKED_KEYS = []
# for _mod_name in ("nonebot", "nonebot.adapters", "nonebot.adapters.onebot",
#                    "nonebot.adapters.onebot.v11"):
#     if _mod_name not in sys.modules:
#         sys.modules[_mod_name] = MagicMock()
#         _MOCKED_KEYS.append(_mod_name)


def tearDownModule():
    # 兼容保留：模块级 mock 注入已移除（见上方注释），无需清理
    for _k in getattr(sys, "_pipeline_steps_mocked_keys", ()):
        sys.modules.pop(_k, None)


# =============================================================================
# Audit Steps
# =============================================================================

class TestAuditSteps(unittest.IsolatedAsyncioTestCase):
    """测试 audit_input / audit_output 审核步骤"""

    def setUp(self):
        self.ctx = MagicMock()
        self.ctx._cfg.enable_input_audit = True
        self.ctx._cfg.enable_output_audit = True
        self.ctx.user_id = 12345
        self.ctx.final_text = "这是一条测试消息"

    async def test_audit_input_disabled_passes(self):
        self.ctx._cfg.enable_input_audit = False
        from pipeline.steps.audit import audit_input
        result = await audit_input(self.ctx)
        self.assertTrue(result)

    async def test_audit_input_no_service_passes(self):
        self.ctx.audit_service = None
        from pipeline.steps.audit import audit_input
        result = await audit_input(self.ctx)
        self.assertTrue(result)

    async def test_audit_input_passes(self):
        mock_service = MagicMock()
        mock_service.audit_text = AsyncMock(return_value=(True, "", {}))
        self.ctx.audit_service = mock_service
        from pipeline.steps.audit import audit_input
        result = await audit_input(self.ctx)
        self.assertTrue(result)
        mock_service.audit_text.assert_awaited_once_with("这是一条测试消息", "input")

    async def test_audit_input_blocked(self):
        mock_service = MagicMock()
        mock_service.audit_text = AsyncMock(return_value=(False, "敏感内容", {}))
        self.ctx.audit_service = mock_service
        from pipeline.steps.audit import audit_input
        result = await audit_input(self.ctx)
        self.assertFalse(result)

    async def test_audit_input_exception_passes_gracefully(self):
        mock_service = MagicMock()
        mock_service.audit_text = AsyncMock(side_effect=Exception("API error"))
        self.ctx.audit_service = mock_service
        from pipeline.steps.audit import audit_input
        result = await audit_input(self.ctx)
        self.assertTrue(result)

    async def test_audit_output_disabled_passes(self):
        self.ctx._cfg.enable_output_audit = False
        from pipeline.steps.audit import audit_output
        result = await audit_output(self.ctx, "reply text")
        self.assertTrue(result)

    async def test_audit_output_blocked(self):
        mock_service = MagicMock()
        mock_service.audit_text = AsyncMock(return_value=(False, "违规", {}))
        self.ctx.audit_service = mock_service
        from pipeline.steps.audit import audit_output
        result = await audit_output(self.ctx, "bad reply")
        self.assertFalse(result)

    async def test_audit_output_passes(self):
        mock_service = MagicMock()
        mock_service.audit_text = AsyncMock(return_value=(True, "", {}))
        self.ctx.audit_service = mock_service
        from pipeline.steps.audit import audit_output
        result = await audit_output(self.ctx, "good reply")
        self.assertTrue(result)

    async def test_audit_output_exception_passes_gracefully(self):
        mock_service = MagicMock()
        mock_service.audit_text = AsyncMock(side_effect=Exception("error"))
        self.ctx.audit_service = mock_service
        from pipeline.steps.audit import audit_output
        result = await audit_output(self.ctx, "reply")
        self.assertTrue(result)


# =============================================================================
# Image Processing Steps
# =============================================================================

class TestImageProcessingSteps(unittest.IsolatedAsyncioTestCase):
    """测试图片处理步骤"""

    def setUp(self):
        self.ctx = MagicMock()
        self.ctx._cfg.enable_vision = False
        self.ctx.base_event = MagicMock()
        self.ctx.images_data = []
        self.ctx.ocr_text = ""
        self.ctx.captions = []
        self.ctx._captions = []
        self.ctx.ensure_enhanced_message = AsyncMock()

    async def test_process_images_vision_enabled_skips(self):
        self.ctx._cfg.enable_vision = True
        self.ctx.images_data = [b"img1"]
        from pipeline.steps.image_processing import process_images
        await process_images(self.ctx)
        self.assertEqual(self.ctx.ocr_text, "")
        self.assertEqual(self.ctx.captions, [])

    async def test_process_images_no_data_skips(self):
        from pipeline.steps.image_processing import process_images
        await process_images(self.ctx)
        # No images_data, should skip

    async def test_process_images_calls_process(self):
        self.ctx.images_data = [b"img1"]
        self.ctx.ocr_service = MagicMock()
        self.ctx.image_caption_service = MagicMock()
        from pipeline.steps.image_processing import process_images

        with patch("pipeline.steps.image_processing._process_images",
                   AsyncMock(return_value=("OCR text", ["caption"]))):
            await process_images(self.ctx)
            self.assertEqual(self.ctx.ocr_text, "OCR text")
            self.assertEqual(self.ctx.captions, ["caption"])
            self.assertEqual(self.ctx._captions, ["caption"])

    async def test_build_final_text_group_with_text(self):
        self.ctx.is_group = True
        self.ctx.user_text = "测试消息"
        self.ctx.user_name = "测试用户"
        self.ctx.user_id = 12345
        self.ctx.ocr_text = ""
        self.ctx.captions = []
        self.ctx.images_data = []
        from pipeline.steps.image_processing import build_final_text
        await build_final_text(self.ctx)
        self.assertIn("测试用户[12345]", self.ctx.final_text)
        self.assertIn("测试消息", self.ctx.final_text)

    async def test_build_final_text_group_without_text(self):
        self.ctx.is_group = True
        self.ctx.user_text = ""
        self.ctx.user_name = "测试用户"
        self.ctx.user_id = 12345
        self.ctx.ocr_text = ""
        self.ctx.captions = []
        self.ctx.images_data = [b"img"]
        from pipeline.steps.image_processing import build_final_text
        await build_final_text(self.ctx)
        self.assertIn("发送了一条消息", self.ctx.final_text)

    async def test_build_final_text_with_ocr_and_captions(self):
        self.ctx.is_group = False
        self.ctx.user_text = "hello"
        self.ctx.user_name = "user"
        self.ctx.user_id = 1
        self.ctx.ocr_text = "识别文字"
        self.ctx.captions = ["描述1"]
        self.ctx.images_data = [b"img"]
        from pipeline.steps.image_processing import build_final_text
        await build_final_text(self.ctx)
        self.assertIn("hello", self.ctx.final_text)
        self.assertIn("识别文字", self.ctx.final_text)
        self.assertIn("描述1", self.ctx.final_text)

    async def test_build_final_text_empty_parts(self):
        self.ctx.is_group = False
        self.ctx.user_text = ""
        self.ctx.user_name = ""
        self.ctx.user_id = 0
        self.ctx.ocr_text = ""
        self.ctx.captions = []
        self.ctx.images_data = []
        from pipeline.steps.image_processing import build_final_text
        await build_final_text(self.ctx)
        self.assertIn("未能提取到有效文本", self.ctx.final_text)

    async def test_extract_images_protocol_mode(self):
        self.ctx.base_event = MagicMock()
        self.ctx.base_event.message.get_images.return_value = []
        from pipeline.steps.image_processing import extract_images
        await extract_images(self.ctx)
        self.assertEqual(self.ctx.images_data, [])


# =============================================================================
# Routing Step
# =============================================================================

class TestRoutingStep(unittest.IsolatedAsyncioTestCase):
    """测试路由步骤"""

    def setUp(self):
        self.ctx = MagicMock()
        self.ctx.final_text = "测试消息"
        self.ctx.llm_service = MagicMock()

    async def test_route_default_when_no_llm(self):
        self.ctx.llm_service = None
        from pipeline.steps.routing import route
        complexity, effort, is_injection = await route(self.ctx)
        self.assertEqual(complexity, 0)
        self.assertFalse(is_injection)

    async def test_route_returns_complexity(self):
        self.ctx.llm_service.adaptive_router = AsyncMock(return_value=(2, "high", False))
        from pipeline.steps.routing import route
        complexity, effort, is_injection = await route(self.ctx)
        self.assertEqual(complexity, 2)
        self.assertEqual(effort, "high")
        self.assertFalse(is_injection)

    async def test_route_detects_injection(self):
        self.ctx.llm_service.adaptive_router = AsyncMock(return_value=(0, "low", True))
        from pipeline.steps.routing import route
        complexity, effort, is_injection = await route(self.ctx)
        self.assertTrue(is_injection)

    async def test_route_exception_defaults(self):
        self.ctx.llm_service.adaptive_router = AsyncMock(
            side_effect=Exception("routing error")
        )
        from pipeline.steps.routing import route
        complexity, effort, is_injection = await route(self.ctx)
        self.assertEqual(complexity, 0)
        self.assertEqual(effort, "low")
        self.assertFalse(is_injection)

    async def test_route_passes_send_func(self):
        send_func = MagicMock()
        self.ctx.llm_service.adaptive_router = AsyncMock(return_value=(1, "medium", False))
        from pipeline.steps.routing import route
        await route(self.ctx, send_func)
        self.ctx.llm_service.adaptive_router.assert_awaited_once_with(
            "测试消息", send_func
        )


# =============================================================================
# Memory Steps
# =============================================================================

class TestMemorySteps(unittest.IsolatedAsyncioTestCase):
    """测试记忆检索和存储步骤"""

    def setUp(self):
        self.ctx = MagicMock()
        self.ctx._cfg.enable_long_term_memory = True
        self.ctx.memory_service = MagicMock()
        self.ctx.conversation_id = "conv_001"
        self.ctx.final_text = "用户消息"
        self.ctx.user_id = 12345
        self.ctx.user_name = "测试用户"
        self.ctx.images_data = []
        self.ctx.image_caption_service = None
        self.ctx.ocr_service = None
        self.ctx._captions = []

    async def test_retrieve_disabled_returns_empty(self):
        self.ctx._cfg.enable_long_term_memory = False
        from pipeline.steps.memory_steps import retrieve_memories
        result = await retrieve_memories(self.ctx, "medium")
        self.assertEqual(result, [])

    async def test_retrieve_no_service_returns_empty(self):
        self.ctx.memory_service = None
        from pipeline.steps.memory_steps import retrieve_memories
        result = await retrieve_memories(self.ctx, "medium")
        self.assertEqual(result, [])

    async def test_retrieve_returns_memories(self):
        self.ctx._cfg.enable_ai_retrieval = False
        self.ctx.memory_service.search_adaptive = AsyncMock(
            return_value=["记忆1", "记忆2"]
        )
        from pipeline.steps.memory_steps import retrieve_memories
        result = await retrieve_memories(self.ctx, "medium")
        self.assertEqual(result, ["记忆1", "记忆2"])
        self.ctx.memory_service.search_adaptive.assert_awaited_once_with(
            "conv_001", "用户消息", "medium"
        )

    async def test_retrieve_exception_returns_empty(self):
        self.ctx._cfg.enable_ai_retrieval = False
        self.ctx.memory_service.search_adaptive = AsyncMock(
            side_effect=Exception("search error")
        )
        from pipeline.steps.memory_steps import retrieve_memories
        result = await retrieve_memories(self.ctx, "medium")
        self.assertEqual(result, [])

    async def test_store_memories_with_long_term(self):
        self.ctx.memory_service = MagicMock()
        self.ctx.memory_service.add = AsyncMock()
        self.ctx.memory_service.append_user_fact = AsyncMock()

        from pipeline.steps.memory_steps import store_memories
        with (
            patch("pipeline.steps.memory_steps.update_context", AsyncMock()),
            patch("pipeline.steps.memory_steps.store_images_as_memory"),
        ):
            await store_memories(self.ctx, "回复消息")

        # append_user_fact 在 asyncio.create_task 中调用，需要让事件循环执行它
        import asyncio
        await asyncio.sleep(0)

        self.assertTrue(self.ctx.memory_service.add.await_count > 0)
        self.ctx.memory_service.append_user_fact.assert_awaited_once()

    async def test_store_memories_long_term_disabled(self):
        self.ctx._cfg.enable_long_term_memory = False
        from pipeline.steps.memory_steps import store_memories
        with patch("pipeline.steps.memory_steps.update_context", AsyncMock()):
            await store_memories(self.ctx, "回复")
        self.ctx.memory_service.add.assert_not_called()

    async def test_store_images_skipped_when_vision_enabled(self):
        """开启主模型视觉识别时，不再调用图像描述、不存图片描述记忆。"""
        self.ctx._cfg.enable_vision = True
        self.ctx.images_data = [b"image-bytes"]
        self.ctx.memory_service = MagicMock()
        self.ctx.memory_service.add = AsyncMock()
        self.ctx.memory_service.append_user_fact = AsyncMock()
        caption = MagicMock()
        caption.caption_image = AsyncMock(return_value="描述")
        self.ctx.image_caption_service = caption

        from pipeline.steps.memory_steps import store_memories
        with (
            patch("pipeline.steps.memory_steps.update_context", AsyncMock()),
            patch(
                "pipeline.steps.memory_steps.store_images_as_memory", AsyncMock()
            ) as store,
        ):
            await store_memories(self.ctx, "回复")

        import asyncio
        await asyncio.sleep(0)
        store.assert_not_awaited()
        caption.caption_image.assert_not_awaited()


class TestImageCaptionServiceProperty(unittest.TestCase):
    """MessageContext.image_caption_service 在视觉开启时不应启用。"""

    def test_disabled_when_vision_enabled(self):
        from types import SimpleNamespace

        from pipeline.message_context import MessageContext

        ctx = MessageContext.__new__(MessageContext)
        ctx._cfg = SimpleNamespace(enable_vision=True)
        ctx._image_caption_service = None
        self.assertIsNone(ctx.image_caption_service)


if __name__ == "__main__":
    unittest.main()
