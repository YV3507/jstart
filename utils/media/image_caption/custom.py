# utils/media/image_caption/custom.py
"""
自定义图像描述服务（通用 HTTP API 适配）。

职责：
  作为 ImageCaptionService 接口的自定义实现，对接任意支持
  base64 图片输入 + 文本描述输出的 HTTP API。

使用方式：
  由 core/services/image_caption.py 的 ImageCaptionFactory 根据
  IMAGE_CAPTION_PROVIDER=custom 自动创建，需配置 CUSTOM_IMAGE_CAPTION_URL。

适用场景：
  - 自建图像描述服务（如 VLM 本地部署）
  - 非百度/阿里云的其他商业 API

架构位置：
  同 baidu.py，通过统一接口 ImageCaptionService 被服务层消费。
"""

import base64

import httpx

from base.interfaces import ImageCaptionService
from utils.infra.logger import logger
from utils.network.http_client import build_async_client


class CustomImageCaptionService(ImageCaptionService):
    """通用 HTTP API 图像描述服务（base64 图片输入 + 文本描述输出）。"""

    def __init__(self, api_url: str, api_key: str, model: str = "general", timeout: int = 10):
        self.api_url = api_url
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    async def caption_image(self, image_data: bytes) -> str | None:
        """调用自定义 API 生成图片描述，失败时返回 None。"""
        try:
            img_base64 = base64.b64encode(image_data).decode("utf-8")
            payload = {"image": img_base64, "model": self.model}
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json"
            }
            async with build_async_client(timeout=self.timeout) as client:
                resp = await client.post(self.api_url, json=payload, headers=headers)
                if resp.status_code == 200:
                    result = resp.json()
                    caption = result.get("caption") or result.get("description") or result.get("text")
                    if caption:
                        return caption.strip()
                    logger.warning(f"自定义图像描述 API 返回空内容: {result}")
                    return None
                logger.error(f"自定义图像描述 API 错误: {resp.status_code} - {resp.text}")
                return None
        except httpx.TimeoutException:
            logger.error("自定义图像描述 API 超时")
            return None
        except Exception as e:
            logger.error(f"自定义图像描述调用异常: {e}")
            return None
