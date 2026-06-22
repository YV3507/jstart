# utils/media/image_caption/custom.py

import base64

import httpx

from base.interfaces import ImageCaptionService
from utils.infra.logger import logger


class CustomImageCaptionService(ImageCaptionService):
    def __init__(self, api_url: str, api_key: str, model: str = "general", timeout: int = 10):
        self.api_url = api_url
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    async def caption_image(self, image_data: bytes) -> str | None:
        try:
            img_base64 = base64.b64encode(image_data).decode("utf-8")
            payload = {"image": img_base64, "model": self.model}
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json"
            }
            async with httpx.AsyncClient(timeout=self.timeout) as client:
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
