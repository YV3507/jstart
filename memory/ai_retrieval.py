# memory/ai_retrieval.py
"""
AI 驱动的记忆检索网关 (AIRetrievalGateway)。

在现有 FTS5 检索之上增加一层 AI 网关：
  1. 分析当前对话上下文，生成多维度搜索 query
  2. 对 FTS5 检索结果做 AI 相关性评分
  3. 检测记忆缺失，触发补充检索

关联文档：
  - FTS5 检索实现：memory/file_backend.py
  - LLM 服务接口：core/services/llm.py
  - 检索管线集成：pipeline/steps/memory_steps.py
"""

import json
from dataclasses import dataclass, field
from typing import Any

from utils.infra.logger import logger

# =============================================================================
# Data Classes
# =============================================================================


@dataclass
class RetrievalPlan:
    """AI 生成的检索计划。

    Attributes:
        search_queries: 多维度搜索查询列表
        entities:       从上下文中提取的实体列表
        reasoning:      AI 的分析推理过程
    """
    search_queries: list[str] = field(default_factory=list)
    entities: list[str] = field(default_factory=list)
    reasoning: str = ""


# =============================================================================
# Prompt Templates
# =============================================================================
ANALYZE_CONTEXT_PROMPT = """你是一个记忆检索分析师。你的任务是分析用户当前问题，
从以下维度生成检索用关键词：

1. 核心实体（人名、地名、事物名）
2. 关键动作/事件
3. 同义表述（用户可能用的其他说法）
4. 相关概念（可能关联但不直接提及的知识）

用户问题：{query}
最近对话上下文：{context}

请输出 JSON 格式：
{{
  "search_queries": ["query1", "query2", ...],
  "entities": ["e1", "e2"],
  "reasoning": "简要分析"
}}"""

JUDGE_RELEVANCE_PROMPT = """你是一个记忆相关性判断专家。请判断以下检索到的记忆片段
是否与用户当前问题相关。

用户问题：{query}

记忆片段：
{doc}

请只输出一个浮点数分数（0.0 ~ 1.0），表示相关程度：
- 1.0：高度相关，直接回答问题的关键信息
- 0.7：中等相关，包含部分有用信息
- 0.3：低相关，仅有一些间接关联
- 0.0：完全不相关

只输出数字，不要包含其他文字："""

DETECT_GAP_PROMPT = """你是一个记忆完整性分析专家。请判断当前已检索到的记忆片段
是否足以回答用户的问题。

用户问题：{query}

已检索到的记忆片段：
{docs}

如果现有记忆已经充分回答了用户的问题，输出 false。
如果现有记忆不足以回答问题，需要补充检索更多信息，输出 true。

只输出 true 或 false，不要包含其他文字："""


def _repair_truncated_json(raw: str) -> dict | None:
    """解析 LLM 返回的 JSON；输出被 max_tokens 截断时尝试修复。

    LLM 输出常在 JSON 字符串/列表中间被截断（如 "Unterminated string"），
    直接 json.loads 必然失败。策略：从 JSONDecodeError 报错位置向前回溯
    （最多 300 字符），丢弃不完整的尾部片段，补上常见闭合符号后重试。

    Returns:
        dict 表示解析成功；无法修复时返回 None。
    """
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError as e:
        err_pos = e.pos

    # 常见闭合组合："]} 补数组+对象，""} 补空字符串值+对象，}} 补对象等
    closers = ('"}', '"]}', '""]}', '""}', ']}', '}')
    for cut in range(err_pos, max(0, err_pos - 300), -1):
        base = raw[:cut].rstrip()
        if base.endswith(","):
            base = base[:-1].rstrip()
        for suffix in closers:
            try:
                data = json.loads(base + suffix)
                if isinstance(data, dict):
                    return data
            except json.JSONDecodeError:
                continue
    return None


# =============================================================================
# AIRetrievalGateway
# =============================================================================


class AIRetrievalGateway:
    """AI 驱动的记忆检索网关。

    职责：
    1. 分析当前对话上下文，生成多维度搜索 query
    2. 对 FTS5 检索结果做 AI 相关性评分
    3. 检测记忆缺失，触发补充检索

    使用方式：
        gateway = AIRetrievalGateway(llm_service)
        plan = await gateway.analyze_context(history, query, cfg)
        scored = await gateway.judge_relevance(query, docs, cfg)
    """

    def __init__(self, llm_service: Any):
        """初始化 AI 检索网关。

        Args:
            llm_service: 实现了 LLMService Protocol 的服务实例
        """
        self._llm = llm_service

    async def analyze_context(
        self,
        conversation_history: list[str],
        current_query: str,
        cfg: Any,
    ) -> RetrievalPlan:
        """分析对话上下文，生成检索计划（关键词、实体、意图）。

        调用 LLM 生成多维度搜索 query，返回结构化的 RetrievalPlan。

        Args:
            conversation_history: 最近的对话历史文本列表
            current_query:       用户当前问题
            cfg:                 配置对象（需含 ai_retrieval_model 等字段）

        Returns:
            包含多维度搜索查询和实体的检索计划
        """
        try:
            context_str = "\n".join(conversation_history[-5:]) if conversation_history else "无"
            prompt = ANALYZE_CONTEXT_PROMPT.format(
                query=current_query,
                context=context_str,
            )
            messages = [{"role": "user", "content": prompt}]
            model = getattr(cfg, "ai_retrieval_model", "deepseek-v4-flash")
            temperature = getattr(cfg, "ai_retrieval_temperature", 0.1)
            max_queries = getattr(cfg, "ai_retrieval_max_queries", 3)

            raw = await self._llm.call(
                messages=messages,
                model=model,
                temperature=temperature,
                max_tokens=1024,  # 512 易截断中文 JSON 检索计划（reasoning+多查询）
            )
            plan = self._parse_plan(raw, max_queries, fallback_query=current_query)
            logger.debug(f"AI 检索计划生成完成：{len(plan.search_queries)} 个查询, {len(plan.entities)} 个实体")
            return plan
        except Exception as e:
            logger.warning(f"AI 检索计划生成失败，使用默认计划: {e}")
            return RetrievalPlan(
                search_queries=[current_query],
                entities=[],
                reasoning=f"AI 分析失败，降级为原始查询: {e}",
            )

    async def judge_relevance(
        self,
        query: str,
        retrieved_docs: list[str],
        cfg: Any,
    ) -> list[tuple[str, float]]:
        """对检索结果做 AI 相关性判断，过滤不相关内容。

        逐条对检索结果进行 AI 相关性评分，返回带分数的列表。

        Args:
            query:         用户原始查询
            retrieved_docs:待评分的检索结果列表
            cfg:           配置对象

        Returns:
            [(doc, score), ...] 列表，score 范围 0.0~1.0
        """
        if not retrieved_docs:
            return []

        model = getattr(cfg, "ai_retrieval_model", "deepseek-v4-flash")
        temperature = getattr(cfg, "ai_retrieval_temperature", 0.1)
        results: list[tuple[str, float]] = []

        for doc in retrieved_docs:
            try:
                prompt = JUDGE_RELEVANCE_PROMPT.format(query=query, doc=doc)
                messages = [{"role": "user", "content": prompt}]
                raw = await self._llm.call(
                    messages=messages,
                    model=model,
                    temperature=temperature,
                    max_tokens=32,
                )
                score = self._parse_score(raw)
                results.append((doc, score))
            except Exception as e:
                logger.warning(f"AI 相关性判断失败（保留文档）: {e}")
                results.append((doc, 0.5))  # 失败时给中等分数，保留文档

        return results

    async def detect_gap(
        self,
        query: str,
        retrieved_docs: list[str],
        cfg: Any,
    ) -> bool:
        """检测当前检索结果是否充分。

        调用 LLM 判断已有记忆是否足以回答用户问题。

        Args:
            query:         用户原始查询
            retrieved_docs:已检索到的记忆片段
            cfg:           配置对象

        Returns:
            True 表示需要补充检索，False 表示已充分
        """
        if not retrieved_docs:
            return True  # 无结果则肯定需要补充

        try:
            docs_text = "\n---\n".join(retrieved_docs[:5])  # 限制长度
            prompt = DETECT_GAP_PROMPT.format(query=query, docs=docs_text)
            messages = [{"role": "user", "content": prompt}]
            model = getattr(cfg, "ai_retrieval_model", "deepseek-v4-flash")
            temperature = getattr(cfg, "ai_retrieval_temperature", 0.1)

            raw = await self._llm.call(
                messages=messages,
                model=model,
                temperature=temperature,
                max_tokens=16,
            )
            result = raw.strip().lower()
            need_more = result == "true"
            logger.debug(f"AI 记忆缺失检测结果：{result}")
            return need_more
        except Exception as e:
            logger.warning(f"AI 缺失检测失败，默认不补充: {e}")
            return False

    # =========================================================================
    # Internal Helpers
    # =========================================================================

    def _parse_plan(self, raw: str, max_queries: int,
                    fallback_query: str = "") -> RetrievalPlan:
        """解析 LLM 返回的 JSON 字符串为 RetrievalPlan。

        Args:
            raw: LLM 返回的 JSON 字符串
            max_queries: 最大搜索 query 数量
            fallback_query: 解析失败时降级使用的原始查询（避免空查询导致检索静默失效）

        Returns:
            解析后的 RetrievalPlan 实例
        """
        try:
            # 尝试提取 JSON（可能被 markdown 代码块包裹）
            if "```json" in raw:
                raw = raw.split("```json")[1].split("```", maxsplit=1)[0].strip()
            elif "```" in raw:
                raw = raw.split("```")[1].split("```")[0].strip()

            # 标准解析 + max_tokens 截断修复
            data = _repair_truncated_json(raw)
            if data is None:
                logger.warning("解析检索计划 JSON 失败（含截断修复），降级为原始查询")
                return RetrievalPlan(
                    search_queries=[fallback_query] if fallback_query else [],
                    entities=[],
                    reasoning=f"JSON 解析失败，降级为原始查询: {raw[:120]!r}",
                )
            queries = data.get("search_queries", [])
            entities = data.get("entities", [])
            reasoning = data.get("reasoning", "")
            # LLM 输出类型不可靠：对非列表/非字符串字段做防御性校验，
            # 避免 search_queries 为字符串时被切片成字符列表
            if not isinstance(queries, list):
                queries = [queries] if isinstance(queries, str) and queries.strip() else []
            if not isinstance(entities, list):
                entities = [entities] if isinstance(entities, str) and entities.strip() else []
            if not isinstance(reasoning, str):
                reasoning = str(reasoning) if reasoning is not None else ""
            queries = [q for q in queries if isinstance(q, str) and q.strip()][:max_queries]
            return RetrievalPlan(
                # LLM 未给出有效查询时，降级为原始查询而非空查询
                search_queries=queries or ([fallback_query] if fallback_query else []),
                entities=[e for e in entities if isinstance(e, str)],
                reasoning=reasoning,
            )
        except (json.JSONDecodeError, KeyError, IndexError) as e:
            logger.warning(f"解析检索计划 JSON 失败: {e}")
            return RetrievalPlan(
                search_queries=[fallback_query] if fallback_query else [],
                entities=[],
                reasoning=f"JSON 解析失败，降级为原始查询: {e}",
            )

    def _parse_score(self, raw: str) -> float:
        """解析 LLM 返回的相关性分数。

        Args:
            raw: LLM 返回的文本（应为浮点数）

        Returns:
            0.0~1.0 之间的分数，解析失败时返回 0.5
        """
        try:
            score = float(raw.strip())
            return max(0.0, min(1.0, score))
        except (ValueError, TypeError):
            return 0.5
