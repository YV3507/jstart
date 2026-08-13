# utils/media/image_caption/baidu.py
"""
百度图像描述服务（百度图像理解 API）。

职责：
  作为 ImageCaptionService 接口的百度实现，通过百度图像理解 API
  对图片进行描述（异步任务轮询模式）。

使用方式：
  由 core/services/image_caption.py 的 ImageCaptionFactory 根据
  IMAGE_CAPTION_PROVIDER=baidu 自动创建。一般模块不应直接实例化。

依赖：
  - 百度云图像理解 API（需 API Key + Secret Key）
  - 熔断器保护：与百度共享网络出口，熔断由 BaiduTokenManager 统一管理

架构位置：
  base/interfaces.py ← ImageCaptionService（协议抽象）
    └── utils/media/image_caption/baidu.py ← BaiduImageCaptionService（实现）
    └── utils/media/image_caption/aliyun.py ← AliyunImageCaptionService（实现）
    └── utils/media/image_caption/custom.py ← CustomImageCaptionService（实现）
    └── utils/media/image_caption/mock.py   ← MockImageCaptionService（测试用）
"""

import base64

import httpx

from base.interfaces import ImageCaptionService
from utils.infra.circuit_breaker import BAIDU_CB_NAME, get_or_create_cb
from utils.infra.errors import CircuitBreakerOpenError
from utils.infra.logger import logger
from utils.network.baidu_auth import BaiduTokenManager
from utils.network.baidu_error_handler import ErrorCategory, classify_error
from utils.network.http_client import build_async_client
from utils.throttle import common_retry_with_5xx


class BaiduImageCaptionService(ImageCaptionService):
    """百度图像理解 API 图像描述服务（异步任务提交 + 轮询结果模式）。"""

    def __init__(self, api_key: str, secret_key: str, timeout: float = 15, poll_interval: float = 0.5):
        self.api_key = api_key
        self.secret_key = secret_key
        self.timeout = timeout
        self.poll_interval = poll_interval
        self.token_manager = BaiduTokenManager(api_key, secret_key)
        self.request_url = "https://aip.baidubce.com/rest/2.0/image-classify/v1/image-understanding/request"
        self.result_url = "https://aip.baidubce.com/rest/2.0/image-classify/v1/image-understanding/get-result"
        logger.info("百度图像描述服务已初始化")

    async def _get_access_token(self) -> str | None:
        return await self.token_manager.get_token()

    @common_retry_with_5xx
    async def caption_image(self, image_data: bytes, question: str = "这张图片里有什么？请用中文描述") -> str | None:
        """生成图片描述（提交任务后轮询结果），失败时返回 None。"""
        try:
            access_token = await self._get_access_token()
            if not access_token:
                logger.error("百度图像描述服务：获取 access_token 失败")
                return None

            # 使用共享的 "baidu" 熔断器，与 OCR / 审核共享
            cb = await get_or_create_cb(BAIDU_CB_NAME, threshold=5, window=60.0, cooldown=60.0)

            async def _do_caption():
                request_headers = {"Content-Type": "application/x-www-form-urlencoded"}
                img_base64 = base64.b64encode(image_data).decode("utf-8")
                request_data = {
                    "access_token": access_token,
                    "image": img_base64,
                    "question": question,
                }
                async with build_async_client(timeout=self.timeout) as client:
                    submit_resp = await client.post(
                        f"{self.request_url}?access_token={access_token}",
                        data=request_data,
                        headers=request_headers,
                    )
                    if submit_resp.status_code != 200:
                        logger.error(f"百度图像描述提交失败: {submit_resp.status_code} - {submit_resp.text}")
                        # 5xx 抛 HTTPStatusError 交由 common_retry_with_5xx 重试；4xx 等终态错误降级返回 None
                        if 500 <= submit_resp.status_code < 600:
                            submit_resp.raise_for_status()
                        return None
                    submit_result = submit_resp.json()
                    error_code = submit_result.get("error_code", 0)
                    if error_code != 0:
                        error_msg = submit_result.get("error_msg", "未知错误")
                        category, message = classify_error(error_code, error_msg)
                        # 百度图像理解 API 专属错误码（未收录在公共分类中）
                        if str(error_code) in ("222300", "222301"):
                            return f"[ERROR:invalid_image] 图片格式/大小不合法: {error_msg}" \
                                if str(error_code) == "222300" \
                                else f"[ERROR:permission] 接口权限不足: {error_msg}"
                        if category == ErrorCategory.TOKEN:
                            return f"[ERROR:token] Token 错误 ({error_code}): {message}"
                        if category == ErrorCategory.RATE_LIMIT:
                            logger.warning(f"百度图像描述配额/限流 ({error_code}): {error_msg}")
                            return None
                        if category == ErrorCategory.INVALID_IMAGE:
                            return f"[ERROR:invalid_image] 图片格式/大小不合法: {message}"
                        logger.warning(f"百度图像描述提交异常 ({error_code}): {error_msg}")
                        return None
                    task_id = submit_result.get("result", {}).get("task_id")
                    if not task_id:
                        logger.error(f"百度图像描述提交结果无 task_id: {submit_result}")
                        return None
                    import asyncio
                    import time
                    start_time = time.time()
                    while time.time() - start_time < self.timeout:
                        await asyncio.sleep(self.poll_interval)
                        result_resp = await client.post(
                            f"{self.result_url}?access_token={access_token}",
                            data={"access_token": access_token, "task_id": task_id},
                            headers=request_headers,
                        )
                        if result_resp.status_code != 200:
                            logger.error(f"百度图像描述轮询失败: {result_resp.status_code}")
                            # 5xx 抛 HTTPStatusError 交由 common_retry_with_5xx 重试；4xx 等终态错误降级返回 None
                            if 500 <= result_resp.status_code < 600:
                                result_resp.raise_for_status()
                            return None
                        result_data = result_resp.json()
                        ret_code = result_data.get("result", {}).get("ret_code", -1)
                        if ret_code == 1:
                            description = result_data.get("result", {}).get("description", "")
                            if description:
                                return description.strip()
                            continue
                        if ret_code == 0:
                            description = result_data.get("result", {}).get("description", "")
                            if description:
                                return description.strip()
                            return None
                        if ret_code == 3:
                            logger.warning(f"百度图像描述任务失败: {result_data}")
                            return None
                        await asyncio.sleep(1)
                    logger.error("百度图像描述轮询超时")
                    return None

            try:
                return await cb.async_call(_do_caption)
            except CircuitBreakerOpenError:
                logger.warning("百度图像描述 熔断打开，跳过图片描述")
                return None

        except httpx.TimeoutException:
            # 超时属于可重试错误，重抛以触发 common_retry_with_5xx
            logger.error("百度图像描述 API 超时")
            raise
        except httpx.HTTPStatusError:
            # 5xx 由重试装饰器处理；重试耗尽后最终抛出
            raise
        except Exception as e:
            from utils.infra.errors import NonRetryableError
            if isinstance(e, NonRetryableError):
                raise
            logger.error(f"百度图像描述调用异常: {e}", exc_info=True)
            return None
