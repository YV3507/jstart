#!/usr/bin/env python3
# tests/handlers/test_handlers_collector.py
"""
测试 handlers/collector.py 的表情包自动收集逻辑。

模块级 nonebot 装饰器已被移除，可以直接 import 纯函数进行测试。
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from base.events import MessageEvent
from base.message import IncomingMessage, IncomingSegment


class TestHandleCollectMeme(unittest.IsolatedAsyncioTestCase):
    """测试 handle_collect_meme 核心逻辑。"""

    def setUp(self):
        self.adapter = AsyncMock()
        self.send_func = AsyncMock()
        self.finish_func = AsyncMock()

    def _make_event(self, is_group=True, segments=None):
        """创建测试用 MessageEvent。"""
        return MessageEvent(
            message_id=1,
            user_id="12345",
            self_id="99999",
            is_group=is_group,
            group_id="88888" if is_group else None,
            message=IncomingMessage(segments=segments or []),
            raw_text="",
        )

    async def test_private_message_skipped(self):
        """非群聊消息跳过收集。"""
        event = self._make_event(is_group=False)
        from handlers.collector import handle_collect_meme
        await handle_collect_meme(event, self.adapter, self.send_func, self.finish_func)
        # 无异常即通过

    async def test_collection_disabled_skips(self):
        """自动收集关闭时跳过。"""
        event = self._make_event()
        with patch("core.config_view.HandlerConfig") as mock_cfg:
            mock_cfg.from_global.return_value.enable_auto_collect_meme = False
            from handlers.collector import handle_collect_meme
            await handle_collect_meme(event, self.adapter, self.send_func, self.finish_func)

    async def test_no_service_skips(self):
        """无 meme service 时跳过。"""
        event = self._make_event()
        with patch("core.config_view.HandlerConfig") as mock_cfg:
            mock_cfg.from_global.return_value.enable_auto_collect_meme = True
            with patch("handlers.collector._get_meme_service", return_value=None):
                from handlers.collector import handle_collect_meme
                await handle_collect_meme(event, self.adapter, self.send_func, self.finish_func)

    async def test_collects_image(self):
        """收集图片消息。"""
        seg = IncomingSegment(type="image", data={"url": "http://example.com/img.jpg"})
        event = self._make_event(segments=[seg])

        mock_service = AsyncMock()
        mock_service.add_meme_from_url = AsyncMock(return_value=42)

        with patch("core.config_view.HandlerConfig") as mock_cfg:
            mock_cfg.from_global.return_value.enable_auto_collect_meme = True
            with patch("handlers.collector._get_meme_service", return_value=mock_service):
                from handlers.collector import handle_collect_meme
                await handle_collect_meme(event, self.adapter, self.send_func, self.finish_func)

        mock_service.add_meme_from_url.assert_awaited_once_with(
            url="http://example.com/img.jpg",
            source="group",
            group_id="qq:g:88888",
            user_id="qq:u:12345",
            tags=[],
        )

    async def test_skips_non_image(self):
        """非图片消息跳过。"""
        seg = IncomingSegment(type="text", data={"text": "hello"})
        event = self._make_event(segments=[seg])

        mock_service = AsyncMock()

        with patch("core.config_view.HandlerConfig") as mock_cfg:
            mock_cfg.from_global.return_value.enable_auto_collect_meme = True
            with patch("handlers.collector._get_meme_service", return_value=mock_service):
                from handlers.collector import handle_collect_meme
                await handle_collect_meme(event, self.adapter, self.send_func, self.finish_func)

        mock_service.add_meme_from_url.assert_not_called()

    async def test_image_without_url_skipped(self):
        """图片无 URL 时跳过。"""
        seg = IncomingSegment(type="image", data={})
        event = self._make_event(segments=[seg])

        mock_service = AsyncMock()

        with patch("core.config_view.HandlerConfig") as mock_cfg:
            mock_cfg.from_global.return_value.enable_auto_collect_meme = True
            with patch("handlers.collector._get_meme_service", return_value=mock_service):
                from handlers.collector import handle_collect_meme
                await handle_collect_meme(event, self.adapter, self.send_func, self.finish_func)

        mock_service.add_meme_from_url.assert_not_called()

    async def test_duplicate_image_handled(self):
        """重复图片不应抛出异常。"""
        seg = IncomingSegment(type="image", data={"url": "http://example.com/img.jpg"})
        event = self._make_event(segments=[seg])

        mock_service = AsyncMock()
        mock_service.add_meme_from_url = AsyncMock(return_value=-1)

        with patch("core.config_view.HandlerConfig") as mock_cfg:
            mock_cfg.from_global.return_value.enable_auto_collect_meme = True
            with patch("handlers.collector._get_meme_service", return_value=mock_service):
                from handlers.collector import handle_collect_meme
                await handle_collect_meme(event, self.adapter, self.send_func, self.finish_func)
        # 不应抛出异常

    async def test_multiple_images_all_collected(self):
        """多张图片全部收集。"""
        seg1 = IncomingSegment(type="image", data={"url": "http://example.com/1.jpg"})
        seg2 = IncomingSegment(type="image", data={"url": "http://example.com/2.jpg"})
        event = self._make_event(segments=[seg1, seg2])

        mock_service = AsyncMock()
        mock_service.add_meme_from_url = AsyncMock(return_value=1)

        with patch("core.config_view.HandlerConfig") as mock_cfg:
            mock_cfg.from_global.return_value.enable_auto_collect_meme = True
            with patch("handlers.collector._get_meme_service", return_value=mock_service):
                from handlers.collector import handle_collect_meme
                await handle_collect_meme(event, self.adapter, self.send_func, self.finish_func)

        self.assertEqual(mock_service.add_meme_from_url.call_count, 2)


if __name__ == "__main__":
    unittest.main()
