# utils/network/baidu_auth.py
"""
百度 OAuth 2.0 Token 管理器 — 多服务共享 Token 生命周期。

职责：
  为百度云各 API（OCR、审核、图像描述等）提供统一的 Access Token 管理。
  采用双检锁模式 + 3600s 提前刷新窗口，最小化锁竞争和 Token 过期窗口。

设计细节详见 BaiduTokenManager 类 docstring。

关联文档：
  - 限流重试装饰器：utils/throttle/throttle.py（common_retry_with_5xx）
  - 百度错误码处理：utils/network/baidu_error_handler.py
"""

import time
import asyncio
import httpx
from utils.infra.logger import logger
from utils.throttle import common_retry_with_5xx

# 导入错误处理模块，仅用于记录Token获取失败时的日志，不侵入核心逻辑
from .baidu_error_handler import handle_error_response


class BaiduTokenManager:
    """百度API Token管理器，支持多个服务共享token

    设计：
      - 单例化设计（每个 api_key+secret_key 对应一个实例）
      - Token 有效期约 30 天（2592000s），提前 3600s 刷新
      - 双检锁模式（double-checked locking）减少锁竞争：
        1. 无锁检查 token 是否有效（快速路径）
        2. 获取锁后再次检查（避免竞态）
      - 3600s 提前刷新窗口：在 token 过期前 1 小时触发刷新，
        避免多个请求同时发现 token 过期后并发刷新

    注意：
      - 百度 OAuth 2.0 Token 无 refresh_token 机制，每次获取都是全新 token
      - 旧 token 在剩余有效期内仍然可用，因此"双检锁 + 提前刷新"设计安全
    """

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