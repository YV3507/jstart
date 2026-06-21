# core/services/audit.py
from typing import Optional

import httpx

from core.config_view import AuditServiceConfig
from base.configurable import Configurable
from base.interfaces import AuditService
from utils.infra.logger import logger
from utils.network.baidu_auth import BaiduTokenManager
from utils.network.baidu_error_handler import handle_error_response, ErrorCategory
from utils.throttle import common_retry_with_5xx
from utils.infra.circuit_breaker import get_or_create_cb
from utils.infra.errors import CircuitBreakerOpenError

# ── 熔断器参数 ────────────────────────────────────────────────────
# 百度内容审核 API 的熔断保护。阈值故意设得宽松（连续 5 次），因为
# 审核服务熔断时直接放行消息（不阻塞对话），误触发熔断的安全损失大
# 于短暂等待恢复的代价。冷却 60s 后尝试半开探测。
_CB_AUDIT_THRESHOLD = 5
_CB_AUDIT_WINDOW = 60.0
_CB_AUDIT_COOLDOWN = 60.0


class BaiduAuditService(Configurable, AuditService):
    _config_cls = AuditServiceConfig

    def __init__(self, api_key: Optional[str] = None, secret_key: Optional[str] = None, cfg: Optional[AuditServiceConfig] = None):
        super().__init__(cfg)
        _cfg = cfg or AuditServiceConfig.from_global()
        self.api_key = api_key or _cfg.baidu_audit_api_key
        self.secret_key = secret_key or _cfg.baidu_audit_secret_key
        self.token_manager = BaiduTokenManager(self.api_key, self.secret_key)

    @common_retry_with_5xx
    async def audit_text(self, text: str, audit_type: str = "input") -> tuple[bool, str, dict]:
        """
        审核文本，返回 (是否通过, 原因, 详情)，支持重试。
        """
        cfg = self._get_cfg()
        original = text
        replaced_words = []
        
        for word in cfg.content_blacklist:
            if word in text:
                replaced_words.append(word)
                text = text.replace(word, cfg.audit_blacklist_mask)
        if original != text:
            logger.warning(f"审核 {audit_type}: 检测到敏感词 {replaced_words}，已替换")
            return False, "包含敏感词汇", {"blacklist_matched": True, "replaced_words": replaced_words}

        try:
            token = await self.token_manager.get_token()
            if not token:
                logger.warning("审核 无法获取token，暂时放行")
                return True, "", {}

            cb = await get_or_create_cb("baidu_audit", threshold=_CB_AUDIT_THRESHOLD, window=_CB_AUDIT_WINDOW, cooldown=_CB_AUDIT_COOLDOWN)

            async def _do_audit_request():
                url = f"{cfg.text_censor_url}?access_token={token}"
                headers = {'Content-Type': 'application/x-www-form-urlencoded'}
                data = {'text': text}
                async with httpx.AsyncClient(timeout=5) as client:
                    resp = await client.post(url, data=data, headers=headers)
                    return resp.json()

            try:
                result = await cb.async_call(_do_audit_request)
            except CircuitBreakerOpenError:
                logger.warning("百度审核 熔断打开，暂时放行")
                return True, "", {}

            # 检查是否有全局错误码
            if "error_code" in result:
                from utils.network.baidu_error_handler import handle_error_response
                try:
                    category, message, handled = handle_error_response(result, self.token_manager)
                    # 不可重试错误会抛出异常
                    logger.error(f"审核API错误: category={category.value}, msg={message}")
                    return True, f"审核服务异常: {message}", result
                except Exception:
                    # 不可重试异常，向上抛出以中断重试
                    raise

            conclusion_type = result.get("conclusionType")
            data_list = result.get("data", [])

            if conclusion_type == 1:
                return True, "", result
            elif conclusion_type == 2:
                reason = data_list[0].get("msg", "内容不合规") if data_list else "内容不合规"
                return False, reason, result
            elif conclusion_type == 3:
                if cfg.audit_suspicious_action == "reject":
                    reason = data_list[0].get("msg", "内容疑似违规") if data_list else "内容疑似违规"
                    return False, reason, result
                else:
                    logger.warning(f"审核 {audit_type}内容疑似违规，已放行: {data_list}")
                    return True, "", result
            else:
                return True, "", result

        except Exception as e:
            from utils.infra.errors import NonRetryableError
            if isinstance(e, NonRetryableError):
                raise
            logger.error(f"审核 调用API异常: {e}")
            return True, "", {}