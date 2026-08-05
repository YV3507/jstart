# core/tools/search_memory.py
"""
长期记忆检索工具 — SearchMemoryTool。

职责：
  允许 Agent 在对话中检索长期记忆中的相关信息。
  支持按会话限定检索和跨会话全局检索两种模式。

检索策略：
  1. 精确实体检索（如有 entity 参数）：通过实体关系图谱精确匹配
  2. 语义检索（无 entity）：使用 adaptive_search 根据问题复杂度动态调整 top_k
  3. 结果混合去重：合并实体检索和语义检索的结果，按添加先后去重

关联文档：
  - 工具基类：core/tools/base.py
  - 记忆服务：core/services/memory.py
  - RTK 裁剪：core/tools/rtk_filter.py
"""

from base.config_view_base import get_config_view
from base.service_registry import Services
from core.config_view import ToolConfig
from core.tools.base import BaseTool
from utils.infra.logger import logger


def _get_cfg() -> ToolConfig:
    return get_config_view(ToolConfig)

class SearchMemoryTool(BaseTool):
    """长期记忆检索工具。

    允许 Agent 在对话中检索相关记忆，支持按会话限定和跨会话全局检索。
    也可通过 entity 参数进行精确实体知识检索。
    """

    name = "search_memory"
    description = "从长期记忆中检索与问题相关的信息，包括文本和图片描述。当需要回忆之前的内容时使用。支持跨会话检索（global_search=True）和精确实体知识检索（entity参数）。"
    parameters = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "用于检索的查询语句，应尽可能具体，例如‘关于番茄病害的笔记’或‘之前那张红色跑车照片的描述’"
            },
            "conversation_id": {
                "type": "string",
                "description": "会话ID，用于限定检索范围（自动注入，无需用户提供）"
            },
            "global_search": {
                "type": "boolean",
                "description": "是否跨所有会话检索（默认 false，仅搜索当前会话）",
                "default": False
            },
            "entity": {
                "type": "string",
                "description": "指定实体名称进行精确知识检索（如'小明'），查找与该实体相关的关系信息。支持人名、地点等。"
            },
            "source_type": {
                "type": "string",
                "enum": ["message", "image_description", "summary"],
                "description": "过滤来源类型：message（文字消息）、image_description（图片描述）、summary（摘要）"
            }
        },
        "required": ["query", "conversation_id"]
    }

    @property
    def requires_conversation_id(self) -> bool:  # type: ignore[override]
        return True

    async def execute(self, query: str, conversation_id: str, global_search: bool = False, entity: str | None = None, source_type: str | None = None, **kwargs) -> str:  # type: ignore[override]
        """
        执行记忆检索，返回格式化的文本结果。

        Args:
            query: 用于检索的查询语句
            conversation_id: 会话ID，用于限定检索范围
            global_search: 是否跨所有会话检索
            entity: 指定实体名称进行精确知识检索
            source_type: 过滤来源类型
            **kwargs: 其他参数（保留）

        Returns:
            str: 检索结果的格式化文本，或错误信息
        """
        try:
            memory_service = Services.memory()
            if memory_service is None:
                return "记忆服务暂不可用，请稍后再试。"
            cfg = _get_cfg()
            effective_cid = "*" if global_search else conversation_id

            entity_docs = []
            if entity and memory_service.supports_entity_extraction:  # type: ignore[attr-defined]
                try:
                    entity_docs = await memory_service.search_by_entity(entity, effective_cid)
                except Exception as e:
                    # 实体检索失败不应阻断语义检索，但需要记录日志便于排查
                    logger.warning(f"实体检索失败 (entity={entity}): {e}")
                    entity_docs = []

            if source_type:
                try:
                    fts_docs = await memory_service.search(effective_cid, query, top_k=cfg.long_term_memory_top_k, source_type=source_type)
                except Exception:
                    fts_docs = await memory_service.search_adaptive(effective_cid, query, effort="medium")
            else:
                cfg_tool = _get_cfg()
                if getattr(cfg_tool, "enable_ai_retrieval", False):
                    # 使用 AI 增强检索
                    from memory.ai_retrieval import AIRetrievalGateway
                    llm_service = Services.llm()
                    if llm_service:
                        gateway = AIRetrievalGateway(llm_service)
                        plan = await gateway.analyze_context([], query, cfg_tool)
                        all_docs = set()
                        for q in plan.search_queries[:3]:
                            docs = await memory_service.search_adaptive(effective_cid, q, effort="medium")
                            all_docs.update(docs)
                        scored = await gateway.judge_relevance(query, list(all_docs), cfg_tool)
                        threshold = getattr(cfg_tool, "ai_retrieval_relevance_threshold", 0.3)
                        fts_docs = [doc for doc, score in scored if score >= threshold]
                    else:
                        fts_docs = await memory_service.search_adaptive(effective_cid, query, effort="medium")
                else:
                    fts_docs = await memory_service.search_adaptive(effective_cid, query, effort="medium")

            all_docs = list(dict.fromkeys(entity_docs + fts_docs))
            if not all_docs:
                return "未找到相关记忆。"
            formatted = []
            for i, doc in enumerate(all_docs, 1):
                truncated = doc[:cfg.agent_memory_trunc_single] + "..." if len(doc) > cfg.agent_memory_trunc_single else doc
                formatted.append(f"{i}. {truncated}")
            result = "相关记忆：\n" + "\n".join(formatted)
            if len(result) > cfg.agent_memory_trunc_total:
                result = result[:cfg.agent_memory_trunc_total] + "..."
            return result
        except Exception as e:
            logger.error(f"search_memory 工具执行失败: {e}")
            return "记忆检索服务暂时不可用，请稍后再试。"
