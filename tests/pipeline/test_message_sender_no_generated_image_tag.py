"""回归：回复文本不再识别 AI 生图标签（生图走 generate_image 直接发送）。"""

import unittest

from pipeline.message_sender import MessageSender


class _FakeAdapter:
    """最小适配器：本文件只测段解析，不实际发送。"""


class TestNoGeneratedImageTag(unittest.IsolatedAsyncioTestCase):
    def _sender(self) -> MessageSender:
        return MessageSender.from_base(
            target_id="qqbot:u:openid",
            is_group=False,
            nickname="小叽",
            bot_adapter=_FakeAdapter(),
            message_id="MSG_1",
        )

    async def test_generated_image_tag_stays_plain_text(self):
        resolved, meme_paths = await self._sender().prepare_segments(
            "看图[图片:abcdef123456]"
        )

        self.assertEqual(meme_paths, [])
        self.assertEqual([seg["type"] for seg in resolved], ["text"])
        self.assertIn("[图片:abcdef123456]", resolved[0]["content"])
