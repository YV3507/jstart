# memory/summary_utils.py
"""
记忆摘要与查询改写工具函数

与抽象基类（MemoryBackend）分离的纯工具函数，依赖 ServiceRegistry 获取 LLM 服务。
"""

from typing import List, Optional

from core.config_view import MemoryServiceConfig
from base.service_registry import Services
from utils.infra.logger import logger
from utils.infra.errors import RateLimitExceeded


async def generate_summary(texts: List[str], cfg: Optional[MemoryServiceConfig] = None) -> str:
    """调用 LLM 对给定文本列表生成摘要。"""
    if not texts:
        return ""
    _cfg = cfg or MemoryServiceConfig.from_global()
    conversation = "\n".join(texts)
    prompt = _cfg.memory_summary_prompt.format(conversation=conversation)
    try:
        llm_service = Services.require_llm()
        content = await llm_service.call(
            model=_cfg.memory_summary_model,
            messages=[{"role": "user", "content": prompt}],
            temperature=_cfg.memory_summary_temperature,
            max_tokens=500,
        )
        return content.strip()
    except RateLimitExceeded:
        logger.warning("生成摘要时触发限流")
        raise
    except Exception as e:
        logger.error(f"生成摘要失败: {e}")
        return ""


async def generate_narrative_summary(
    total: int, conversations: int, users: str, samples: str,
    persona: str = "", cfg: Optional[MemoryServiceConfig] = None,
) -> str:
    """调用 LLM 生成叙事风格的整体记忆摘要。"""
    _cfg = cfg or MemoryServiceConfig.from_global()
    if not _cfg.memory_narrative_summary_enable:
        return ""
    prompt = _cfg.memory_narrative_summary_prompt.format(
        total=total, conversations=conversations, users=users, samples=samples,
        persona=persona or "(未提供角色设定)",
    )
    try:
        # This can fail — caller handles the exception
        llm_service = Services.require_llm()
        content = await llm_service.call(
            model=_cfg.memory_summary_model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.5,
            max_tokens=300,
        )
        return content.strip()
    except RateLimitExceeded:
        logger.warning("生成叙事摘要时触发限流，跳过")
        return ""
    except Exception as e:
        logger.error(f"生成叙事摘要失败: {e}")
        return ""


async def rewrite_query(query: str, cfg: Optional[MemoryServiceConfig] = None) -> List[str]:
    """调用 LLM 对查询进行同义改写，生成多个变体用于增强 FTS 召回。"""
    if not query or not query.strip():
        return [query]
    _cfg = cfg or MemoryServiceConfig.from_global()
    n = _cfg.file_memory_query_rewrite_variants
    prompt_template = _cfg.file_memory_query_rewrite_prompt or (
        "将用户的查询改写成 {n} 个不同表述的同义查询，"
        "只输出查询文本，每行一个，不要包含序号或其他文字。\n\n"
        "用户查询：{query}\n\n同义查询："
    )
    prompt = prompt_template.format(n=n, query=query)
    try:
        llm_service = Services.require_llm()
        content = await llm_service.call(
            model=_cfg.file_memory_query_rewrite_model,
            messages=[{"role": "user", "content": prompt}],
            temperature=_cfg.file_memory_query_rewrite_temperature,
            max_tokens=_cfg.file_memory_query_rewrite_max_tokens,
        )
        variants = [line.strip() for line in content.strip().split("\n") if line.strip()]
        all_queries = [query]
        for v in variants:
            v_clean = v.strip()
            if v_clean and v_clean != query and v_clean not in all_queries:
                all_queries.append(v_clean)
        logger.debug(f"查询改写: '{query}' → {all_queries}")
        return all_queries
    except RateLimitExceeded:
        logger.warning("查询改写时触发限流，降级使用原始查询")
        return [query]
    except Exception as e:
        logger.error(f"查询改写失败: {e}，降级使用原始查询")
        return [query]
