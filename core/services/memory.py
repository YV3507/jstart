# core/services/memory.py
"""
记忆服务门面

职责：
  作为 core/services/ 中唯一的记忆模块入口，根据配置动态选择后端实现，
  将调用委托给 memory/ 下的具体后端。

设计模式：
  - 门面模式（Facade）：统一接口，隐藏后端选择的复杂性
  - 策略模式（Strategy）：通过 memory_backend 配置切换不同后端
  - 接口隔离：继承 interfaces.MemoryService Protocol 的接口

后端切换：
  - memory_backend == "file"（默认）：使用 FileMemoryBackend
  - memory_backend == "chromadb"：使用 ChromaMemoryBackend

所有后端实现在 memory/ 中：
  - memory/base.py              → MemoryBackend 抽象基类
  - memory/chroma_backend.py    → ChromaMemoryBackend
  - memory/file_backend.py      → FileMemoryBackend
  - memory/file_personality.py  → FilePersonalityMixin
  - memory/file_maintenance.py  → FileMaintenanceMixin
  - memory/file_utils.py        → 搜索/工具函数
"""

from typing import Any

from base.configurable import Configurable
from core.config_view import MemoryServiceConfig
from utils.infra.logger import logger
from utils.network.rerank import rerank_documents


class MemoryService(Configurable):
    """
    记忆服务门面：统一接口，自动选择后端。

    使用方式：
        service = MemoryService(cfg=config)
        await service.add("conv_001", "user", "你好")
        results = await service.search("conv_001", "你好")
    """

    _config_cls = MemoryServiceConfig

    _VALID_BACKENDS = frozenset({"file", "chromadb"})

    def __init__(self, cfg: MemoryServiceConfig | None = None):
        super().__init__(cfg)
        _cfg = cfg or MemoryServiceConfig.from_global()
        self._backend = None

        if _cfg.memory_backend == "file":
            self._create_file_backend(_cfg)
        elif _cfg.memory_backend == "chromadb":
            self._create_chroma_backend(_cfg)
        else:
            raise ValueError(
                f"未知的记忆后端 '{_cfg.memory_backend}'，"
                f"可选: {', '.join(sorted(self._VALID_BACKENDS))}"
            )

    def _create_file_backend(self, _cfg: MemoryServiceConfig):
        from memory.file_backend import FileMemoryBackend
        self._backend = FileMemoryBackend(
            log_dir=_cfg.file_memory_log_dir,
            db_path=_cfg.file_memory_db_path,
            cfg=_cfg,
        )
        logger.debug("MemoryService 使用文件后端")

    def _create_chroma_backend(self, _cfg: MemoryServiceConfig):
        from memory.chroma_backend import ChromaMemoryBackend
        self._backend = ChromaMemoryBackend(
            db_path=_cfg.long_term_memory_path,
            cfg=_cfg,
        )
        logger.debug("MemoryService 使用 ChromaDB 后端")

    # ── 特性能力代理 ─────────────────────────────────────────────
    @property
    def supports_personality(self) -> bool:
        """后端是否支持人设（personality）能力。"""
        return bool(self._backend and self._backend.supports_personality)

    @property
    def supports_entity_extraction(self) -> bool:
        """后端是否支持实体提取与关系检索。"""
        return bool(self._backend and self._backend.supports_entity_extraction)

    @property
    def supports_export(self) -> bool:
        """后端是否支持导出全部记忆。"""
        return bool(self._backend and self._backend.supports_export)

    async def add(self, conversation_id: str, role: str, content: str, metadata: dict[str, Any] | None = None):
        """添加一条记忆记录（委托给当前后端）。"""
        if self._backend:
            await self._backend.add(conversation_id, role, content, metadata)  # type: ignore[arg-type]

    async def search(self, conversation_id: str, query: str, top_k: int = 5, source_type: str | None = None) -> list[str]:
        """按关键词检索记忆（委托给当前后端）。"""
        if not self._backend:
            return []
        return await self._backend.search(conversation_id, query, top_k, source_type)

    async def search_adaptive(self, conversation_id: str, query: str, effort: str = "low") -> list[str]:
        """自适应语义检索；effort=high 且开启重排序时对结果做 rerank。"""
        if not self._backend:
            return []
        cfg = self._get_cfg()
        if not cfg.enable_long_term_memory:
            return []

        documents = await self._backend.search_adaptive(conversation_id, query, effort)

        if cfg.rag_enable_rerank and documents and effort == "high":
            documents = await rerank_documents(query, documents)

        return documents

    async def search_by_entity(self, query: str, conversation_id: str = "", top_k: int = 5) -> list[str]:
        """按实体名称进行精确关系检索（委托给当前后端）。"""
        if not self._backend:
            return []
        return await self._backend.search_by_entity(query, conversation_id, top_k)

    async def close(self):
        """关闭后端资源（如数据库连接、向量库）。"""
        if self._backend:
            await self._backend.close()

    async def health_check(self) -> bool:
        """检查后端健康状态。"""
        if not self._backend:
            return False
        return await self._backend.health_check()

    async def get_stats(self) -> dict:
        """获取后端统计信息（如已索引记忆数）。"""
        if not self._backend:
            return {"backend": "none", "total_indexed": 0}
        return await self._backend.get_stats()

    async def count(self) -> int:
        """统计记忆总条数。"""
        if not self._backend:
            return 0
        return await self._backend.count()

    async def get_conversation_ids(self) -> list[dict[str, Any]]:
        """获取所有会话 ID 及其统计信息（委托给当前后端）。"""
        if not self._backend:
            return []
        return await self._backend.get_conversation_ids()

    async def list_memories(self, conversation_id: str | None = None, page: int = 1, page_size: int = 20, keyword: str | None = None, role: str | None = None, sort_order: str = "desc") -> dict:
        """分页列出记忆，支持按会话/关键词/角色过滤与排序（委托给当前后端）。"""
        if not self._backend:
            return {"items": [], "total": 0, "page": page, "page_size": page_size}
        return await self._backend.list_memories(conversation_id, page, page_size, keyword, role, sort_order)

    async def delete_memory(self, memory_id: str) -> bool:
        """按 ID 删除记忆（委托给当前后端）。"""
        if not self._backend:
            return False
        return await self._backend.delete_memory(memory_id)

    async def update_memory(self, memory_id: str, new_content: str) -> bool:
        """按 ID 更新记忆内容（委托给当前后端）。"""
        if not self._backend:
            return False
        return await self._backend.update_memory(memory_id, new_content)

    async def get_personality_text(self, user_id: str = "") -> str:
        """获取用户的人设描述文本（后端不支持时返回空字符串）。"""
        if not self._backend or not self._backend.supports_personality:
            return ""
        return await self._backend.get_personality_text(user_id)

    async def append_user_fact(self, user_id: str, user_name: str, content: str) -> None:
        """为用户追加一条事实记录（后端不支持时静默跳过）。"""
        if not self._backend or not self._backend.supports_personality:
            return
        await self._backend._append_user_fact(user_id, user_name, content)

    def export_all(self) -> list[dict[str, Any]]:
        """导出全部记忆记录（用于备份/迁移，后端不支持时返回空列表）。"""
        if not self._backend or not self._backend.supports_export:
            return []
        return self._backend.export_all()
