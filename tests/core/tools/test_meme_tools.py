#!/usr/bin/env python3
# tests/core/tools/test_meme_tools.py
"""
表情包相关 Agent 工具测试。

覆盖：
  - list_memes（表情包图片表查询：分页、标签过滤、服务不可用、异常兜底）
  - get_meme_image（按表情 ID 查看视觉特征：元数据、图片缺失、描述服务不可用/失败）
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from base.service_registry import Services
from base.tool_base import collect_tool_images
from tests.tmp_utils import workspace_tmpdir


class _FakeMemeService:
    """最小化的 MemeService 替身（仅实现工具用到的方法）。"""

    def __init__(self, items=None, total=0, info=None):
        self.items = items or []
        self.total = total
        self.info = info
        self.list_calls: list[dict] = []
        self.info_calls: list[int] = []

    async def list_memes(self, page=1, page_size=10, tag_filter=None):
        self.list_calls.append({"page": page, "page_size": page_size, "tag_filter": tag_filter})
        return self.items, self.total

    async def get_meme_info(self, meme_id):
        self.info_calls.append(meme_id)
        return self.info


class _FakeCaptionService:
    def __init__(self, caption="一张露出开心笑容的表情包"):
        self.caption = caption
        self.calls: list[bytes] = []

    async def caption_image(self, image_data: bytes):
        self.calls.append(image_data)
        return self.caption


class MockImageCaptionService:
    """类名与生产 Mock 一致，工具应识别为「未配置」。"""

    async def caption_image(self, image_data: bytes):
        return "这是一张图片，具体内容需要进一步分析。"


class TestListMemesToolMeta(unittest.TestCase):
    def setUp(self):
        from core.tools.list_memes import ListMemesTool

        self.tool = ListMemesTool()

    def test_name_and_schema(self):
        self.assertEqual(self.tool.name, "list_memes")
        props = self.tool.parameters["properties"]
        for key in ("page", "page_size", "tag"):
            self.assertIn(key, props)
        self.assertFalse(self.tool.enable_rtk)
        self.assertTrue(self.tool.description)


class TestListMemesToolExecute(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from core.tools.list_memes import ListMemesTool

        self.tool = ListMemesTool()

    async def test_service_unavailable(self):
        with patch.object(Services, "meme", return_value=None):
            result = await self.tool.execute()
        self.assertIn("表情包服务未启用", result)

    async def test_lists_items_with_pagination(self):
        service = _FakeMemeService(
            items=[
                {"id": 1, "file_path": "/data/memes/abc.jpg", "tags": ["开心"], "usage_count": 3},
                {"id": 2, "file_path": "/data/memes/def.png", "tags": [], "usage_count": 0},
            ],
            total=42,
        )
        with patch.object(Services, "meme", return_value=service):
            result = await self.tool.execute(page=1, page_size=20)
        self.assertIn("共 42 个", result)
        self.assertIn("第 1/3 页", result)
        self.assertIn("ID 1", result)
        self.assertIn("标签：开心", result)
        self.assertIn("abc.jpg", result)
        self.assertIn("无标签", result)
        self.assertIn("page=2", result)
        self.assertEqual(service.list_calls[0]["page_size"], 20)

    async def test_page_size_clamped(self):
        service = _FakeMemeService(items=[], total=0)
        with patch.object(Services, "meme", return_value=service):
            await self.tool.execute(page=0, page_size=999)
        self.assertEqual(service.list_calls[0]["page"], 1)
        self.assertEqual(service.list_calls[0]["page_size"], 50)

    async def test_tag_filter_empty_result(self):
        service = _FakeMemeService(items=[], total=0)
        with patch.object(Services, "meme", return_value=service):
            result = await self.tool.execute(tag="无语")
        self.assertIn("没有标签为「无语」", result)
        self.assertEqual(service.list_calls[0]["tag_filter"], "无语")

    async def test_empty_table(self):
        service = _FakeMemeService(items=[], total=0)
        with patch.object(Services, "meme", return_value=service):
            result = await self.tool.execute()
        self.assertIn("表情包图片表为空", result)

    async def test_invalid_page_arg(self):
        with patch.object(Services, "meme", return_value=_FakeMemeService()):
            result = await self.tool.execute(page="abc")
        self.assertIn("必须是整数", result)

    async def test_service_exception_is_swallowed(self):
        service = _FakeMemeService()
        service.list_memes = AsyncMock(side_effect=RuntimeError("db locked"))
        with patch.object(Services, "meme", return_value=service):
            result = await self.tool.execute()
        self.assertIn("查询表情包列表失败", result)


class TestGetMemeImageToolMeta(unittest.TestCase):
    def setUp(self):
        from core.tools.get_meme_image import GetMemeImageTool

        self.tool = GetMemeImageTool()

    def test_name_and_schema(self):
        self.assertEqual(self.tool.name, "get_meme_image")
        self.assertIn("meme_id", self.tool.parameters["properties"])
        self.assertEqual(self.tool.parameters["required"], ["meme_id"])
        self.assertFalse(self.tool.enable_rtk)


class TestGetMemeImageToolExecute(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from core.tools.get_meme_image import GetMemeImageTool

        self.tool = GetMemeImageTool()
        self.ctx = workspace_tmpdir()
        self.tmpdir = self.ctx.__enter__()

    def tearDown(self):
        self.ctx.__exit__(None, None, None)

    def _info(self, file_path: str):
        return {
            "id": 7,
            "file_path": file_path,
            "tags": ["开心", "笑"],
            "usage_count": 12,
            "source": "group",
            "created_at": "2026-01-01 00:00:00",
        }

    async def test_service_unavailable(self):
        with patch.object(Services, "meme", return_value=None):
            result = await self.tool.execute(meme_id=7)
        self.assertIn("表情包服务未启用", result)

    async def test_invalid_id(self):
        with patch.object(Services, "meme", return_value=_FakeMemeService()):
            result = await self.tool.execute(meme_id="abc")
        self.assertIn("必须是整数", result)

    async def test_not_found(self):
        service = _FakeMemeService(info=None)
        with patch.object(Services, "meme", return_value=service):
            result = await self.tool.execute(meme_id=7)
        self.assertIn("未找到 ID 为 7 的表情包", result)
        self.assertEqual(service.info_calls, [7])

    async def test_missing_file_degrades_to_tags(self):
        service = _FakeMemeService(info=self._info(str(Path(self.tmpdir) / "missing.jpg")))
        with patch.object(Services, "meme", return_value=service):
            result = await self.tool.execute(meme_id=7)
        self.assertIn("标签：开心、笑", result)
        self.assertIn("图片文件不存在", result)

    async def test_caption_returned_as_visual_feature(self):
        image = Path(self.tmpdir) / "a.jpg"
        image.write_bytes(b"\x89PNG\r\n\x1a\nfake")
        service = _FakeMemeService(info=self._info(str(image)))
        caption = _FakeCaptionService()
        with patch.object(Services, "meme", return_value=service), patch.object(
            Services, "image_caption", return_value=caption
        ):
            result = await self.tool.execute(meme_id=7)
        self.assertIn("视觉特征：一张露出开心笑容的表情包", result)
        self.assertIn("使用次数：12", result)
        self.assertIn("文件：a.jpg", result)
        self.assertEqual(caption.calls, [b"\x89PNG\r\n\x1a\nfake"])

    async def test_mock_caption_service_is_treated_as_unconfigured(self):
        image = Path(self.tmpdir) / "b.jpg"
        image.write_bytes(b"fake")
        service = _FakeMemeService(info=self._info(str(image)))
        with patch.object(Services, "meme", return_value=service), patch.object(
            Services, "image_caption", return_value=MockImageCaptionService()
        ):
            result = await self.tool.execute(meme_id=7)
        self.assertIn("未配置可用的图像描述服务", result)
        self.assertNotIn("这是一张图片", result)

    async def test_vision_enabled_emits_original_image(self):
        """开启主模型视觉识别时，应附带原图而不是走图像描述服务。"""
        image = Path(self.tmpdir) / "d.png"
        payload = b"\x89PNG\r\n\x1a\nfake-image"
        image.write_bytes(payload)
        service = _FakeMemeService(info=self._info(str(image)))
        caption = _FakeCaptionService()
        with (
            patch("core.tools.get_meme_image._vision_enabled", return_value=True),
            patch.object(Services, "meme", return_value=service),
            patch.object(Services, "image_caption", return_value=caption),
            collect_tool_images() as bucket,
        ):
            result = await self.tool.execute(meme_id=7)
        self.assertEqual(bucket, [payload])
        self.assertIn("附带原图", result)
        self.assertEqual(caption.calls, [])

    async def test_caption_failure_degrades(self):
        image = Path(self.tmpdir) / "c.jpg"
        image.write_bytes(b"fake")
        service = _FakeMemeService(info=self._info(str(image)))
        caption = _FakeCaptionService()
        caption.caption_image = AsyncMock(side_effect=RuntimeError("boom"))
        with patch.object(Services, "meme", return_value=service), patch.object(
            Services, "image_caption", return_value=caption
        ):
            result = await self.tool.execute(meme_id=7)
        self.assertIn("图像描述生成失败", result)


if __name__ == "__main__":
    unittest.main()
