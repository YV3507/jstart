# base/config_views/service_configs.py

from base.config_view_base import ConfigViewBase


class LLMServiceConfig(ConfigViewBase):
    _FIELD_NAMES = [
        "llm_api_key", "llm_api_base", "llm_timeout",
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
    ]


class CommonMemoryConfig(ConfigViewBase):
    _FIELD_NAMES = [
        "dashscope_api_key", "dashscope_embedding_base_url",
        "dashscope_embedding_model", "dashscope_embedding_dimensions",
        "memory_backend", "enable_long_term_memory",
        "embedding_cache_size", "embedding_cache_ttl",
        "memory_search_recent_exclude_seconds",
        "rag_enable_rerank", "rag_simple_top_k", "rag_medium_top_k",
        "rag_deep_top_k",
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
    _FIELD_NAMES = [
        "dashscope_api_key", "dashscope_embedding_base_url",
        "dashscope_embedding_model", "dashscope_embedding_dimensions",
        "memory_backend", "enable_long_term_memory",
        "embedding_cache_size", "embedding_cache_ttl",
        "memory_search_recent_exclude_seconds",
        "rag_enable_rerank", "rag_simple_top_k", "rag_medium_top_k",
        "rag_deep_top_k",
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
    _FIELD_NAMES = [
        "dashscope_api_key", "dashscope_embedding_base_url",
        "dashscope_embedding_model", "dashscope_embedding_dimensions",
        "memory_backend", "enable_long_term_memory",
        "embedding_cache_size", "embedding_cache_ttl",
        "memory_search_recent_exclude_seconds",
        "rag_enable_rerank", "rag_simple_top_k", "rag_medium_top_k",
        "rag_deep_top_k",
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
    ]


class MemoryServiceConfig(ConfigViewBase):
    _FIELD_NAMES = [
        "dashscope_api_key", "dashscope_embedding_base_url",
        "dashscope_embedding_model", "dashscope_embedding_dimensions",
        "memory_backend", "enable_long_term_memory",
        "embedding_cache_size", "embedding_cache_ttl",
        "memory_search_recent_exclude_seconds",
        "rag_enable_rerank", "rag_simple_top_k", "rag_medium_top_k",
        "rag_deep_top_k",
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
    _FIELD_NAMES = [
        "baidu_ocr_api_key", "baidu_ocr_secret_key",
        "baidu_ocr_url", "baidu_ocr_language_type",
        "baidu_ocr_detect_direction",
    ]


class AuditServiceConfig(ConfigViewBase):
    _FIELD_NAMES = [
        "baidu_audit_api_key", "baidu_audit_secret_key",
        "content_blacklist", "audit_blacklist_mask",
        "text_censor_url", "audit_suspicious_action",
    ]


class ImageCaptionServiceConfig(ConfigViewBase):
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
    ]


class AgentServiceConfig(ConfigViewBase):
    _FIELD_NAMES = [
        "llm_api_key", "llm_api_base", "llm_timeout",
        "llm_model", "deepseek_reasoner_model",
        "system_prompt",
        "enable_agent", "agent_enable_complexity",
        "agent_max_iterations", "agent_timeout", "agent_tool_model",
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
        "agent_tool_timeout", "warm_cache_chars_threshold",
        "water_level_green_ratio", "water_level_yellow_ratio",
        "context_window_size",
        "auto_compact_pct", "compaction_backoff_limit",
        "compaction_keep_msgs",
        "default_max_result_chars", "cumulative_offload_threshold",
        "agent_history_max_msgs",
        "compression_summary_model", "compression_summary_temperature",
    ]
