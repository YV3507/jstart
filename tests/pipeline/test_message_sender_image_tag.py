# tests/pipeline/test_message_sender_gen_tag.py
"""gen 标签（AI 生成图片）在 MessageSender 段解析链中的测试。"""

import unittest
from pathlib import Path
from unittest.mock import patch

from pipeline import message_sender as sender_mod
from pipeline.message_sender import MessageSender


class _FakeAdapter:
    """最小适配器：本文件只测段解析，不实际发送。"""


class TestGeneratedImageTag(unittest.IsolatedAsyncioTestCase):
    def _sender(self) -> MessageSender:
        return MessageSender.from_base(
            target_id="qqbot:u:openid",
            is_group=False,
            nickname="小叽",
            bot_adapter=_FakeAdapter(),
            message_id="MSG_1",
        )

    async def test_gen_tag_resolves_to_image_segment(self):
        image_path = Path("data/generated_images/abcdef123456.png")
        with patch.object(sender_mod, "get_generated_image_path", return_value=image_path):
            resolved, meme_paths = await self._sender().prepare_segments(
                "看图[图片:abcdef123456]"
            )

        self.assertEqual(meme_paths, [])
        self.assertEqual([seg["type"] for seg in resolved], ["text", "image"])
        image = resolved[1]
        self.assertTrue(Path(image["host_path"]).is_absolute())
        self.assertEqual(image["host_path"], str(image_path.absolute()))

    async def test_unknown_gen_id_is_skipped_silently(self):
        with patch.object(sender_mod, "get_generated_image_path", return_value=None):
            resolved, _ = await self._sender().prepare_segments(
                "看图[图片:deadbeef0000]"
            )

        self.assertEqual([seg["type"] for seg in resolved], ["text"])
        self.assertNotIn("图片:", str(resolved))
