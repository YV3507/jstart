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
import re
from typing import TYPE_CHECKING

from pipeline.manager import get_context_messages, update_context
from utils.infra.logger import logger
from utils.media import store_images_as_memory
from utils.state import bg_tasks

if TYPE_CHECKING:
    from pipeline.message_context import MessageContext


# ── 迭代检索辅助 ──────────────────────────────────────────────

_MEMORY_ITERATIVE_SUFFICIENCY_PROMPT = """你是一个记忆充分性判断专家。根据用户问题和已检索到的历史记忆，判断这些记忆是否足以回答用户问题。

用户问题：{query}

已检索到的记忆：
{retrieved}

请只输出一个数字：
1 — 记忆充分，可以回答
0 — 记忆不足，还需要更多信息

如果需要补充，请在新的一行简要说明需要什么信息（一句话）。
"""

_MEMORY_ITERATIVE_QUERY_PROMPT = """你是一个记忆检索专家。用户的问题是"{query}"，但之前检索到的记忆不足。请生成一个新的搜索查询来获取补充信息。

说明你需要什么信息：{gap_description}

请只输出新的搜索查询文本，不要加其他内容。
"""


def _build_sufficiency_prompt(query: str, retrieved: list[str]) -> str:
    """构建记忆充分性判断 prompt。"""
    retrieved_text = "\n".join(f"- {doc[:200]}" for doc in retrieved[:10]) if retrieved else "（无检索结果）"
    return _MEMORY_ITERATIVE_SUFFICIENCY_PROMPT.format(query=query, retrieved=retrieved_text)


def _is_sufficient(judgment: str | None) -> bool:
    """解析 LLM 判断结果。返回 True 表示记忆充分。

    兼容 LLM 输出的常见变体："1"、"1."、"1、"、"1："、"1 — 记忆充分" 等；
    仅当首行以 1 开头且后续为分隔符/空白/结尾时判定为充分，
    避免 "12"、"10" 等误判。
    """
    if not judgment:
        return True  # 解析失败时默认充分，避免死循环
    first_line = judgment.strip().split("\n")[0].strip()
    return bool(re.match(r"^1(?:[.、，,：:)\]\s]|$)", first_line))


def _extract_gap_description(judgment: str) -> str:
    """从 LLM 判断结果中提取对缺失信息的描述。"""
    lines = judgment.strip().split("\n")
    if len(lines) > 1:
        return lines[1].strip()
    return "需要更多相关信息"


async def _iterative_retrieval(
    ctx: "MessageContext", initial_query: str, effort: str, cfg
) -> list[str]:
    """多轮迭代检索，直到记忆充分或达到最大轮数。

    Args:
        ctx: 消息上下文
        initial_query: 初始用户查询
        effort: effort 级别
        cfg: 配置对象

    Returns:
        检索到的记忆列表
    """
    all_docs: list[str] = []
    current_query = initial_query
    max_rounds = getattr(cfg, "memory_iterative_retrieval_max_rounds", 2)

    for round_idx in range(max_rounds + 1):
        # 检索（后续轮将 effort 降为 medium）
        if not ctx.memory_service:
            break
        adjusted_effort = effort if round_idx == 0 else "medium"
        docs = await ctx.memory_service.search_adaptive(
            ctx.conversation_id, current_query, adjusted_effort
        )
        for d in docs:
            if d not in all_docs:
                all_docs.append(d)

        if round_idx == max_rounds:
            break  # 最后一轮不判断

        if not ctx.llm_service:
            break

        # LLM 判断是否充分
        gap_prompt = _build_sufficiency_prompt(initial_query, all_docs)
        try:
            judgment = await ctx.llm_service.call(
                model=getattr(cfg, "ai_retrieval_model", "deepseek-v4-flash"),
                messages=[{"role": "user", "content": gap_prompt}],
                temperature=0.1,
                max_tokens=100,
            )
        except Exception as e:
            logger.warning(f"迭代检索 LLM 判断失败: {e}，停止迭代")
            break

        if _is_sufficient(judgment):
            logger.info(f"迭代检索第{round_idx + 1}轮判断记忆充分")
            break

        # 补充 query 生成
        gap_desc = _extract_gap_description(judgment)
        query_prompt = _MEMORY_ITERATIVE_QUERY_PROMPT.format(
            query=initial_query,
            gap_description=gap_desc,
        )
        try:
            current_query = await ctx.llm_service.call(
                model=getattr(cfg, "ai_retrieval_model", "deepseek-v4-flash"),
                messages=[{"role": "user", "content": query_prompt}],
                temperature=0.1,
                max_tokens=100,
            )
            current_query = current_query.strip().strip('"\'') if current_query else initial_query
        except Exception as e:
            logger.warning(f"迭代检索补充 query 生成失败: {e}")
            break

        logger.info(f"迭代检索第{round_idx + 1}轮记忆不充分，补充查询: {current_query[:50]}")

    return all_docs


async def _search_without_ai(ctx: "MessageContext", effort: str) -> list[str]:
    """快速通道：effort=low 或未启用 AI 检索时走原有 FTS5。"""
    memory_texts = await ctx.memory_service.search_adaptive(
        ctx.conversation_id, ctx.final_text, effort
    )

    # P2-4: effort=high 时启用迭代检索增强（非 AI 路径的通用迭代检索）
    if (
        effort == "high"
        and memory_texts
        and getattr(ctx._cfg, "memory_iterative_retrieval_enable", False)
        and not ctx._cfg.enable_ai_retrieval
    ):
        iterative_docs = await _iterative_retrieval(ctx, ctx.final_text, effort, ctx._cfg)
        for doc in iterative_docs:
            if doc not in memory_texts:
                memory_texts.append(doc)
        if memory_texts:
            logger.info(f"迭代检索增强后共 {len(memory_texts)} 条相关记忆")

    if memory_texts:
        logger.info(f"自适应检索到 {len(memory_texts)} 条相关记忆")
    return memory_texts


async def _search_plan_queries(
    ctx: "MessageContext",
    gateway,
    plan,
    effort: str,
    threshold: float,
) -> tuple[set[str], list[str]]:
    """按计划中的多条查询召回，并做相关性过滤。"""
    all_docs: set[str] = set()
    for query in plan.search_queries[:ctx._cfg.ai_retrieval_max_queries]:
        if not query:
            continue
        docs = await ctx.memory_service.search_adaptive(
            ctx.conversation_id, query, effort
        )
        all_docs.update(docs)
    scored = await gateway.judge_relevance(ctx.final_text, list(all_docs), ctx._cfg)
    return all_docs, [doc for doc, score in scored if score >= threshold]


async def _gap_fill_retrieval(
    ctx: "MessageContext",
    gateway,
    plan,
    all_docs: set[str],
    threshold: float,
) -> list[str]:
    """记忆缺失时跨会话补充检索，直到判定为足够或轮次用尽。"""
    result: list[str] = []
    for _ in range(ctx._cfg.ai_retrieval_gap_max_retries):
        for query in plan.search_queries[:ctx._cfg.ai_retrieval_max_queries]:
            if not query:
                continue
            docs = await ctx.memory_service.search_adaptive(
                "*", query, "medium"  # 跨会话补充
            )
            all_docs.update(docs)
        scored = await gateway.judge_relevance(ctx.final_text, list(all_docs), ctx._cfg)
        result = [doc for doc, score in scored if score >= threshold]
        if await gateway.detect_gap(ctx.final_text, result, ctx._cfg):
            break
    return result


async def _search_with_ai(ctx: "MessageContext", effort: str) -> list[str]:
    """AI 增强通道：effort=medium/high 时启用。"""
    from memory.ai_retrieval import AIRetrievalGateway

    history = await get_context_messages(ctx.conversation_id)
    conversation_history = [m["content"] for m in history[-10:]] if history else []

    gateway = AIRetrievalGateway(ctx.llm_service)
    plan = await gateway.analyze_context(conversation_history, ctx.final_text, ctx._cfg)

    threshold = ctx._cfg.ai_retrieval_relevance_threshold
    all_docs, result = await _search_plan_queries(ctx, gateway, plan, effort, threshold)

    if ctx._cfg.ai_retrieval_enable_gap_detection and result:
        logger.info("AI 检测到记忆缺失，进行补充检索")
        result = await _gap_fill_retrieval(ctx, gateway, plan, all_docs, threshold)

    if result:
        logger.info(f"AI 增强检索到 {len(result)} 条相关记忆")
    return result


async def retrieve_memories(ctx: "MessageContext", effort: str) -> list[str]:
    """
    从长期记忆中检索与当前消息相关的历史记忆。

    根据 effort 级别自适应调整检索深度：
      - effort="low": 浅度检索（快速通道）
      - effort="medium"/"high": AI 增强检索（如果启用）

    Args:
        effort: effort 级别（"low" | "medium" | "high"）

    Returns:
        检索到的相关记忆文本列表
    """
    if not ctx._cfg.enable_long_term_memory or not ctx.memory_service:
        return []

    try:
        if effort == "low" or not ctx._cfg.enable_ai_retrieval:
            return await _search_without_ai(ctx, effort)
        return await _search_with_ai(ctx, effort)
    except Exception as e:
        logger.error(f"AI 检索失败，降级到 FTS5: {e}")
        try:
            return await ctx.memory_service.search_adaptive(
                ctx.conversation_id, ctx.final_text, effort
            )
        except Exception:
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
            # 持有强引用防 GC 取消（done 时自动清理）
            def _log_fact_error(exc: BaseException) -> None:
                logger.error("append_user_fact 失败", exc_info=exc)

            bg_tasks.track(fact_task, on_error=_log_fact_error)
        except Exception as e:
            logger.error(f"长期记忆存储失败: {e}")

    try:
        await update_context(
            ctx.conversation_id, "user", ctx.final_text, user_name=ctx.user_name
        )
        await update_context(ctx.conversation_id, "assistant", reply)
    except Exception as e:
        logger.error(f"短期上下文更新失败: {e}")

    # 图片描述记忆仅在未启用主模型视觉识别时生成（图像描述是视觉的下位替代）。
    if (
        ctx.images_data
        and ctx.memory_service
        and ctx.image_caption_service
        and not ctx._cfg.enable_vision
    ):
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

        task = asyncio.create_task(_safe_store_images())
        # _safe_store_images 内部已捕获异常，仅需持有引用防 GC
        bg_tasks.track(task)
