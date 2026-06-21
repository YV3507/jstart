# pipeline/steps/routing.py
from typing import TYPE_CHECKING, Tuple

from utils.infra.logger import logger

if TYPE_CHECKING:
    from pipeline.message_context import MessageContext


async def route(ctx: "MessageContext", send_func=None) -> Tuple[int, bool]:
    """
    自适应路由。

    调用 LLM 的路由分类器判断用户消息的：
    - 复杂度等级（0=简单/1=中等/2=复杂）
    - 是否为注入攻击

    Args:
        send_func: 可选的发送回调，用于路由过程中发送"思考中"提示

    Returns:
        (complexity, is_injection) 元组
    """
    if not ctx.llm_service:
        return 0, False
    try:
        return await ctx.llm_service.adaptive_router(ctx.final_text, send_func)
    except Exception as e:
        logger.error(f"自适应路由异常: {e}，使用默认简单策略")
        return 0, False
