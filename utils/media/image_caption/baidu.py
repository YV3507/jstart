# utils/media/image_caption/baidu.py
import httpx

from base.interfaces import ImageCaptionService
from utils.infra.logger import logger
from utils.network.baidu_auth import BaiduTokenManager
from utils.throttle import common_retry_with_5xx


class BaiduImageCaptionService(ImageCaptionService):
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
        try:
            access_token = await self._get_access_token()
            if not access_token:
                logger.error("百度图像描述服务：获取 access_token 失败")
                return None
            request_headers = {"Content-Type": "application/x-www-form-urlencoded"}
            request_data = {
                "access_token": access_token,
                "image": image_data,
                "question": question,
            }
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                submit_resp = await client.post(
                    f"{self.request_url}?access_token={access_token}",
                    data=request_data,
                    headers=request_headers,
                )
                if submit_resp.status_code != 200:
                    logger.error(f"百度图像描述提交失败: {submit_resp.status_code} - {submit_resp.text}")
                    return None
                submit_result = submit_resp.json()
                error_code = submit_result.get("error_code", 0)
                if error_code != 0:
                    error_msg = submit_result.get("error_msg", "未知错误")
                    if error_code in (110, 111, 100):
                        return f"[ERROR:token] Token 错误 ({error_code}): {error_msg}"
                    if error_code in (4, 17, 18, 19):
                        logger.warning(f"百度图像描述配额/限流 ({error_code}): {error_msg}")
                        return None
                    if error_code == 222300:
                        return f"[ERROR:invalid_image] 图片格式/大小不合法: {error_msg}"
                    if error_code == 222301:
                        return f"[ERROR:permission] 接口权限不足: {error_msg}"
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
                        return None
                    result_data = result_resp.json()
                    ret_code = result_data.get("result", {}).get("ret_code", -1)
                    if ret_code == 1:
                        description = result_data.get("result", {}).get("description", "")
                        if description:
                            return description.strip()
                        continue
                    elif ret_code == 0:
                        description = result_data.get("result", {}).get("description", "")
                        if description:
                            return description.strip()
                        return None
                    elif ret_code == 3:
                        logger.warning(f"百度图像描述任务失败: {result_data}")
                        return None
                    else:
                        await asyncio.sleep(1)
                logger.error("百度图像描述轮询超时")
                return None
        except httpx.TimeoutException:
            logger.error("百度图像描述 API 超时")
            return None
        except Exception as e:
            from utils.infra.errors import NonRetryableError
            if isinstance(e, NonRetryableError):
                raise
            logger.error(f"百度图像描述调用异常: {e}", exc_info=True)
            return None
