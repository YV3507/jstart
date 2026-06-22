#!/usr/bin/env python3
# tests/core/test_ocr_service.py
"""
测试 OCR 服务初始化
"""
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# 确保 core.services.ocr 被加载，@patch('core.services.ocr.BaiduTokenManager') 依赖它
import core.services.ocr  # noqa: E402
from core.config_view import OCRServiceConfig


_MOCK_OCR_CFG = OCRServiceConfig(
    baidu_ocr_api_key="test_ocr_key",
    baidu_ocr_secret_key="test_ocr_secret",
    baidu_ocr_url="https://aip.baidubce.com/rest/2.0/ocr/v1/accurate_basic",
    baidu_ocr_language_type="CHN_ENG",
    baidu_ocr_detect_direction=True,
)


class TestOCRServiceTokenFailure(unittest.IsolatedAsyncioTestCase):

    @patch('core.services.ocr.BaiduTokenManager')
    async def test_token_failure_returns_error_message(self, mock_token_cls):
        mock_tm = MagicMock()
        mock_tm.get_token = AsyncMock(return_value=None)
        mock_token_cls.return_value = mock_tm

        from core.services.ocr import BaiduOCRService
        service = BaiduOCRService(api_key="k", secret_key="s", cfg=_MOCK_OCR_CFG)

        result = await service.extract_text(b"fake_image_data")
        self.assertTrue(result.startswith("[OCR错误:"))
        self.assertIn("认证失败", result)

    @patch('core.services.ocr.BaiduTokenManager')
    async def test_api_response_with_error_code(self, mock_token_cls):
        mock_tm = MagicMock()
        mock_tm.get_token = AsyncMock(return_value="fake_token")
        mock_token_cls.return_value = mock_tm

        from core.services.ocr import BaiduOCRService
        service = BaiduOCRService(api_key="k", secret_key="s", cfg=_MOCK_OCR_CFG)

        with patch('core.services.ocr.httpx.AsyncClient') as mock_client:
            mock_resp = MagicMock()
            mock_resp.json.return_value = {
                "error_code": 216201,
                "error_msg": "image format error"
            }
            mock_ctx = AsyncMock()
            mock_ctx.__aenter__.return_value.post = AsyncMock(return_value=mock_resp)
            mock_client.return_value = mock_ctx

            from utils.infra.errors import NonRetryableError
            with self.assertRaises(NonRetryableError):
                await service.extract_text(b"bad_image_data")


class TestOCRServiceSuccessfulRecognition(unittest.IsolatedAsyncioTestCase):

    @patch('core.services.ocr.BaiduTokenManager')
    async def test_successful_text_recognition(self, mock_token_cls):
        mock_tm = MagicMock()
        mock_tm.get_token = AsyncMock(return_value="fake_token")
        mock_token_cls.return_value = mock_tm

        from core.services.ocr import BaiduOCRService
        service = BaiduOCRService(api_key="k", secret_key="s", cfg=_MOCK_OCR_CFG)

        with patch('core.services.ocr.httpx.AsyncClient') as mock_client:
            mock_resp = MagicMock()
            mock_resp.json.return_value = {
                "words_result": [
                    {"words": "你好"},
                    {"words": "世界"}
                ],
                "words_result_num": 2
            }
            mock_ctx = AsyncMock()
            mock_ctx.__aenter__.return_value.post = AsyncMock(return_value=mock_resp)
            mock_client.return_value = mock_ctx

            result = await service.extract_text(b"fake_image_data")
            self.assertEqual(result, "你好\n世界")

    @patch('core.services.ocr.BaiduTokenManager')
    async def test_no_text_detected(self, mock_token_cls):
        mock_tm = MagicMock()
        mock_tm.get_token = AsyncMock(return_value="fake_token")
        mock_token_cls.return_value = mock_tm

        from core.services.ocr import BaiduOCRService
        service = BaiduOCRService(api_key="k", secret_key="s", cfg=_MOCK_OCR_CFG)

        with patch('core.services.ocr.httpx.AsyncClient') as mock_client:
            mock_resp = MagicMock()
            mock_resp.json.return_value = {
                "words_result": [],
                "words_result_num": 0
            }
            mock_ctx = AsyncMock()
            mock_ctx.__aenter__.return_value.post = AsyncMock(return_value=mock_resp)
            mock_client.return_value = mock_ctx

            result = await service.extract_text(b"blank_image")
            self.assertEqual(result, "")


class TestOCRServiceTimeout(unittest.IsolatedAsyncioTestCase):

    @patch('core.services.ocr.BaiduTokenManager')
    async def test_timeout_returns_error_message(self, mock_token_cls):
        mock_tm = MagicMock()
        mock_tm.get_token = AsyncMock(return_value="fake_token")
        mock_token_cls.return_value = mock_tm

        from core.services.ocr import BaiduOCRService
        service = BaiduOCRService(api_key="k", secret_key="s", cfg=_MOCK_OCR_CFG)

        with patch('core.services.ocr.httpx.AsyncClient') as mock_client:
            import httpx
            mock_ctx = AsyncMock()
            mock_ctx.__aenter__.return_value.post = AsyncMock(
                side_effect=httpx.TimeoutException("timeout")
            )
            mock_client.return_value = mock_ctx

            result = await service.extract_text(b"fake_image_data")
            self.assertEqual(result, "[OCR] 识别超时")


class TestMockImageCaptionService(unittest.IsolatedAsyncioTestCase):

    async def test_mock_service_returns_fixed_description(self):
        from utils.media.image_caption.mock import MockImageCaptionService
        service = MockImageCaptionService()
        result = await service.caption_image(b"fake_bytes")
        self.assertIsNotNone(result)
        assert isinstance(result, str)
        self.assertIn("图片", result)

    async def test_mock_service_works_with_empty_bytes(self):
        from utils.media.image_caption.mock import MockImageCaptionService
        service = MockImageCaptionService()
        result = await service.caption_image(b"")
        self.assertIsNotNone(result)


class TestCustomImageCaptionService(unittest.IsolatedAsyncioTestCase):

    async def test_custom_service_parses_caption_field(self):
        from utils.media.image_caption.custom import CustomImageCaptionService
        service = CustomImageCaptionService(
            api_url="https://fake.api/caption",
            api_key="test_key"
        )

        with patch('utils.media.image_caption.custom.httpx.AsyncClient') as mock_client:
            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.json.return_value = {"caption": "一只猫"}
            mock_ctx = AsyncMock()
            mock_ctx.__aenter__.return_value.post = AsyncMock(return_value=mock_resp)
            mock_client.return_value = mock_ctx

            result = await service.caption_image(b"cat_image")
            self.assertEqual(result, "一只猫")

    async def test_custom_service_parses_description_field(self):
        from utils.media.image_caption.custom import CustomImageCaptionService
        service = CustomImageCaptionService(
            api_url="https://fake.api/caption",
            api_key="test_key"
        )

        with patch('utils.media.image_caption.custom.httpx.AsyncClient') as mock_client:
            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.json.return_value = {"description": "一只狗"}
            mock_ctx = AsyncMock()
            mock_ctx.__aenter__.return_value.post = AsyncMock(return_value=mock_resp)
            mock_client.return_value = mock_ctx

            result = await service.caption_image(b"dog_image")
            self.assertEqual(result, "一只狗")

    async def test_custom_service_returns_none_on_api_error(self):
        from utils.media.image_caption.custom import CustomImageCaptionService
        service = CustomImageCaptionService(
            api_url="https://fake.api/caption",
            api_key="test_key"
        )

        with patch('utils.media.image_caption.custom.httpx.AsyncClient') as mock_client:
            mock_resp = MagicMock()
            mock_resp.status_code = 500
            mock_ctx = AsyncMock()
            mock_ctx.__aenter__.return_value.post = AsyncMock(return_value=mock_resp)
            mock_client.return_value = mock_ctx

            result = await service.caption_image(b"error_image")
            self.assertIsNone(result)

    async def test_custom_service_returns_none_on_timeout(self):
        from utils.media.image_caption.custom import CustomImageCaptionService
        import httpx
        service = CustomImageCaptionService(
            api_url="https://fake.api/caption",
            api_key="test_key"
        )

        with patch('utils.media.image_caption.custom.httpx.AsyncClient') as mock_client:
            mock_ctx = AsyncMock()
            mock_ctx.__aenter__.return_value.post = AsyncMock(
                side_effect=httpx.TimeoutException("timeout")
            )
            mock_client.return_value = mock_ctx

            result = await service.caption_image(b"timeout_image")
            self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
