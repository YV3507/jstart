# core/services/audit.py
"""
百度云内容审核服务实现 — BaiduAuditService。

职责：
  封装百度云文本内容审核 API，对用户输入和 LLM 输出进行内容安全审查。
  是消息管线中安全审核步骤的核心依赖。

核心能力：
  1. audit_text() — 审核文本内容安全性，返回 (是否通过, 原因, 详情)
  2. 本地黑名单 — 在调用 API 前先匹配本地内容黑名单（关键词替换拦截）
  3. 熔断保护 — 熔断时直接放行消息（安全优先于阻断）
  4. 可疑处理 — 根据配置决定对可疑内容放行或拒绝（audit_suspicious_action）

设计原则：
  - 安全降级：熔断时放行（不阻塞对话），误判安全优于误判拦截
  - 双层过滤：本地黑名单（零成本快速拦截）+ 云端 API（深度审核）
  - 配置驱动：黑名单词表、可疑行为策略、熔断参数均来自 AuditServiceConfig
  - 错误分类：Token 过期自动刷新，不可重试错误向上穿透

关联文档：
  - 审核服务接口：base/interfaces.py
  - 配置注入：base/configurable.py
  - 百度认证：utils/network/baidu_auth.py
  - 错误处理：utils/network/baidu_error_handler.py
"""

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
    """
    百度云内容审核服务实现。

    通过百度云文本审核 API 对消息进行内容安全审查，支持敏感词过滤、
    违禁内容检测等多维度审核。继承 Configurable 混入类以获取统一的
    _get_cfg() 配置注入能力，实现 AuditService Protocol 接口。

    使用方式：
        service = BaiduAuditService(api_key="xxx", secret_key="xxx")
        passed, reason, detail = await service.audit_text("用户消息")

    Attributes:
        api_key: 百度云 API Key
        secret_key: 百度云 Secret Key
        token_manager: 百度 access_token 管理器，自动处理缓存和刷新
    """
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
        审核文本内容的安全性。

        处理流程（双层过滤）：
          1. 本地黑名单匹配：逐词匹配 content_blacklist，命中直接拦截
          2. 检查熔断器状态：熔断中直接放行（安全降级）
          3. 调用百度云文本审核 API 深度审核
          4. 结果分类：conclusionType=1（合规）/2（不合规）/3（可疑，按配置策略处理）

        Args:
            text: 待审核的原始文本内容
            audit_type: 审核场景标识，用于日志区分
                        "input"（用户输入审核）或 "output"（模型输出审核）

        Returns:
            (是否通过, 拒绝原因, 审核详情字典)
            通过时返回 (True, "", result_dict)；
            黑名单命中时返回 (False, "包含敏感词汇", {...})；
            API 审核不通过时返回 (False, 原因, result_dict)；
            服务异常/熔断时返回 (True, "", {}) 放行

        Raises:
            NonRetryableError: 百度返回不可重试错误码时抛出（权限错误等）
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