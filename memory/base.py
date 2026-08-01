# memory/base.py
"""
记忆后端抽象基类

定义所有记忆后端的统一接口（MemoryBackend ABC）。

共享工具函数（generate_summary / rewrite_query 等）已移至 summary_utils.py。
"""

from abc import ABC, abstractmethod
from typing import Any

from core.config_view import MemoryServiceConfig


class MemoryBackend(ABC):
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

    @abstractmethod
    async def add(self, conversation_id: str, role: str, content: str, metadata: dict[str, Any] | None = None):
        ...

    @abstractmethod
    async def search(self, conversation_id: str, query: str, top_k: int = 5, source_type: str | None = None) -> list[str]:
        ...

    @abstractmethod
    async def close(self):
        ...

    @abstractmethod
    async def health_check(self) -> bool:
        ...

    @abstractmethod
    async def get_stats(self) -> dict:
        ...

    @abstractmethod
    async def search_adaptive(self, conversation_id: str, query: str, effort: str = "low") -> list[str]:
        ...

    async def search_by_entity(self, query: str, conversation_id: str = "", top_k: int = 5) -> list[str]:
        return []

    async def get_conversation_ids(self) -> list[dict[str, Any]]:
        return []

    async def list_memories(self, conversation_id: str | None = None, page: int = 1, page_size: int = 20, keyword: str | None = None, role: str | None = None, sort_order: str = "desc") -> dict:
        return {"items": [], "total": 0, "page": page, "page_size": page_size}

    async def delete_memory(self, memory_id: str) -> bool:
        return False

    async def update_memory(self, memory_id: str, new_content: str) -> bool:
        return False

    # ── 人格记忆（可选能力，由 supports_personality 控制） ──────
    async def get_personality_text(self, user_id: str = "") -> str:
        return ""

    async def _append_user_fact(self, user_id: str, user_name: str, content: str) -> None:
        """追加用户事实（人格记忆后端覆写此方法）。"""

    def export_all(self) -> list[dict[str, Any]]:
        return []



