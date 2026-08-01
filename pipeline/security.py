# pipeline/security.py
"""
上下文安全扫描模块：
- 检测多轮对话中的渐进式诱导攻击
- 通过 SecurityScanConfig 注入配置依赖
"""


from core.config_view import SecurityScanConfig
from utils.infra.logger import logger

from .manager import context_lock, conversation_context


async def is_context_safe(
    conversation_id: str,
    llm_service,
    current_user_message: str = "",
    check_interval: int = 0,
    cfg: SecurityScanConfig | None = None,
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

    # ── Phase 1: 锁内读取消息快照 + scan_count ──
    async with context_lock:
        if conversation_id not in conversation_context:
            return True, ""
        ctx = conversation_context[conversation_id]
        # 浅复制：列表本身是新的，内部的 dict 不会被并发修改（store_memories 只 append 新 dict）
        messages = list(ctx["messages"])
        scan_count = ctx.get("scan_count", 0)

    # ── 锁外处理：纯内存操作，不阻塞其他会话 ──
    user_messages = [m["content"] for m in messages if m["role"] == "user"]
    if current_user_message:
        user_messages.append(current_user_message)

    if not user_messages:
        return True, ""

    if check_interval > 0:
        # scan_count 可能因消息截断（manager 截断后已重置）或异常状态超过实际数量，
        # 防御性 clamp 避免 `len - scan_count` 为负导致永久跳过扫描。
        scanned = min(scan_count, len(user_messages))
        if len(user_messages) - scanned < check_interval:
            return True, "未达到扫描间隔"

    scan_count = cfg.context_security_scan_message_count
    if scan_count <= 0:
        # 配置为 0 时跳过扫描（-0 切片会误返回全部用户消息）
        return True, ""
    recent_messages = user_messages[-scan_count:]
    messages_text = "\n".join(f"{i+1}. {msg}" for i, msg in enumerate(recent_messages))

    prompt = cfg.context_security_scan_prompt.format(messages=messages_text)

    # ── LLM 调用（锁外，不阻塞全局） ──
    try:
        result = await llm_service.call(
            model=cfg.context_security_scan_model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.0,
            timeout=5,
        )
    except Exception as e:
        logger.error(f"上下文安全扫描异常: {e}")
        return True, ""

    # ── Phase 2: 锁内写入 scan_count（仅若 entry 仍然存在） ──
    if check_interval > 0:
        async with context_lock:
            if conversation_id in conversation_context:
                conversation_context[conversation_id]["scan_count"] = len(user_messages)

    # LLM 返回 None 时 strip() 会抛 AttributeError，破坏整个消息管线；
    # 防御性兜底为空串再判断（该模式在本仓库其他模块均有显式防御）
    if "1" in (result or "").strip():
        return False, "检测到多轮语义安全风险"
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
            logger_msg="上下文安全扫描触发",
        )
        # 若 trigger 未 finish（如未达阈值），继续执行下面的逻辑

    action = getattr(cfg, "context_security_action", "reset")
    if action == "reset":
        from .manager import (
            _get_history_lock,
            clear_compressed_session,
            context_lock,
            conversation_context,
        )
        # 在全局锁 + per-conversation 锁保护下清理并删除 entry，
        # 防止与 commit_agent_history 并发写 agent_history 后 entry 被删除导致数据丢失。
        async with context_lock, _get_history_lock(conversation_id):
            clear_compressed_session(conversation_id)
            if conversation_id in conversation_context:
                del conversation_context[conversation_id]
        reject_msg = getattr(cfg, "context_security_reject_message", "")
        if reject_msg:
            await finish_func(reject_msg)
        else:
            await finish_func()
    else:
        # "warn" / "reject"（含历史遗留的 "block"）：均拒绝当前消息并
        # 结束请求；"warn" 额外记录告警日志，不重置上下文。
        if action == "warn":
            logger.warning(
                f"上下文安全扫描触发 (action=warn, conversation_id={conversation_id})"
            )
        reject_msg = getattr(cfg, "context_security_reject_message", "")
        if reject_msg:
            await finish_func(reject_msg)
        else:
            await finish_func()


__all__ = ["handle_context_security_breach", "is_context_safe"]
