# pipeline/security.py
"""
上下文安全扫描模块：
- 检测多轮对话中的渐进式诱导攻击
- 通过 SecurityScanConfig 注入配置依赖
"""

from typing import Optional

from core.config_view import SecurityScanConfig
from utils.infra.logger import logger
from .manager import conversation_context, context_lock


async def is_context_safe(
    conversation_id: str,
    llm_service,
    current_user_message: str = "",
    check_interval: int = 0,
    cfg: Optional[SecurityScanConfig] = None,
) -> tuple[bool, str]:
    """
    评估当前上下文的语义安全性（多轮攻击检测）。

    Args:
        conversation_id: 会话ID
        llm_service: LLM 服务实例
        current_user_message: 当前用户消息（可选，用于实时检测）
        check_interval: 扫描间隔（每N轮扫描一次），0表示每次都扫描
        cfg: 配置视图，不传则使用全局配置

    Returns:
        (是否安全, 原因/详情)
    """
    if cfg is None:
        cfg = SecurityScanConfig.from_global()

    if not cfg.enable_context_security_scan:
        return True, ""

    async with context_lock:
        if conversation_id not in conversation_context:
            return True, ""
        messages = conversation_context[conversation_id]["messages"]

    user_messages = [m["content"] for m in messages if m["role"] == "user"]
    if current_user_message:
        user_messages.append(current_user_message)

    if not user_messages:
        return True, ""

    if check_interval > 0:
        scan_count = conversation_context[conversation_id].get("scan_count", 0)
        if len(user_messages) - scan_count < check_interval:
            return True, "未达到扫描间隔"
        conversation_context[conversation_id]["scan_count"] = len(user_messages)

    recent_messages = user_messages[-cfg.context_security_scan_message_count:]
    messages_text = "\n".join(f"{i+1}. {msg}" for i, msg in enumerate(recent_messages))

    prompt = cfg.context_security_scan_prompt.format(messages=messages_text)

    try:
        result = await llm_service.call(
            model=cfg.context_security_scan_model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.0,
            timeout=5,
        )
        if "1" in result.strip():
            return False, "检测到多轮语义安全风险"
        return True, ""
    except Exception as e:
        logger.error(f"上下文安全扫描异常: {e}")
        return True, ""


async def handle_context_security_breach(
    conversation_id: str,
    user_id: int,
    cfg,
    finish_func,
    trigger_blacklist_func,
) -> None:
    """
    上下文安全扫描违规的统一响应处理。

    根据配置执行黑名单触发 + reset/block 操作。

    Args:
        conversation_id: 会话 ID
        user_id: 用户 ID
        cfg: HandlerConfig 实例
        finish_func: 用于结束请求的可调用对象
        trigger_blacklist_func: 黑名单触发函数（trigger_injection_response）

    Returns:
        不会正常返回（调用 finish_func 终止请求）
    """
    if getattr(cfg, "enable_auto_blacklist", False):
        await trigger_blacklist_func(
            user_id, cfg, finish_func,
            logger_msg=f"上下文安全扫描触发",
        )
        # 若 trigger 未 finish（如未达阈值），继续执行下面的逻辑

    action = getattr(cfg, "context_security_action", "block")
    if action == "reset":
        from .manager import conversation_context, context_lock, clear_compressed_session
        async with context_lock:
            if conversation_id in conversation_context:
                del conversation_context[conversation_id]
        clear_compressed_session(conversation_id)
        reject_msg = getattr(cfg, "context_security_reject_message", "")
        if reject_msg:
            await finish_func(reject_msg)
        else:
            await finish_func()
    elif action == "block":
        reject_msg = getattr(cfg, "context_security_reject_message", "")
        if reject_msg:
            await finish_func(reject_msg)
        else:
            await finish_func()


__all__ = ["is_context_safe", "handle_context_security_breach"]
