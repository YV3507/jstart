#!/usr/bin/env python3
# tests/core/test_audit_service.py
"""
审核服务测试
"""
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# 确保 core.services.audit 被加载，@patch('core.services.audit.BaiduTokenManager') 依赖它
import core.services.audit  # noqa: E402
from core.config_view import AuditServiceConfig


_AUDIT_CFG = AuditServiceConfig(
    baidu_audit_api_key="test_key",
    baidu_audit_secret_key="test_secret",
    text_censor_url="https://aip.baidubce.com/rest/2.0/solution/v1/text_censor/v2/user_defined",
    content_blacklist=["赌博", "色情", "暴力"],
    audit_blacklist_mask="***",
    audit_suspicious_action="reject",
)


class TestAuditServiceBlacklist(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.mock_token_manager = MagicMock()
        self.mock_token_manager.get_token = AsyncMock(return_value="fake_token")

    @patch('core.services.audit.BaiduTokenManager')
    async def test_blacklist_blocks_content(self, mock_token_cls):
        mock_token_cls.return_value = self.mock_token_manager

        from core.services.audit import BaiduAuditService
        service = BaiduAuditService(api_key="k", secret_key="s", cfg=_AUDIT_CFG)

        passed, reason, detail = await service.audit_text("这里有赌博内容")
        self.assertFalse(passed)
        self.assertIn("敏感词汇", reason)
        self.assertTrue(detail.get("blacklist_matched"))

    @patch('core.services.audit.BaiduTokenManager')
    async def test_blacklist_replaces_keywords(self, mock_token_cls):
        mock_token_cls.return_value = self.mock_token_manager

        from core.services.audit import BaiduAuditService
        service = BaiduAuditService(api_key="k", secret_key="s", cfg=_AUDIT_CFG)

        passed, reason, detail = await service.audit_text("包含暴力内容")
        self.assertFalse(passed)
        replaced = detail.get("replaced_words", [])
        self.assertIn("暴力", replaced)

    @patch('core.services.audit.BaiduTokenManager')
    async def test_clean_content_passes_blacklist(self, mock_token_cls):
        mock_token_cls.return_value = self.mock_token_manager

        from core.services.audit import BaiduAuditService
        service = BaiduAuditService(api_key="k", secret_key="s", cfg=_AUDIT_CFG)

        with patch.object(service, 'token_manager') as mock_tm:
            mock_tm.get_token = AsyncMock(return_value="fake_token")
            with patch('core.services.audit.httpx.AsyncClient') as mock_client:
                mock_resp = MagicMock()
                mock_resp.json.return_value = {"conclusionType": 1, "data": []}
                mock_ctx = AsyncMock()
                mock_ctx.__aenter__.return_value.post = AsyncMock(return_value=mock_resp)
                mock_client.return_value = mock_ctx

                passed, reason, detail = await service.audit_text("这是一条正常消息")
                self.assertTrue(passed)
                self.assertEqual(reason, "")


class TestAuditServiceBaiduAPI(unittest.IsolatedAsyncioTestCase):

    @patch('core.services.audit.BaiduTokenManager')
    async def test_baidu_api_passes_clean_text(self, mock_token_cls):
        mock_tm = MagicMock()
        mock_tm.get_token = AsyncMock(return_value="fake_token")
        mock_token_cls.return_value = mock_tm

        from core.services.audit import BaiduAuditService
        service = BaiduAuditService(api_key="k", secret_key="s", cfg=_AUDIT_CFG)

        with patch('core.services.audit.httpx.AsyncClient') as mock_client:
            mock_resp = MagicMock()
            mock_resp.json.return_value = {"conclusionType": 1, "data": []}
            mock_ctx = AsyncMock()
            mock_ctx.__aenter__.return_value.post = AsyncMock(return_value=mock_resp)
            mock_client.return_value = mock_ctx

            passed, reason, detail = await service.audit_text("正常消息")
            self.assertTrue(passed)

    @patch('core.services.audit.BaiduTokenManager')
    async def test_baidu_api_rejects_unsafe_text(self, mock_token_cls):
        mock_tm = MagicMock()
        mock_tm.get_token = AsyncMock(return_value="fake_token")
        mock_token_cls.return_value = mock_tm

        from core.services.audit import BaiduAuditService
        service = BaiduAuditService(api_key="k", secret_key="s", cfg=_AUDIT_CFG)

        with patch('core.services.audit.httpx.AsyncClient') as mock_client:
            mock_resp = MagicMock()
            mock_resp.json.return_value = {
                "conclusionType": 2,
                "data": [{"msg": "政治敏感"}]
            }
            mock_ctx = AsyncMock()
            mock_ctx.__aenter__.return_value.post = AsyncMock(return_value=mock_resp)
            mock_client.return_value = mock_ctx

            passed, reason, detail = await service.audit_text("违规内容")
            self.assertFalse(passed)
            self.assertIn("政治敏感", reason)


class TestAuditServiceTokenFailure(unittest.IsolatedAsyncioTestCase):

    @patch('core.services.audit.BaiduTokenManager')
    async def test_token_failure_graceful_degradation(self, mock_token_cls):
        mock_tm = MagicMock()
        mock_tm.get_token = AsyncMock(return_value=None)
        mock_token_cls.return_value = mock_tm

        from core.services.audit import BaiduAuditService
        service = BaiduAuditService(api_key="k", secret_key="s", cfg=_AUDIT_CFG)

        passed, reason, detail = await service.audit_text("任何内容")
        self.assertTrue(passed)
        self.assertEqual(reason, "")

    @patch('core.services.audit.BaiduTokenManager')
    async def test_api_network_error_graceful_degradation(self, mock_token_cls):
        mock_tm = MagicMock()
        mock_tm.get_token = AsyncMock(return_value="fake_token")
        mock_token_cls.return_value = mock_tm

        from core.services.audit import BaiduAuditService
        service = BaiduAuditService(api_key="k", secret_key="s", cfg=_AUDIT_CFG)

        with patch('core.services.audit.httpx.AsyncClient') as mock_client:
            mock_ctx = AsyncMock()
            mock_ctx.__aenter__.return_value.post = AsyncMock(side_effect=ConnectionError("network error"))
            mock_client.return_value = mock_ctx

            passed, reason, detail = await service.audit_text("任何内容")
            self.assertTrue(passed)


if __name__ == "__main__":
    unittest.main()
