# pipeline/steps/audit.py
from typing import TYPE_CHECKING

from utils.infra.logger import logger
from utils.text.text_utils import mask_qq

if TYPE_CHECKING:
    from pipeline.message_context import MessageContext


async def audit_input(ctx: "MessageContext") -> bool:
    """
    输入内容审核。

    先执行本地黑名单关键词替换，再调用百度云文本审核服务。
    审核失败时根据配置决定是否拦截。

    Returns:
        True 表示审核通过，False 表示被拦截
    """
    if not ctx._cfg.enable_input_audit or not ctx.audit_service:
        return True
    try:
        passed, reason, _ = await ctx.audit_service.audit_text(ctx.final_text, "input")
        if not passed:
            logger.warning(f"输入审核 用户 {mask_qq(ctx.user_id)} 消息被拦截: {reason}")
        return passed
    except Exception as e:
        logger.error(f"输入审核异常: {e}")
        return True


async def audit_output(ctx: "MessageContext", reply: str) -> bool:
    """
    输出内容审核。

    对 LLM 生成的回复进行安全审核，防止输出违规内容。

    Args:
        reply: LLM 生成的回复文本

    Returns:
        True 表示审核通过，False 表示被拦截
    """
    if not ctx._cfg.enable_output_audit or not ctx.audit_service:
        return True
    try:
        passed, reason, _ = await ctx.audit_service.audit_text(reply, "output")
        if not passed:
            logger.warning(f"输出审核 LLM回复被拦截，原因: {reason}")
        return passed
    except Exception as e:
        logger.error(f"输出审核异常: {e}")
        return True
