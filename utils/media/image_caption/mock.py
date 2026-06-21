# utils/media/image_caption/mock.py
import asyncio

from base.interfaces import ImageCaptionService


class MockImageCaptionService(ImageCaptionService):
    async def caption_image(self, image_data: bytes) -> str | None:
        await asyncio.sleep(0.05)
        return "这是一张图片，具体内容需要进一步分析。"
