# memory/__init__.py
"""
记忆后端实现包

将长期记忆的多种后端实现从 core/services/ 迁移至此，统一管理。
core/services/memory.py 中的 MemoryService 门面根据配置自动选择后端。

包含模块：
  base.py              → MemoryBackend 抽象基类 + 共享工具函数
  chroma_backend.py    → ChromaDB 向量检索后端（可选，依赖 chromadb 包）
  file_backend.py      → 文件记忆后端（JSONL + SQLite FTS5，默认）
  file_utils.py        → 搜索增强 / 重要性评分 / 事实提取工具
  file_personality.py  → 人格文件生成 + 实体图谱提取 mixin
  file_maintenance.py  → 摘要循环 / 备份 / SQLite 维护 mixin
  file_admin.py        → 管理接口 / 记忆查询与删除
"""
