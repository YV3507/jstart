# utils/media/image_caption/mock.py
"""
Mock 图像描述服务（测试/降级用）。

不调用任何外部 API，固定返回一条占位描述，
用于本地开发调试或图像描述服务不可用时的降级路径。
"""

import asyncio

from base.interfaces import ImageCaptionService


class MockImageCaptionService(ImageCaptionService):
    """模拟图像描述服务：固定返回占位描述，不产生网络请求。"""

    async def caption_image(self, image_data: bytes) -> str | None:
        await asyncio.sleep(0.05)
        return "这是一张图片，具体内容需要进一步分析。"
