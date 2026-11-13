#!/usr/bin/env python3
# tests/core/tools/test_meme_tools.py
"""
表情包相关 Agent 工具测试。

覆盖：
  - list_memes（表情包图片表查询：分页、标签过滤、服务不可用、异常兜底）
  - get_meme_image_by_id（按 ID 查看图片真实内容：元数据、文件缺失、
    图像描述服务不可用/失败、视觉开启时直接附图）
  - get_meme_image_by_keyword（按关键词/标签检索并查看图片：精确命中、
    模糊回退、未命中、图片内容处理）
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

    def __init__(
        self,
        items=None,
        total=0,
        info=None,
        tag_result=None,
        fuzzy_result=None,
    ):
        self.items = items or []
        self.total = total
        self.info = info
        self.tag_result = tag_result
        self.fuzzy_result = fuzzy_result
        self.list_calls: list[dict] = []
        self.info_calls: list[int] = []
        self.tag_calls: list[str] = []
        self.fuzzy_calls: list[str] = []

    async def list_memes(self, page=1, page_size=10, tag_filter=None):
        self.list_calls.append(
            {"page": page, "page_size": page_size, "tag_filter": tag_filter}
        )
        return self.items, self.total

    async def get_meme_info(self, meme_id):
        self.info_calls.append(meme_id)
        return self.info

    async def get_meme_by_tag(self, tag):
        self.tag_calls.append(tag)
        return self.tag_result

    async def get_meme_by_tag_fuzzy(self, tag):
        self.fuzzy_calls.append(tag)
        return self.fuzzy_result


class _FakeCaptionService:
    def __init__(self, caption="一张露出开心笑容的表情包"):
        self.caption = caption
        self.calls: list[bytes] = []

    async def caption_image(self, image_data: bytes):
        self.calls.append(image_data)
        return self.caption


class _BrokenCaptionService:
    async def caption_image(self, image_data: bytes):
        raise RuntimeError("caption boom")


class MockImageCaptionService:
    """类名与生产 Mock 一致，工具应识别为「未配置」。"""

    async def caption_image(self, image_data: bytes):
        return "这是一张图片，具体内容需要进一步分析。"


PNG_BYTES = b"\x89PNG\r\n\x1a\nfake"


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
                {
                    "id": 1,
                    "file_path": "/data/memes/abc.jpg",
                    "tags": ["开心"],
                    "usage_count": 3,
                },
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


class TestGetMemeImageByIdToolMeta(unittest.TestCase):
    def setUp(self):
        from core.tools.get_meme_image_by_id import GetMemeImageByIdTool

        self.tool = GetMemeImageByIdTool()

    def test_name_and_schema(self):
        self.assertEqual(self.tool.name, "get_meme_image_by_id")
        props = self.tool.parameters["properties"]
        self.assertIn("meme_id", props)
        self.assertIn("reason", props)
        self.assertEqual(self.tool.parameters["required"], ["meme_id"])
        self.assertEqual(props["meme_id"]["type"], "integer")
        self.assertFalse(self.tool.enable_rtk)
        self.assertIn("视觉", self.tool.description)
        self.assertIn("不要仅凭标签", self.tool.description)


class TestGetMemeImageByIdToolExecute(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from core.tools.get_meme_image_by_id import GetMemeImageByIdTool

        self.tool = GetMemeImageByIdTool()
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
        service = _FakeMemeService(
            info=self._info(str(Path(self.tmpdir) / "missing.jpg"))
        )
        with patch.object(Services, "meme", return_value=service):
            result = await self.tool.execute(meme_id=7)
        self.assertIn("标签：开心、笑", result)
        self.assertIn("图片文件不存在", result)
        self.assertIn("不要仅凭标签想象", result)

    async def test_caption_returned_as_content(self):
        image = Path(self.tmpdir) / "a.jpg"
        image.write_bytes(PNG_BYTES)
        service = _FakeMemeService(info=self._info(str(image)))
        caption = _FakeCaptionService()
        with (
            patch.object(Services, "meme", return_value=service),
            patch.object(Services, "image_caption", return_value=caption),
        ):
            result = await self.tool.execute(meme_id=7, reason="用户想要开心表情")
        self.assertIn("图片内容：一张露出开心笑容的表情包", result)
        self.assertIn("不要仅凭标签", result)
        self.assertEqual(caption.calls, [PNG_BYTES])

    async def test_mock_caption_service_degrades(self):
        image = Path(self.tmpdir) / "a.jpg"
        image.write_bytes(PNG_BYTES)
        service = _FakeMemeService(info=self._info(str(image)))
        with (
            patch.object(Services, "meme", return_value=service),
            patch.object(
                Services, "image_caption", return_value=MockImageCaptionService()
            ),
        ):
            result = await self.tool.execute(meme_id=7)
        self.assertIn("未配置可用的图像描述服务", result)

    async def test_caption_failure_degrades(self):
        image = Path(self.tmpdir) / "a.jpg"
        image.write_bytes(PNG_BYTES)
        service = _FakeMemeService(info=self._info(str(image)))
        with (
            patch.object(Services, "meme", return_value=service),
            patch.object(Services, "image_caption", return_value=_BrokenCaptionService()),
        ):
            result = await self.tool.execute(meme_id=7)
        self.assertIn("图像描述生成失败", result)

    async def test_vision_enabled_emits_original_image(self):
        image = Path(self.tmpdir) / "a.jpg"
        image.write_bytes(PNG_BYTES)
        service = _FakeMemeService(info=self._info(str(image)))
        caption = _FakeCaptionService()
        with (
            patch.object(Services, "meme", return_value=service),
            patch.object(Services, "image_caption", return_value=caption),
            patch("core.tools.meme_image_inspect.vision_enabled", return_value=True),
            collect_tool_images() as images,
        ):
            result = await self.tool.execute(meme_id=7)
        self.assertEqual(images, [PNG_BYTES])
        self.assertIn("已在工具结果中附带原图", result)
        self.assertEqual(caption.calls, [])


class TestGetMemeImageByKeywordToolMeta(unittest.TestCase):
    def setUp(self):
        from core.tools.get_meme_image_by_keyword import GetMemeImageByKeywordTool

        self.tool = GetMemeImageByKeywordTool()

    def test_name_and_schema(self):
        self.assertEqual(self.tool.name, "get_meme_image_by_keyword")
        props = self.tool.parameters["properties"]
        self.assertIn("keyword", props)
        self.assertIn("reason", props)
        self.assertEqual(self.tool.parameters["required"], ["keyword"])
        self.assertFalse(self.tool.enable_rtk)
        self.assertIn("不要仅凭标签", self.tool.description)


class TestGetMemeImageByKeywordToolExecute(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from core.tools.get_meme_image_by_keyword import GetMemeImageByKeywordTool

        self.tool = GetMemeImageByKeywordTool()
        self.ctx = workspace_tmpdir()
        self.tmpdir = self.ctx.__enter__()

    def tearDown(self):
        self.ctx.__exit__(None, None, None)

    def _image(self, name="a.jpg"):
        image = Path(self.tmpdir) / name
        image.write_bytes(PNG_BYTES)
        return str(image)

    async def test_service_unavailable(self):
        with patch.object(Services, "meme", return_value=None):
            result = await self.tool.execute(keyword="开心")
        self.assertIn("表情包服务未启用", result)

    async def test_empty_keyword(self):
        with patch.object(Services, "meme", return_value=_FakeMemeService()):
            result = await self.tool.execute(keyword="   ")
        self.assertIn("keyword 不能为空", result)

    async def test_exact_tag_hit_with_metadata(self):
        image_path = self._image()
        service = _FakeMemeService(
            tag_result=image_path,
            items=[
                {
                    "id": 7,
                    "file_path": image_path,
                    "tags": ["开心"],
                    "usage_count": 5,
                }
            ],
            total=1,
        )
        caption = _FakeCaptionService("一张咧嘴笑的表情包")
        with (
            patch.object(Services, "meme", return_value=service),
            patch.object(Services, "image_caption", return_value=caption),
        ):
            result = await self.tool.execute(keyword="开心")
        self.assertEqual(service.tag_calls, ["开心"])
        self.assertIn("关键词：开心", result)
        self.assertIn("表情包 ID：7", result)
        self.assertIn("匹配方式：标签精确匹配", result)
        self.assertIn("图片内容：一张咧嘴笑的表情包", result)
        self.assertEqual(service.fuzzy_calls, [])

    async def test_fuzzy_fallback(self):
        image_path = self._image()
        service = _FakeMemeService(
            tag_result=None,
            fuzzy_result=image_path,
            items=[],
            total=0,
        )
        caption = _FakeCaptionService()
        with (
            patch.object(Services, "meme", return_value=service),
            patch.object(Services, "image_caption", return_value=caption),
        ):
            result = await self.tool.execute(keyword="开")
        self.assertEqual(service.fuzzy_calls, ["开"])
        self.assertIn("标签模糊匹配", result)
        self.assertIn("图片内容：一张露出开心笑容的表情包", result)

    async def test_not_found(self):
        service = _FakeMemeService(tag_result=None, fuzzy_result=None, items=[])
        with patch.object(Services, "meme", return_value=service):
            result = await self.tool.execute(keyword="不存在的标签")
        self.assertIn("没有找到与关键词「不存在的标签」匹配的表情包", result)

    async def test_vision_enabled_emits_image(self):
        image_path = self._image()
        service = _FakeMemeService(tag_result=image_path, items=[], total=0)
        caption = _FakeCaptionService()
        with (
            patch.object(Services, "meme", return_value=service),
            patch.object(Services, "image_caption", return_value=caption),
            patch("core.tools.meme_image_inspect.vision_enabled", return_value=True),
            collect_tool_images() as images,
        ):
            result = await self.tool.execute(keyword="开心")
        self.assertEqual(images, [PNG_BYTES])
        self.assertIn("已在工具结果中附带原图", result)
        self.assertEqual(caption.calls, [])


if __name__ == "__main__":
    unittest.main()
