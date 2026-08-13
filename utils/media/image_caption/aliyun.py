# utils/media/image_caption/aliyun.py
"""
阿里云百炼图像描述服务（DashScope 多模态生成 API）。

职责：
  作为 ImageCaptionService 接口的阿里云实现，通过 DashScope 多模态
  生成 API 对图片进行描述。

使用方式：
  由 core/services/image_caption.py 的 ImageCaptionFactory 根据
  IMAGE_CAPTION_PROVIDER=aliyun 自动创建。一般模块不应直接实例化。

依赖：
  - 阿里云百炼 DashScope API（需 App ID + API Key）
  - 熔断器：使用 dashscope_cb，配置见 utils/infra/circuit_breaker.py

架构位置：
  同 baidu.py，通过统一接口 ImageCaptionService 被服务层消费。
"""

import base64

import httpx

from base.interfaces import ImageCaptionService
from utils.infra.logger import logger
from utils.network.http_client import build_async_client
from utils.throttle import common_retry_with_5xx


class AliyunImageCaptionService(ImageCaptionService):
    """阿里云百炼图像描述服务（DashScope 多模态生成 API）。"""

    def __init__(self, app_id: str, api_key: str, timeout: int = 15):
        self.app_id = app_id
        self.api_key = api_key
        self.timeout = timeout
        self.api_url = "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"
        logger.info(f"阿里云图像描述服务已初始化，App ID: {app_id}")

    @common_retry_with_5xx
    async def caption_image(self, image_data: bytes, question: str = "请用简洁的中文描述这张图片的内容") -> str | None:
        """生成图片描述，失败时返回 None（5xx/超时由重试装饰器处理）。"""
        try:
            img_base64 = base64.b64encode(image_data).decode("utf-8")
            payload = {
                "model": "multimodal-dialog",
                "input": {"directive": "Request", "app_id": self.app_id, "text": ""},
                "parameters": {
                    "images": [{"type": "base64", "value": img_base64}],
                    "client_info": {"user_id": "jstart", "device": {"uuid": "jstart_default"}},
                    "biz_params": {
                        "commands": [{"name": "agent_command", "exec_params": {"app_id": "visual_qa", "intent": "open_visual_qa"}}]
                    },
                },
            }
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            }
            async with build_async_client(timeout=self.timeout) as client:
                resp = await client.post(self.api_url, json=payload, headers=headers)
                if resp.status_code != 200:
                    logger.error(f"阿里云图像描述 API 错误: {resp.status_code} - {resp.text}")
                    # 5xx 抛 HTTPStatusError 交由 common_retry_with_5xx 重试；
                    # 4xx 等终态错误保持降级返回 None
                    if 500 <= resp.status_code < 600:
                        resp.raise_for_status()
                    return None
                result = resp.json()
                output = result.get("output", {})
                if output.get("finished"):
                    description = output.get("text", "").strip()
                    if description:
                        return description
                if "text" in output:
                    return output["text"].strip()
                logger.warning(f"阿里云图像描述返回格式异常: {result}")
                return None
        except httpx.TimeoutException:
            # 超时属于可重试错误，重抛以触发 common_retry_with_5xx
            logger.error("阿里云图像描述 API 超时")
            raise
        except httpx.HTTPStatusError:
            # 5xx 由重试装饰器处理；重试耗尽后最终抛出
            raise
        except Exception as e:
            logger.error(f"阿里云图像描述调用异常: {e}")
            return None
