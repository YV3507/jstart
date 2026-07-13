# pipeline/steps/routing.py
"""
自适应路由步骤 — 消息管线的第 8 步。

职责：
  调用 LLM 的路由分类器对用户消息进行评估：
  - 复杂度等级（0=简单 / 1=中等 / 2=复杂）
  - effort 级别（low / medium / high，由 complexity 初始映射）
  - 提示注入检测（3=注入攻击）

路由结果决定后续处理路径：
  - 低复杂度 → 简单对话模式（直接 LLM 回复）
  - 高复杂度 → Agent 模式（启用工具调用）
  - 注入检测 → 拦截并清空上下文
"""

from typing import TYPE_CHECKING, Tuple

from utils.infra.logger import logger

if TYPE_CHECKING:
    from pipeline.message_context import MessageContext


async def route(ctx: "MessageContext", send_func=None) -> Tuple[int, str, bool]:
    """
    自适应路由 — 消息管线的第 8 步。

    调用 LLM 的路由分类器判断用户消息的复杂度等级、effort 级别和注入攻击倾向。
    effort 由 complexity 初始映射：{0: "low", 1: "medium", 2: "high"}
    路由结果决定后续处理路径：
    - 复杂度 0 → 简单对话模式
    - 复杂度 1-2 → Agent 模式（启用工具调用）
    - is_injection=True → 拦截并触发自动黑名单计数器

    Returns:
        (complexity, effort, is_injection) 三元组
    """
    if not ctx.llm_service:
        return 0, "low", False
    try:
        return await ctx.llm_service.adaptive_router(ctx.final_text, send_func)
    except Exception as e:
        logger.error(f"自适应路由异常: {e}，使用默认简单策略")
        return 0, "low", False
