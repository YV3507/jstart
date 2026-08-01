#!/usr/bin/env python3
# tests/utils/test_media.py
"""
测试媒体处理模块 (utils/media/media.py)。

覆盖：
  - download_image：成功下载和各类失败
  - process_images：OCR 与描述生成的正常/异常路径
  - store_images_as_memory：记忆存储的流程控制
  - _reset_media_semaphores：热重载信号量重置
  - _get_download_semaphore / _get_ocr_semaphore：信号量懒初始化
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.config_view import NetworkConfig

_MOCK_NET_CFG = NetworkConfig(
    image_download_concurrency=3,
    ocr_concurrency=2,
    one_bot_api_base="http://127.0.0.1:3000",
    web_search_request_timeout=10,
    web_search_max_results=5,
    aliyun_iqs_api_key="",
    aliyun_iqs_endpoint="",
    aliyun_iqs_engine_type="Generic",
)

from utils.media.media import (
    _get_download_semaphore,
    _get_ocr_semaphore,
    _reset_media_semaphores,
    download_image,
    process_images,
    store_images_as_memory,
)


class TestDownloadImage(unittest.IsolatedAsyncioTestCase):
    """测试图片下载函数"""

    @patch("utils.media.media.httpx.AsyncClient")
    @patch("utils.media.media._get_cfg", return_value=_MOCK_NET_CFG)
    async def test_download_success(self, mock_cfg, mock_client_class):
        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.content = b"fake_image_bytes"
        mock_client.__aenter__.return_value.get = AsyncMock(return_value=mock_response)
        mock_client_class.return_value = mock_client

        result = await download_image("http://example.com/test.jpg")
        self.assertEqual(result, b"fake_image_bytes")

    @patch("utils.media.media.httpx.AsyncClient")
    @patch("utils.media.media._get_cfg", return_value=_MOCK_NET_CFG)
    async def test_download_non_200(self, mock_cfg, mock_client_class):
        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.status_code = 404
        mock_client.__aenter__.return_value.get = AsyncMock(return_value=mock_response)
        mock_client_class.return_value = mock_client

        result = await download_image("http://example.com/notfound.jpg")
        self.assertIsNone(result)

    @patch("utils.media.media.httpx.AsyncClient")
    @patch("utils.media.media._get_cfg", return_value=_MOCK_NET_CFG)
    async def test_download_exception(self, mock_cfg, mock_client_class):
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value.get = AsyncMock(side_effect=Exception("connection error"))
        mock_client_class.return_value = mock_client

        # 修复后 download_image 会重抛异常使 @common_retry 生效
        with self.assertRaises(Exception):
            await download_image("http://example.com/error.jpg")



class TestProcessImages(unittest.IsolatedAsyncioTestCase):
    """测试图片处理（OCR + 描述生成）"""

    @patch("utils.media.media._get_cfg", return_value=_MOCK_NET_CFG)
    async def test_no_images(self, mock_cfg):
        ocr, captions = await process_images([], None, None)
        self.assertEqual(ocr, "")
        self.assertEqual(captions, [])

    @patch("utils.media.media._get_cfg", return_value=_MOCK_NET_CFG)
    async def test_ocr_and_caption_success(self, mock_cfg):
        ocr_service = MagicMock()
        ocr_service.extract_text = AsyncMock(return_value="识别文字")
        caption_service = MagicMock()
        caption_service.caption_image = AsyncMock(return_value="一张图片描述")

        ocr, captions = await process_images([b"img_data"], ocr_service, caption_service)
        self.assertIn("识别文字", ocr)
        self.assertEqual(len(captions), 1)
        self.assertEqual(captions[0], "一张图片描述")

    @patch("utils.media.media._get_cfg", return_value=_MOCK_NET_CFG)
    async def test_ocr_failure_does_not_block(self, mock_cfg):
        ocr_service = MagicMock()
        ocr_service.extract_text = AsyncMock(side_effect=Exception("OCR failed"))
        caption_service = MagicMock()
        caption_service.caption_image = AsyncMock(return_value="描述")

        ocr, captions = await process_images([b"img"], ocr_service, caption_service)
        self.assertEqual(ocr, "")
        self.assertEqual(len(captions), 1)

    @patch("utils.media.media._get_cfg", return_value=_MOCK_NET_CFG)
    async def test_caption_failure_returns_error_placeholder(self, mock_cfg):
        ocr_service = MagicMock()
        ocr_service.extract_text = AsyncMock(return_value="")
        caption_service = MagicMock()
        caption_service.caption_image = AsyncMock(side_effect=Exception("caption error"))

        ocr, captions = await process_images([b"img"], ocr_service, caption_service)
        self.assertEqual(len(captions), 1)
        self.assertTrue(captions[0].startswith("[ERROR:"))

    @patch("utils.media.media._get_cfg", return_value=_MOCK_NET_CFG)
    async def test_no_caption_service(self, mock_cfg):
        ocr_service = MagicMock()
        ocr_service.extract_text = AsyncMock(return_value="OCR text")

        ocr, captions = await process_images([b"img", b"img2"], ocr_service, None)
        self.assertIn("OCR text", ocr)
        self.assertEqual(len(captions), 2)
        self.assertTrue(captions[0].startswith("[ERROR:no_service]"))

    @patch("utils.media.media._get_cfg", return_value=_MOCK_NET_CFG)
    async def test_no_ocr_service(self, mock_cfg):
        caption_service = MagicMock()
        caption_service.caption_image = AsyncMock(return_value="描述")

        ocr, captions = await process_images([b"img"], None, caption_service)
        self.assertEqual(ocr, "")

    @patch("utils.media.media._get_cfg", return_value=_MOCK_NET_CFG)
    async def test_multiple_images_maintains_order(self, mock_cfg):
        ocr_service = MagicMock()
        ocr_service.extract_text = AsyncMock(side_effect=[
            "第一张OCR", "第二张OCR",
        ])
        caption_service = MagicMock()
        caption_service.caption_image = AsyncMock(side_effect=[
            "第一张描述", "第二张描述",
        ])

        ocr, captions = await process_images([b"img1", b"img2"], ocr_service, caption_service)
        self.assertEqual(len(captions), 2)
        self.assertEqual(captions[0], "第一张描述")
        self.assertEqual(captions[1], "第二张描述")


class TestStoreImagesAsMemory(unittest.IsolatedAsyncioTestCase):
    """测试将图片描述存储到记忆"""

    @patch("utils.media.media._get_cfg", return_value=_MOCK_NET_CFG)
    async def test_store_with_precomputed_captions(self, mock_cfg):
        memory_service = MagicMock()
        memory_service.add = AsyncMock()
        caption_service = MagicMock()

        await store_images_as_memory(
            "conv_001", [b"img1", b"img2"], 123, "用户",
            memory_service, caption_service,
            precomputed_captions=["猫的图片", "狗的图片"],
        )
        self.assertEqual(memory_service.add.call_count, 2)

    @patch("utils.media.media._get_cfg", return_value=_MOCK_NET_CFG)
    async def test_skip_empty_memory_service(self, mock_cfg):
        caption_service = MagicMock()
        await store_images_as_memory("conv_001", [b"img"], 123, "用户", None, caption_service)
        caption_service.caption_image.assert_not_called()

    @patch("utils.media.media._get_cfg", return_value=_MOCK_NET_CFG)
    async def test_skip_error_captions(self, mock_cfg):
        memory_service = MagicMock()
        memory_service.add = AsyncMock()
        caption_service = MagicMock()
        caption_service.caption_image = AsyncMock(return_value="[ERROR:something]")

        await store_images_as_memory(
            "conv_001", [b"img"], 123, "用户",
            memory_service, caption_service,
        )
        memory_service.add.assert_not_called()

    @patch("utils.media.media._get_cfg", return_value=_MOCK_NET_CFG)
    async def test_store_appends_image_description_prefix(self, mock_cfg):
        memory_service = MagicMock()
        memory_service.add = AsyncMock()
        caption_service = MagicMock()
        caption_service.caption_image = AsyncMock(return_value="一只猫")

        await store_images_as_memory(
            "conv_001", [b"img"], 123, "用户",
            memory_service, caption_service,
        )
        call_kwargs = memory_service.add.call_args.kwargs
        content = call_kwargs["content"]
        self.assertIn("[图片描述]", content)
        self.assertIn("一只猫", content)


class TestMediaSemaphores(unittest.TestCase):
    """测试信号量管理"""

    def setUp(self):
        _reset_media_semaphores()

    def test_get_download_semaphore_lazy_init(self):
        sem = _get_download_semaphore()
        self.assertIsNotNone(sem)
        self.assertEqual(sem._value, 3)

    def test_get_ocr_semaphore_lazy_init(self):
        sem = _get_ocr_semaphore()
        self.assertIsNotNone(sem)
        self.assertEqual(sem._value, 2)

    def test_reset_semaphores(self):
        old_dl = _get_download_semaphore()
        old_ocr = _get_ocr_semaphore()
        _reset_media_semaphores()
        new_dl = _get_download_semaphore()
        new_ocr = _get_ocr_semaphore()
        self.assertIsNot(new_dl, old_dl)
        self.assertIsNot(new_ocr, old_ocr)


if __name__ == "__main__":
    unittest.main()
