#!/usr/bin/env python3
# tests/utils/media/image_caption/test_baidu.py
"""
百度图像描述服务测试 — 完全 mock httpx 和 token 管理器，不依赖网络
"""

import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestBaiduImageCaptionService(unittest.IsolatedAsyncioTestCase):
    """测试 BaiduImageCaptionService 的各种场景"""

    def setUp(self):
        self.image_data = b"fake_image_bytes_456"

    async def _make_service(self):
        from utils.media.image_caption.baidu import BaiduImageCaptionService
        svc = BaiduImageCaptionService(api_key="test_key", secret_key="test_secret", timeout=5, poll_interval=0.05)
        svc.token_manager = MagicMock()
        svc.token_manager.get_token = AsyncMock(return_value="fake_token_abc")
        return svc

    async def test_caption_image_success(self):
        """正常提交流程：提交 → 轮询 → 返回描述"""
        service = await self._make_service()

        submit_response = MagicMock()
        submit_response.status_code = 200
        submit_response.json.return_value = {"error_code": 0, "result": {"task_id": "task_001"}}

        poll_response = MagicMock()
        poll_response.status_code = 200
        poll_response.json.return_value = {
            "result": {"ret_code": 1, "description": "图片中有一只橘色的猫"}
        }

        with patch("httpx.AsyncClient") as mock_client:
            client_instance = MagicMock()
            client_instance.__aenter__.return_value = client_instance
            client_instance.post = AsyncMock(side_effect=[submit_response, poll_response])
            mock_client.return_value = client_instance

            result = await service.caption_image(self.image_data)

        self.assertEqual(result, "图片中有一只橘色的猫")

    async def test_caption_image_submit_fails(self):
        """提交阶段 HTTP 错误"""
        service = await self._make_service()

        submit_response = MagicMock()
        submit_response.status_code = 500
        submit_response.text = "Server Error"

        with patch("httpx.AsyncClient") as mock_client:
            client_instance = MagicMock()
            client_instance.__aenter__.return_value = client_instance
            client_instance.post = AsyncMock(return_value=submit_response)
            mock_client.return_value = client_instance

            result = await service.caption_image(self.image_data)

        self.assertIsNone(result)

    async def test_caption_image_token_error_code(self):
        """提交返回 token 错误码，返回 [ERROR:token]"""
        service = await self._make_service()

        submit_response = MagicMock()
        submit_response.status_code = 200
        submit_response.json.return_value = {"error_code": 110, "error_msg": "invalid token"}

        with patch("httpx.AsyncClient") as mock_client:
            client_instance = MagicMock()
            client_instance.__aenter__.return_value = client_instance
            client_instance.post = AsyncMock(return_value=submit_response)
            mock_client.return_value = client_instance

            result = await service.caption_image(self.image_data)

        self.assertIsNotNone(result)
        assert result is not None  # 类型收窄，为后续 assertIn 提供 str 保证
        self.assertIn("ERROR:token", result)

    async def test_caption_image_no_task_id(self):
        """提交成功但无 task_id"""
        service = await self._make_service()

        submit_response = MagicMock()
        submit_response.status_code = 200
        submit_response.json.return_value = {"error_code": 0, "result": {}}

        with patch("httpx.AsyncClient") as mock_client:
            client_instance = MagicMock()
            client_instance.__aenter__.return_value = client_instance
            client_instance.post = AsyncMock(return_value=submit_response)
            mock_client.return_value = client_instance

            result = await service.caption_image(self.image_data)

        self.assertIsNone(result)

    async def test_caption_image_ret_code_0(self):
        """轮询返回 ret_code=0（已完成但无描述）"""
        service = await self._make_service()

        submit_response = MagicMock()
        submit_response.status_code = 200
        submit_response.json.return_value = {"error_code": 0, "result": {"task_id": "task_002"}}

        poll_response = MagicMock()
        poll_response.status_code = 200
        poll_response.json.return_value = {"result": {"ret_code": 0, "description": ""}}

        with patch("httpx.AsyncClient") as mock_client:
            client_instance = MagicMock()
            client_instance.__aenter__.return_value = client_instance
            client_instance.post = AsyncMock(side_effect=[submit_response, poll_response])
            mock_client.return_value = client_instance

            result = await service.caption_image(self.image_data)

        self.assertIsNone(result)

    async def test_caption_image_ret_code_3(self):
        """轮询返回 ret_code=3（任务失败）"""
        service = await self._make_service()

        submit_response = MagicMock()
        submit_response.status_code = 200
        submit_response.json.return_value = {"error_code": 0, "result": {"task_id": "task_003"}}

        poll_response = MagicMock()
        poll_response.status_code = 200
        poll_response.json.return_value = {"result": {"ret_code": 3}}

        with patch("httpx.AsyncClient") as mock_client:
            client_instance = MagicMock()
            client_instance.__aenter__.return_value = client_instance
            client_instance.post = AsyncMock(side_effect=[submit_response, poll_response])
            mock_client.return_value = client_instance

            result = await service.caption_image(self.image_data)

        self.assertIsNone(result)

    async def test_caption_image_ret_code_1_with_description(self):
        """ret_code=1 且 description 有值（处理中但已有结果）"""
        service = await self._make_service()

        submit_response = MagicMock()
        submit_response.status_code = 200
        submit_response.json.return_value = {"error_code": 0, "result": {"task_id": "task_004"}}

        poll_response = MagicMock()
        poll_response.status_code = 200
        poll_response.json.return_value = {"result": {"ret_code": 1, "description": "正在分析中"}}

        with patch("httpx.AsyncClient") as mock_client:
            client_instance = MagicMock()
            client_instance.__aenter__.return_value = client_instance
            client_instance.post = AsyncMock(side_effect=[submit_response, poll_response])
            mock_client.return_value = client_instance

            result = await service.caption_image(self.image_data)

        self.assertEqual(result, "正在分析中")

    async def test_caption_image_timeout(self):
        """轮询超时"""
        service = await self._make_service()
        service.timeout = 0.1
        service.poll_interval = 0.2

        submit_response = MagicMock()
        submit_response.status_code = 200
        submit_response.json.return_value = {"error_code": 0, "result": {"task_id": "task_005"}}

        # 轮询始终返回 ret_code=-1（处理中），导致超时
        poll_response = MagicMock()
        poll_response.status_code = 200
        poll_response.json.return_value = {"result": {"ret_code": -1}}

        with patch("httpx.AsyncClient") as mock_client, \
             patch("asyncio.sleep", AsyncMock()):
            client_instance = MagicMock()
            client_instance.__aenter__.return_value = client_instance
            client_instance.post = AsyncMock(side_effect=[submit_response, poll_response, poll_response])
            mock_client.return_value = client_instance

            result = await service.caption_image(self.image_data)

        self.assertIsNone(result)
