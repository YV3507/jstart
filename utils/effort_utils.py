"""
Effort 配置读取辅助模块。

供 Agent 服务与管线各步骤（routing, memory_steps, reply_generation 等）共享的
effort 配置读取逻辑。本模块为纯 dataclass + getattr，无任何业务层依赖，
从原 pipeline/steps/effort_utils.py 下沉至此，消除 core → pipeline 的逆向依赖。

用法：
    effort_config = get_effort_config(ctx._cfg, "medium")
    model = effort_config.model
    top_k = effort_config.memory_top_k
"""

from dataclasses import dataclass


@dataclass
class EffortConfig:
    """单个 effort 级别的完整资源预算配置。"""
    model: str
    max_tokens: int
    temperature: float
    memory_top_k: int
    enable_query_rewrite: bool
    enable_ai_retrieval: bool


_EFFORT_MAP: dict[str, str] = {
    "low": "effort_low",
    "medium": "effort_medium",
    "high": "effort_high",
}


def get_effort_config(cfg, effort: str) -> EffortConfig:
    """根据 effort 名称读取对应的资源预算配置。

    Args:
        cfg: 配置视图实例（需包含 EFFORT_* 字段）
        effort: "low" | "medium" | "high"

    Returns:
        EffortConfig dataclass

    Note:
        非法的 effort 值不会报错，而是降级使用 "low" 档配置。
    """
    prefix = _EFFORT_MAP.get(effort)
    if prefix is None:
        prefix = "effort_low"  # 非法值降级到 low

    return EffortConfig(
        model=getattr(cfg, f"{prefix}_model"),
        max_tokens=getattr(cfg, f"{prefix}_max_tokens"),
        temperature=getattr(cfg, f"{prefix}_temperature"),
        memory_top_k=getattr(cfg, f"{prefix}_memory_top_k"),
        enable_query_rewrite=getattr(cfg, f"{prefix}_enable_query_rewrite"),
        enable_ai_retrieval=getattr(cfg, f"{prefix}_enable_ai_retrieval"),
    )
