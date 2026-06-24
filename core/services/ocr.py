# core/services/ocr.py
"""
百度云 OCR 服务实现 — BaiduOCRService。

职责：
  封装百度云通用文字识别 API，从图片中提取文字内容。
  是消息管线中图像处理步骤的核心依赖之一。

核心能力：
  1. extract_text() — 对图片进行 OCR 识别，返回提取的文字
  2. 熔断保护 — 连续 5 次失败触发熔断，冷却 60s 后探测恢复
  3. 自动重试 — 5xx 错误自动重试（由 common_retry_with_5xx 装饰器提供）
  4. 认证管理 — 通过 BaiduTokenManager 自动管理 access_token

设计原则：
  - 降级不阻塞：熔断期间返回降级提示，不阻塞消息管线
  - 配置驱动：所有参数（API Key / URL / 语言类型）来自 OCRServiceConfig
  - 错误分类：通过 baidu_error_handler 对错误码分类，
    Token 过期自动刷新，权限/图片格式错误标记为不可重试

关联文档：
  - OCR 服务接口：base/interfaces.py
  - 配置注入：base/configurable.py
  - 百度认证：utils/network/baidu_auth.py
  - 错误处理：utils/network/baidu_error_handler.py
  - 熔断器：utils/infra/circuit_breaker.py
"""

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
from utils.infra.circuit_breaker import get_or_create_cb, BAIDU_CB_NAME
from utils.infra.errors import CircuitBreakerOpenError

# ── 熔断器参数 ────────────────────────────────────────────────────
# 百度 OCR API 使用共享的 "baidu" 熔断器（与 BaiduAuditService、
# BaiduImageCaptionService 共享同一熔断器），一个端点连续失败时
# 自动阻断所有百度 API 调用，减少无效重试和配额消耗。
# 阈值 5 次 / 窗口 60s / 冷却 60s。
_CB_BAIDU_THRESHOLD = 5
_CB_BAIDU_WINDOW = 60.0
_CB_BAIDU_COOLDOWN = 60.0


class BaiduOCRService(Configurable, OCRService):
    """
    百度云 OCR 服务实现。

    通过百度通用文字识别 API 从图片中提取文字，支持中英文混合识别。
    继承 Configurable 混入类以获取统一的 _get_cfg() 配置注入能力，
    实现 OCRService Protocol 接口。

    使用方式：
        service = BaiduOCRService(api_key="xxx", secret_key="xxx")
        text = await service.extract_text(image_bytes)

    Attributes:
        api_key: 百度云 API Key
        secret_key: 百度云 Secret Key
        token_manager: 百度 access_token 管理器
    """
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
        从图片数据提取文字，支持自动重试。

        处理流程：
          1. 获取百度 access_token（自动管理缓存和刷新）
          2. 检查熔断器状态（熔断中直接降级）
          3. 调用百度 OCR API 识别图片文字
          4. 错误分类处理：Token 过期、图片无效、权限错误等

        Args:
            image_data: 图片二进制数据（支持 JPEG/PNG/BMP，base64 编码前
                        大小不超过 4M）

        Returns:
            识别出的文字内容，多行文本以换行符分隔；
            失败时返回以 "[OCR错误: ...]" 或 "[OCR] ..." 开头的错误描述，
            不抛出异常（异常由熔断器和装饰器消化）

        Raises:
            NonRetryableError: 百度返回不可重试错误码时抛出
            （Token 过期、权限不足、图片格式错误等）
        """
        try:
            cfg = self._get_cfg()
            access_token = await self.token_manager.get_token()
            if not access_token:
                return "[OCR错误: 服务认证失败]"

            img_base64 = base64.b64encode(image_data).decode("utf-8")

            cb = await get_or_create_cb(BAIDU_CB_NAME, threshold=_CB_BAIDU_THRESHOLD, window=_CB_BAIDU_WINDOW, cooldown=_CB_BAIDU_COOLDOWN)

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