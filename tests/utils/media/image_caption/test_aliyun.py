#!/usr/bin/env python3
# tests/utils/media/image_caption/test_aliyun.py
"""
阿里云图像描述服务测试 — 完全 mock httpx 调用，不依赖网络
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestAliyunImageCaptionService(unittest.IsolatedAsyncioTestCase):
    """测试 AliyunImageCaptionService 的各种场景"""

    def setUp(self):
        self.image_data = b"fake_image_bytes_123"

    async def test_caption_image_success(self):
        """正常返回描述文本"""
        from utils.media.image_caption.aliyun import AliyunImageCaptionService
        service = AliyunImageCaptionService(app_id="test_app", api_key="test_key")

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "output": {
                "finished": True,
                "text": "这是一张包含蓝天白云的图片",
            }
        }

        with patch("httpx.AsyncClient") as mock_client:
            mock_client.return_value.__aenter__.return_value.post = AsyncMock(return_value=mock_response)
            result = await service.caption_image(self.image_data)

        self.assertEqual(result, "这是一张包含蓝天白云的图片")

    async def test_caption_image_not_finished_with_text(self):
        """output.finished 为 False 但仍有 text 字段"""
        from utils.media.image_caption.aliyun import AliyunImageCaptionService
        service = AliyunImageCaptionService(app_id="test_app", api_key="test_key")

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "output": {
                "finished": False,
                "text": "部分描述文本",
            }
        }

        with patch("httpx.AsyncClient") as mock_client:
            mock_client.return_value.__aenter__.return_value.post = AsyncMock(return_value=mock_response)
            result = await service.caption_image(self.image_data)

        self.assertEqual(result, "部分描述文本")

    async def test_caption_image_api_error(self):
        """API 返回非 200 状态码"""
        from utils.media.image_caption.aliyun import AliyunImageCaptionService
        service = AliyunImageCaptionService(app_id="test_app", api_key="test_key")

        mock_response = MagicMock()
        mock_response.status_code = 400
        mock_response.text = "Bad Request"

        with patch("httpx.AsyncClient") as mock_client:
            mock_client.return_value.__aenter__.return_value.post = AsyncMock(return_value=mock_response)
            result = await service.caption_image(self.image_data)

        self.assertIsNone(result)

    async def test_caption_image_timeout(self):
        """HTTP 超时 — 重试耗尽后异常向上传播"""
        import httpx

        from utils.media.image_caption.aliyun import AliyunImageCaptionService
        service = AliyunImageCaptionService(app_id="test_app", api_key="test_key")

        with patch("httpx.AsyncClient") as mock_client, \
             patch("asyncio.sleep", AsyncMock()):
            mock_client.return_value.__aenter__.return_value.post = AsyncMock(
                side_effect=httpx.TimeoutException("timeout")
            )
            with self.assertRaises(httpx.TimeoutException):
                await service.caption_image(self.image_data)

    async def test_caption_image_empty_output(self):
        """返回格式异常（无 output.text）"""
        from utils.media.image_caption.aliyun import AliyunImageCaptionService
        service = AliyunImageCaptionService(app_id="test_app", api_key="test_key")

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "output": {"finished": True}
        }

        with patch("httpx.AsyncClient") as mock_client:
            mock_client.return_value.__aenter__.return_value.post = AsyncMock(return_value=mock_response)
            result = await service.caption_image(self.image_data)

        self.assertIsNone(result)

    async def test_caption_image_custom_question(self):
        """自定义提问"""
        from utils.media.image_caption.aliyun import AliyunImageCaptionService
        service = AliyunImageCaptionService(app_id="test_app", api_key="test_key")

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "output": {
                "finished": True,
                "text": "自定义回答",
            }
        }

        with patch("httpx.AsyncClient") as mock_client:
            mock_client.return_value.__aenter__.return_value.post = AsyncMock(return_value=mock_response)
            result = await service.caption_image(self.image_data, question="图里有什么动物？")

        self.assertEqual(result, "自定义回答")
