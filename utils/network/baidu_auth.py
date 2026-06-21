# utils/network/baidu_auth.py
import time
import asyncio
import httpx
from utils.infra.logger import logger
from utils.throttle import common_retry_with_5xx

# 导入错误处理模块，仅用于记录Token获取失败时的日志，不侵入核心逻辑
from .baidu_error_handler import handle_error_response


class BaiduTokenManager:
    """百度API Token管理器，支持多个服务共享token"""

    def __init__(self, api_key: str, secret_key: str):
        self.api_key = api_key
        self.secret_key = secret_key
        self._token = None
        self._expire_time = 0
        self._lock = asyncio.Lock()

    @common_retry_with_5xx
    async def get_token(self) -> str | None:
        # 如果 token 有效，直接返回
        if self._token and time.time() < self._expire_time - 3600:
            return self._token

        async with self._lock:
            # 双重检查
            if self._token and time.time() < self._expire_time - 3600:
                return self._token

            try:
                auth_url = (
                    f"https://aip.baidubce.com/oauth/2.0/token"
                    f"?grant_type=client_credentials"
                    f"&client_id={self.api_key}"
                    f"&client_secret={self.secret_key}"
                )
                async with httpx.AsyncClient(timeout=5) as client:
                    resp = await client.get(auth_url)
                    result = resp.json()

                if "access_token" in result:
                    self._token = result["access_token"]
                    self._expire_time = time.time() + result.get("expires_in", 2592000)
                    return self._token
                else:
                    # 使用错误处理模块记录详细日志，但不执行额外动作
                    handle_error_response(result)
                    logger.error(f"百度获取token失败: {result}")
                    return None
            except Exception as e:
                logger.error(f"百度获取token异常: {e}")
                return None