# memory/base.py
"""
记忆后端抽象基类

定义所有记忆后端的统一接口（MemoryBackend ABC）。

共享工具函数（generate_summary / rewrite_query 等）已移至 summary_utils.py。
共享记忆排序评分 / 多路召回 / doc_id 构造 / effort→top_k 映射已上提至本文件
（收敛自 file_backend.py 与 chroma_backend.py 的重复实现）。
"""

import math
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from core.config_view import MemoryServiceConfig


def make_doc_id(conversation_id: str, ts: float, role: str) -> str:
    """构造唯一文档标识：{conversation_id}_{timestamp_ms}_{role}。

    doc_id 是消息去重的依据（INSERT OR IGNORE / ChromaDB upsert），
    文件后端（add/maintenance/admin）与向量后端必须使用完全一致的格式。
    """
    return f"{conversation_id}_{int(ts * 1000)}_{role}"


# make_doc_id 的 SQLite 逆操作表达式：memory_fts ↔ memory_meta 的 JOIN 条件。
# 必须与 make_doc_id 保持一一对应（修改格式时需同步修改两侧）。
DOC_ID_SQL_EXPR = (
    "(mf.conversation_id || '_' || "
    "CAST(CAST(mf.timestamp * 1000 AS INTEGER) AS TEXT) || '_' || mf.role)"
)


@dataclass
class MemoryScoreInput:
    """记忆评分输入：单个候选记忆的结构化字段。

    - similarity: 向量相似度（ChromaDB 的 1 - distance）；文本后端无此维度
    - boost: 内容相关性加成（FileMemoryBackend 的 CJK 相关性加分）
    """
    content: str
    timestamp: float | None
    role: str | None = None
    access_count: int = 0
    importance: float = 0.0
    similarity: float | None = None
    boost: float = 0.0


@dataclass
class MemoryRankWeights:
    """记忆排序权重（从配置视图读取）。"""
    time: float
    importance: float
    access: float
    role_bonus: float
    similarity: float = 0.0


def rank_memories(
    entries: list[MemoryScoreInput],
    *,
    now: float,
    sort_mode: str,
    weights: MemoryRankWeights,
) -> list[str]:
    """按记忆评分公式排序候选记忆，返回降序内容列表。

    sort_mode:
      - "relevance": 仅按相似度排序（不叠加时间/重要性权重）
      - "time":      时间权重加倍
      - "importance": 重要性权重加倍
      - "balanced":   全部权重按原值

    评分公式（收敛自 file_backend / chroma_backend 的双份实现）:
      score = sim_weight * similarity
            + time_weight * exp(-0.1 * age_days)
            + importance_weight * importance
            + access_weight * log1p(access_count)
            + (role_bonus if role == "assistant" else 0)
            + boost
    """
    scored: list[tuple[float, str]] = []
    for e in entries:
        if sort_mode == "relevance":
            scored.append((e.similarity or 0.0, e.content))
            continue
        age_days = (now - (e.timestamp or now)) / 86400
        time_score = math.exp(-0.1 * age_days)
        role_bonus = weights.role_bonus if e.role == "assistant" else 0.0
        time_weight = weights.time * (2 if sort_mode == "time" else 1)
        importance_weight = weights.importance * (2 if sort_mode == "importance" else 1)
        score = (
            weights.similarity * (e.similarity or 0.0)
            + time_weight * time_score
            + importance_weight * (e.importance or 0.0)
            + weights.access * math.log1p(e.access_count or 0)
            + role_bonus
            + (e.boost or 0.0)
        )
        scored.append((score, e.content))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [content for _, content in scored]


def effort_top_k(cfg, effort: str) -> int:
    """effort 级别 → 记忆检索条数（memory_top_k）映射。

    memory 各配置视图仅包含 effort_*_memory_top_k 字段（不含 model / max_tokens
    等 EffortConfig 字段），无法直接复用 pipeline.steps.effort_utils.get_effort_config；
    此处在基类收敛唯一映射，非法级别降级到 low。
    """
    return getattr(
        cfg, f"effort_{effort}_memory_top_k", None
    ) or getattr(cfg, "effort_low_memory_top_k", 5)


class MemoryBackend(ABC):
    """记忆后端统一抽象接口。

    子类需实现 add / search / close / health_check / get_stats / search_adaptive；
    通过 supports_* 标志声明可选能力（人格记忆、实体提取、导出）。
    """
    _config_cls = MemoryServiceConfig

    # ── 特性能力标志 ─────────────────────────────────────────────
    # 子类覆盖这些标志以声明支持的可选能力，替代 hasattr 反射检测。
    supports_personality: bool = False
    """是否支持人格记忆（如 FileMemoryBackend 的 core_facts.md）"""
    supports_entity_extraction: bool = False
    """是否支持实体关系提取与检索"""
    supports_export: bool = False
    """是否支持导出全部记忆数据"""

    def __init__(self, cfg=None):
        if cfg is not None:
            self._cfg = cfg
        else:
            self._cfg = self._config_cls.from_global()

    def _get_cfg(self):
        # self._cfg 在 __init__ 中始终被赋值，此处的防御性检查仅在子类
        # 未调用 super().__init__() 时触发，避免 AttributeError
        cfg = getattr(self, "_cfg", None)
        if cfg is None:
            self._cfg = self._config_cls.from_global()
        return self._cfg

    def _recent_exclude_before(self, now: float) -> float:
        """最近 N 秒内的新记忆不参与检索（防止刚写入的对话自我重复）。

        文件后端用于 SQL 时间过滤，向量后端用于元数据过滤。
        """
        return now - self._get_cfg().memory_search_recent_exclude_seconds

    async def _multi_recall(self, conversation_id: str, query: str, top_k: int) -> list[str]:
        """多路召回：time / importance / relevance 三路结果并集去重。

        适用于 high effort 且启用 rag_enable_multi_recall 的场景。
        """
        all_docs = set()
        for sort_mode in ("time", "importance", "relevance"):
            docs = await self.search(conversation_id, query, top_k, sort_mode=sort_mode)
            all_docs.update(docs)
        return list(all_docs)

    @abstractmethod
    async def add(self, conversation_id: str, role: str, content: str, metadata: dict[str, Any] | None = None):
        """写入一条记忆记录。"""
        ...

    @abstractmethod
    async def search(self, conversation_id: str, query: str, top_k: int = 5, source_type: str | None = None, sort_mode: str = "balanced") -> list[str]:
        """按查询检索记忆，返回相关文本列表。"""
        ...

    @abstractmethod
    async def close(self):
        """关闭后端，释放连接与后台任务。"""
        ...

    @abstractmethod
    async def health_check(self) -> bool:
        """健康检查，返回后端是否可用。"""
        ...

    @abstractmethod
    async def get_stats(self) -> dict:
        """获取后端统计信息。"""
        ...

    @abstractmethod
    async def search_adaptive(self, conversation_id: str, query: str, effort: str = "low") -> list[str]:
        """按 effort 级别自适应检索记忆。"""
        ...

    async def search_by_entity(self, query: str, conversation_id: str = "", top_k: int = 5) -> list[str]:
        """按实体检索关联记忆（默认返回空，支持实体图谱的后端覆写）。"""
        return []

    async def get_conversation_ids(self) -> list[dict[str, Any]]:
        """获取会话列表（默认返回空，管理后台使用）。"""
        return []

    async def list_memories(self, conversation_id: str | None = None, page: int = 1, page_size: int = 20, keyword: str | None = None, role: str | None = None, sort_order: str = "desc") -> dict:
        """分页列出记忆（默认返回空结果）。"""
        return {"items": [], "total": 0, "page": page, "page_size": page_size}

    async def delete_memory(self, memory_id: str) -> bool:
        """按 memory_id 删除记忆（默认返回 False）。"""
        return False

    async def update_memory(self, memory_id: str, new_content: str) -> bool:
        """更新记忆内容（默认返回 False）。"""
        return False

    # ── 人格记忆（可选能力，由 supports_personality 控制） ──────
    async def get_personality_text(self, user_id: str = "") -> str:
        """获取人格文本（默认返回空串，supports_personality 后端覆写）。"""
        return ""

    async def _append_user_fact(self, user_id: str, user_name: str, content: str) -> None:
        """追加用户事实（人格记忆后端覆写此方法）。"""

    def export_all(self) -> list[dict[str, Any]]:
        """导出全部记忆数据（默认返回空列表）。"""
        return []



