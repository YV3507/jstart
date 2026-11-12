# base/config_views/service_configs.py
"""
服务配置视图（Service ConfigViews）。

每个核心服务对应一个 ConfigView 类，声明自身所需的配置字段列表。
_FIELD_NAMES 中的字段名与 config/fields/*.py 中的常量名（小写）对应，
通过 ConfigViewBase.from_global() 自动从全局 Settings 映射。

设计原则：
  - 接口隔离：每个 ConfigView 只声明本服务需要的字段，不暴露无关配置
  - 零样板：只需声明 _FIELD_NAMES 列表，无需编写任何映射逻辑
  - 热重载友好：_get_cfg() 每次调用都重新 from_global() 获取最新值

使用方式：
    cfg = LLMServiceConfig.from_global()
    value = cfg.llm_api_key  # 通过 __getattr__ 代理到 _values 字典

关联文档：
  - ConfigView 基类：base/config_view_base.py
  - Configurable 混入类：base/configurable.py
  - 系统配置视图：base/config_views/system_configs.py
  - 架构文档：docs/architecture.md#24-配置管理与热重载
"""

from base.config_view_base import ConfigViewBase


class LLMServiceConfig(ConfigViewBase):
    """LLM 服务配置视图。

    用于 core/services/llm.py，控制 LLM API 连接、路由评估、缓存监控等。
    """
    _FIELD_NAMES = [
        "llm_api_key", "llm_api_base", "llm_model", "llm_timeout",
        "agent_tool_model", "enable_adaptive_routing",
        "unified_routing_prompt_template", "routing_retries",
        "routing_model", "routing_temperature", "routing_max_tokens",
        "routing_timeout", "routing_fallback_action",
        "enable_deepseek_message", "deepseek_message",
        "llm_http_max_connections", "llm_http_max_keepalive_connections",
        "llm_http_keepalive_expiry",
        "enable_cache_monitor", "enable_cache_hit_warning",
        "enable_cache_system_prompt_warning",
        "cache_hit_rate_threshold", "cache_hit_streak_limit",
        "enable_mermaid_render", "mermaid_render_service",
        "mermaid_cache_dir", "mermaid_render_timeout",
        # Effort 级别系统
        "effort_low_model", "effort_low_max_tokens",
        "effort_low_temperature", "effort_low_memory_top_k",
        "effort_low_enable_query_rewrite", "effort_low_enable_ai_retrieval",
        "effort_medium_model", "effort_medium_max_tokens",
        "effort_medium_temperature", "effort_medium_memory_top_k",
        "effort_medium_enable_query_rewrite", "effort_medium_enable_ai_retrieval",
        "effort_high_model", "effort_high_max_tokens",
        "effort_high_temperature", "effort_high_memory_top_k",
        "effort_high_enable_query_rewrite", "effort_high_enable_ai_retrieval",
        "effort_adjust_cooldown", "effort_adjust_max_level",
        # Token 预算控制
        "context_window_size",
    ]


class CommonMemoryConfig(ConfigViewBase):
    """记忆服务公共配置视图。

    作为 FileMemoryConfig、ChromaMemoryConfig、MemoryServiceConfig 的共享基类，
    包含 DashScope 嵌入、RAG 检索、记忆排序等公共字段。
    """
    _FIELD_NAMES = [
        "dashscope_api_key", "dashscope_embedding_base_url",
        "dashscope_embedding_model", "dashscope_embedding_dimensions",
        "memory_backend", "enable_long_term_memory",
        "embedding_cache_size", "embedding_cache_ttl",
        "memory_search_recent_exclude_seconds",
        "rag_enable_rerank",
        "effort_low_memory_top_k", "effort_medium_memory_top_k", "effort_high_memory_top_k",
        "rag_enable_multi_recall", "rag_multi_recall_topk_list",
        "memory_rank_weight_sim", "memory_rank_weight_time",
        "memory_rank_weight_importance", "memory_rank_weight_access",
        "memory_rank_role_bonus",
        "memory_summary_enable", "memory_summary_interval",
        "memory_summary_batch_size", "memory_summary_max_age",
        "memory_summary_model", "memory_summary_temperature",
        "memory_summary_prompt", "memory_summary_task_pause",
        "memory_narrative_summary_enable",
        "memory_narrative_summary_prompt",
        "memory_entity_extraction_enable",
        "memory_entity_extraction_prompt",
    ]


class FileMemoryConfig(ConfigViewBase):
    """文件记忆后端配置视图。

    用于 memory/file_backend.py，包含 SQLite FTS 路径、查询重写、备份等专属配置。
    继承 CommonMemoryConfig 的所有字段。
    """
    _FIELD_NAMES = [
        "dashscope_api_key", "dashscope_embedding_base_url",
        "dashscope_embedding_model", "dashscope_embedding_dimensions",
        "memory_backend", "enable_long_term_memory",
        "embedding_cache_size", "embedding_cache_ttl",
        "memory_search_recent_exclude_seconds",
        "rag_enable_rerank",
        "effort_low_memory_top_k", "effort_medium_memory_top_k", "effort_high_memory_top_k",
        "rag_enable_multi_recall", "rag_multi_recall_topk_list",
        "memory_rank_weight_sim", "memory_rank_weight_time",
        "memory_rank_weight_importance", "memory_rank_weight_access",
        "memory_rank_role_bonus",
        "memory_summary_enable", "memory_summary_interval",
        "memory_summary_batch_size", "memory_summary_max_age",
        "memory_summary_model", "memory_summary_temperature",
        "memory_summary_prompt", "memory_summary_task_pause",
        "memory_narrative_summary_enable",
        "memory_narrative_summary_prompt",
        "memory_entity_extraction_enable",
        "memory_entity_extraction_prompt",
        "file_memory_log_dir", "file_memory_db_path",
        "file_memory_personality_dir",
        "file_memory_personality_retention_days",
        "file_memory_enhanced_search",
        "file_memory_fts_fetch_candidates",
        "file_memory_query_rewrite_enable",
        "file_memory_query_rewrite_model",
        "file_memory_query_rewrite_variants",
        "file_memory_query_rewrite_temperature",
        "file_memory_query_rewrite_max_tokens",
        "file_memory_query_rewrite_prompt",
        "file_memory_auto_backup", "file_memory_backup_count",
        "file_memory_backup_interval",
        "file_memory_sqlite_maintenance_enable",
        "file_memory_log_retention_weeks",
        "file_memory_reconciliation_interval",
        "file_memory_reconciliation_max_scan",
        "sqlite_cache_size_kb", "sqlite_temp_store",
    ]


class ChromaMemoryConfig(ConfigViewBase):
    """ChromaDB 记忆后端配置视图。

    用于 memory/chroma_backend.py，包含 ChromaDB 连接和持久化路径配置。
    继承 CommonMemoryConfig 的所有字段。
    """
    _FIELD_NAMES = [
        "dashscope_api_key", "dashscope_embedding_base_url",
        "dashscope_embedding_model", "dashscope_embedding_dimensions",
        "memory_backend", "enable_long_term_memory",
        "embedding_cache_size", "embedding_cache_ttl",
        "memory_search_recent_exclude_seconds",
        "rag_enable_rerank",
        "effort_low_memory_top_k", "effort_medium_memory_top_k", "effort_high_memory_top_k",
        "rag_enable_multi_recall", "rag_multi_recall_topk_list",
        "memory_rank_weight_sim", "memory_rank_weight_time",
        "memory_rank_weight_importance", "memory_rank_weight_access",
        "memory_rank_role_bonus",
        "memory_summary_enable", "memory_summary_interval",
        "memory_summary_batch_size",
        "memory_summary_model", "memory_summary_temperature",
        "memory_summary_prompt", "memory_summary_task_pause",
        "memory_narrative_summary_enable",
        "memory_narrative_summary_prompt",
        "memory_entity_extraction_enable",
        "memory_entity_extraction_prompt",
        "chromadb_host", "chromadb_port", "long_term_memory_path",
    ]


class MemoryServiceConfig(ConfigViewBase):
    """记忆门面服务配置视图。

    用于 core/services/memory.py（门面模式），聚合所有后端的配置。
    包含 FileMemory 和 ChromaDB 两套后端的全部配置字段。
    """
    _FIELD_NAMES = [
        "dashscope_api_key", "dashscope_embedding_base_url",
        "dashscope_embedding_model", "dashscope_embedding_dimensions",
        "memory_backend", "enable_long_term_memory",
        "embedding_cache_size", "embedding_cache_ttl",
        "memory_search_recent_exclude_seconds",
        "rag_enable_rerank",
        "effort_low_memory_top_k", "effort_medium_memory_top_k", "effort_high_memory_top_k",
        "rag_enable_multi_recall", "rag_multi_recall_topk_list",
        "memory_rank_weight_sim", "memory_rank_weight_time",
        "memory_rank_weight_importance", "memory_rank_weight_access",
        "memory_rank_role_bonus",
        "memory_summary_enable", "memory_summary_interval",
        "memory_summary_batch_size", "memory_summary_max_age",
        "memory_summary_model", "memory_summary_temperature",
        "memory_summary_prompt", "memory_summary_task_pause",
        "memory_narrative_summary_enable",
        "memory_narrative_summary_prompt",
        "memory_entity_extraction_enable",
        "memory_entity_extraction_prompt",
        "chromadb_host", "chromadb_port", "long_term_memory_path",
        "file_memory_log_dir", "file_memory_db_path",
        "file_memory_personality_dir",
        "file_memory_personality_retention_days",
        "file_memory_enhanced_search",
        "file_memory_fts_fetch_candidates",
        "file_memory_query_rewrite_enable",
        "file_memory_query_rewrite_model",
        "file_memory_query_rewrite_variants",
        "file_memory_query_rewrite_temperature",
        "file_memory_query_rewrite_max_tokens",
        "file_memory_query_rewrite_prompt",
        "file_memory_auto_backup", "file_memory_backup_count",
        "file_memory_backup_interval",
        "file_memory_sqlite_maintenance_enable",
        "file_memory_log_retention_weeks",
        "file_memory_reconciliation_interval",
        "file_memory_reconciliation_max_scan",
        "sqlite_cache_size_kb", "sqlite_temp_store",
    ]


class OCRServiceConfig(ConfigViewBase):
    """OCR 服务配置视图。

    用于 core/services/ocr.py，控制百度云 OCR 的 API 连接和识别参数。
    """
    _FIELD_NAMES = [
        "baidu_ocr_api_key", "baidu_ocr_secret_key",
        "baidu_ocr_url", "baidu_ocr_language_type",
        "baidu_ocr_detect_direction",
    ]


class AuditServiceConfig(ConfigViewBase):
    """内容审核服务配置视图。

    用于 core/services/audit.py，控制百度云文本审核和本地黑名单。
    """
    _FIELD_NAMES = [
        "baidu_audit_api_key", "baidu_audit_secret_key",
        "content_blacklist", "audit_blacklist_mask",
        "text_censor_url", "audit_suspicious_action",
    ]


class ImageCaptionServiceConfig(ConfigViewBase):
    """图像描述服务配置视图。

    用于 core/services/image_caption.py 和 utils/media/image_caption/，
    控制各 Provider（百度/阿里/自定义）的连接参数。
    """
    _FIELD_NAMES = [
        "dashscope_api_key", "dashscope_embedding_base_url",
        "dashscope_embedding_model", "dashscope_embedding_dimensions",
        "baidu_ocr_api_key", "baidu_ocr_secret_key",
        "baidu_image_caption_api_key",
        "baidu_image_caption_secret_key",
        "image_caption_provider",
        "aliyun_image_caption_app_id",
        "aliyun_image_caption_api_key",
        "aliyun_image_caption_timeout",
        "baidu_image_caption_timeout",
        "custom_image_caption_url",
        "custom_image_caption_key",
        "custom_image_caption_model",
        "custom_image_caption_timeout",
    ]


class AgentServiceConfig(ConfigViewBase):
    """Agent 服务配置视图。

    用于 core/services/agent.py，控制 Agent 模式开关、工具调用、
    上下文压缩、缓存预热和工具结果卸载等策略。
    """
    _FIELD_NAMES = [
        "llm_api_key", "llm_api_base", "llm_timeout",
        "llm_model", "deepseek_reasoner_model",
        "system_prompt",
        "enable_agent", "enable_agent_routing",
        "agent_max_iterations", "agent_timeout", "agent_tool_model",
        "effort_adjust_cooldown", "effort_adjust_max_level",
        "enable_web_search", "web_search_api_type",
        "web_search_max_results", "web_search_user_agent",
        "web_search_request_timeout",
        "brave_search_api_key", "tavily_api_key",
        "tavily_search_depth", "tavily_include_domains",
        "tavily_exclude_domains", "tavily_search_country",
        "web_search_total_budget", "web_search_max_content_len",
        "enable_long_term_memory", "long_term_memory_top_k",
        "agent_memory_trunc_single", "agent_memory_trunc_total",
        "rag_enable_rerank",
        # Effort 级别系统
        "effort_low_model", "effort_low_max_tokens",
        "effort_low_temperature", "effort_low_memory_top_k",
        "effort_low_enable_query_rewrite", "effort_low_enable_ai_retrieval",
        "effort_medium_model", "effort_medium_max_tokens",
        "effort_medium_temperature", "effort_medium_memory_top_k",
        "effort_medium_enable_query_rewrite", "effort_medium_enable_ai_retrieval",
        "effort_high_model", "effort_high_max_tokens",
        "effort_high_temperature", "effort_high_memory_top_k",
        "effort_high_enable_query_rewrite", "effort_high_enable_ai_retrieval",
        "agent_tool_timeout", "warm_cache_chars_threshold",
        "water_level_green_ratio", "water_level_yellow_ratio",
        "context_window_size",
        "auto_compact_pct", "compaction_backoff_limit",
        "compaction_keep_msgs",
        "default_max_result_chars", "cumulative_offload_threshold",
        "agent_history_max_msgs",
        "compression_summary_model", "compression_summary_temperature",
        # 插件系统（插件位置固定在 core/plugins/builtin/，无目录配置项）
        "enable_plugin_system",
        "plugin_enable_list", "plugin_disable_list",
        "plugin_hook_timeout",
    ]
