# pipeline/steps/memory_steps.py
"""
记忆处理步骤 — 消息管线的记忆相关步骤。

职责：
  - retrieve_memories：从长期记忆中检索与当前消息相关的历史上下文
  - store_memories：将处理后的消息存储到短期和长期记忆

设计原则：
  - Adaptive RAG：根据路由复杂度动态调整检索深度
  - 存储分离：短期记忆（上下文管理）和长期记忆（持久化存储）独立处理
  - 异步非阻塞：记忆存储不阻塞消息回复流程
"""

import asyncio
from typing import TYPE_CHECKING, List

from utils.infra.logger import logger
from utils.media import store_images_as_memory
from pipeline.manager import get_context_messages, update_context

if TYPE_CHECKING:
    from pipeline.message_context import MessageContext


async def retrieve_memories(ctx: "MessageContext", complexity: int) -> List[str]:
    """
    从长期记忆中检索与当前消息相关的历史记忆。

    根据路由复杂度自适应调整检索数量（Adaptive RAG）。

    Args:
        complexity: 路由判断的复杂度等级（0/1/2）

    Returns:
        检索到的相关记忆文本列表
    """
    if not ctx._cfg.enable_long_term_memory or not ctx.memory_service:
        return []
    try:
        memory_texts = await ctx.memory_service.search_adaptive(
            ctx.conversation_id, ctx.final_text, complexity
        )
        if memory_texts:
            logger.info(f"自适应检索到 {len(memory_texts)} 条相关记忆")
        return memory_texts
    except Exception as e:
        logger.error(f"长期记忆检索失败: {e}")
        return []


async def store_memories(ctx: "MessageContext", reply: str) -> None:
    """
    存储对话到短期和长期记忆。

    Args:
        reply: LLM 生成的回复文本
    """
    if ctx._cfg.enable_long_term_memory and ctx.memory_service:
        try:
            await ctx.memory_service.add(
                conversation_id=ctx.conversation_id,
                role="user",
                content=ctx.final_text,
                metadata={"user_id": ctx.user_id, "user_name": ctx.user_name},
            )
            await ctx.memory_service.add(
                conversation_id=ctx.conversation_id,
                role="assistant",
                content=reply,
                metadata={"user_id": ctx.user_id, "user_name": "assistant"},
            )
            logger.info("长期记忆已存储本次对话")

            fact_task = asyncio.create_task(
                ctx.memory_service.append_user_fact(
                    user_id=str(ctx.user_id),
                    user_name=ctx.user_name,
                    content=ctx.final_text,
                )
            )
            # add_done_callback 零阻塞：记录异常但不等待，避免 "Task exception was never retrieved"
            fact_task.add_done_callback(
                lambda t: logger.error(
                    "append_user_fact 失败", exc_info=t.exception()
                ) if t.exception() else None
            )
        except Exception as e:
            logger.error(f"长期记忆存储失败: {e}")

    try:
        await update_context(
            ctx.conversation_id, "user", ctx.final_text, user_name=ctx.user_name
        )
        await update_context(ctx.conversation_id, "assistant", reply)
    except Exception as e:
        logger.error(f"短期上下文更新失败: {e}")

    if ctx.images_data and ctx.memory_service and ctx.image_caption_service:
        async def _safe_store_images():
            try:
                await store_images_as_memory(
                    ctx.conversation_id,
                    ctx.images_data,
                    ctx.user_id,
                    ctx.user_name,
                    ctx.memory_service,
                    ctx.image_caption_service,
                    precomputed_captions=ctx._captions,
                )
            except Exception as e:
                logger.error(f"存储图片记忆失败: {e}")

        asyncio.create_task(_safe_store_images())
