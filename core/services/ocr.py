# core/services/ocr.py
import base64
from typing import Optional

import httpx

from core.config_view import OCRServiceConfig
from base.configurable import Configurable
from base.interfaces import OCRService
from utils.infra.logger import logger
from utils.network.baidu_auth import BaiduTokenManager
from utils.network.baidu_error_handler import handle_error_response, ErrorCategory
from utils.throttle import common_retry_with_5xx
from utils.infra.circuit_breaker import get_or_create_cb
from utils.infra.errors import CircuitBreakerOpenError

# ── 熔断器参数 ────────────────────────────────────────────────────
# 百度 OCR API 的熔断保护。连续 5 次失败（网络超时、5xx 等）在 60s
# 窗口内触发熔断，冷却 60s 后尝试半开探测。熔断期间返回降级提示，
# 不阻塞消息管线。
_CB_OCR_THRESHOLD = 5
_CB_OCR_WINDOW = 60.0
_CB_OCR_COOLDOWN = 60.0


class BaiduOCRService(Configurable, OCRService):
    _config_cls = OCRServiceConfig

    def __init__(self, api_key: Optional[str] = None, secret_key: Optional[str] = None, cfg: Optional[OCRServiceConfig] = None):
        super().__init__(cfg)
        _cfg = cfg or OCRServiceConfig.from_global()
        self.api_key = api_key or _cfg.baidu_ocr_api_key
        self.secret_key = secret_key or _cfg.baidu_ocr_secret_key
        self.token_manager = BaiduTokenManager(self.api_key, self.secret_key)

    @common_retry_with_5xx
    async def extract_text(self, image_data: bytes) -> str:
        """
        从图片数据提取文字，支持重试。
        
        返回值：
        - 成功：识别出的文字内容
        - 失败：以 "[OCR错误: ...]" 开头的错误描述
        """
        try:
            cfg = self._get_cfg()
            access_token = await self.token_manager.get_token()
            if not access_token:
                return "[OCR错误: 服务认证失败]"

            img_base64 = base64.b64encode(image_data).decode("utf-8")

            cb = await get_or_create_cb("baidu_ocr", threshold=_CB_OCR_THRESHOLD, window=_CB_OCR_WINDOW, cooldown=_CB_OCR_COOLDOWN)

            async def _do_ocr_request():
                url = f"{cfg.baidu_ocr_url}?access_token={access_token}"
                payload = {
                    "image": img_base64,
                    "language_type": cfg.baidu_ocr_language_type,
                    "detect_direction": cfg.baidu_ocr_detect_direction
                }
                headers = {'Content-Type': 'application/x-www-form-urlencoded'}
                async with httpx.AsyncClient(timeout=10.0) as client:
                    resp = await client.post(url, data=payload, headers=headers)
                    return resp.json()

            try:
                result = await cb.async_call(_do_ocr_request)
            except CircuitBreakerOpenError:
                logger.warning("百度OCR 熔断打开，跳过 OCR 识别")
                return "[OCR] 服务暂时不可用"

            # 检查是否有错误码
            if "error_code" in result:
                from utils.network.baidu_error_handler import handle_error_response, ErrorCategory
                try:
                    category, message, handled = handle_error_response(result, self.token_manager)
                    if category == ErrorCategory.INVALID_IMAGE:
                        return f"[OCR错误: {message}]"
                    elif category in (ErrorCategory.TOKEN, ErrorCategory.PERMISSION):
                        return f"[OCR错误: {message}]"
                    else:
                        return f"[OCR识别失败: {message}]"
                except Exception:
                    raise

            if "words_result" in result:
                texts = [item["words"] for item in result["words_result"]]
                return "\n".join(texts)
            else:
                return "[OCR] 未识别到文字"

        except httpx.TimeoutException:
            return "[OCR] 识别超时"
        except Exception as e:
            from utils.infra.errors import NonRetryableError
            if isinstance(e, NonRetryableError):
                raise
            logger.error(f"百度OCR 异常: {str(e)}")
            return "[OCR识别异常]"