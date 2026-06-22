# base/config_views/system_configs.py

from base.config_view_base import ConfigViewBase


class EntryConfig(ConfigViewBase):
    _FIELD_NAMES = [
        "admin_ids", "system_prompt",
        "log_level", "log_format", "content_blacklist",
        "host", "port", "command_start",
    ]


class HandlerConfig(ConfigViewBase):
    _FIELD_NAMES = [
        "admin_ids",
        "enable_agent", "agent_enable_complexity",
        "agent_max_iterations", "agent_timeout", "agent_tool_model",
        "message_dedup_maxsize", "message_dedup_ttl", "command_start",
        "ratelimit_message", "input_audit_reject_message",
        "injection_reject_message",
        "enable_context_security_scan", "context_security_scan_interval",
        "context_security_action", "context_security_reject_message",
        "output_audit_fail_message",
        "allowed_group_ids", "allowed_friend_ids",
        "private_chat_list_mode",
        "poke_response_enable", "poke_response_mode",
        "poke_response_message",
        "enable_auto_collect_meme", "enable_auto_learn_mface",
        "meme_list_page_size",
        "enable_auto_blacklist", "auto_blacklist_threshold",
        "auto_blacklist_notify_message",
    ]


class MessageContextConfig(ConfigViewBase):
    _FIELD_NAMES = [
        "llm_api_key", "llm_api_base", "llm_timeout",
        "llm_model", "deepseek_reasoner_model",
        "system_prompt",
        "enable_agent", "agent_enable_complexity",
        "agent_max_iterations", "agent_timeout", "agent_tool_model",
        "enable_long_term_memory", "long_term_memory_top_k",
        "agent_memory_trunc_single", "agent_memory_trunc_total",
        "rag_enable_rerank",
        "blacklist_user_ids", "allowed_friend_ids", "allowed_group_ids",
        "private_chat_list_mode",
        "enable_keyword_trigger", "keyword_at_priority", "keyword_list",
        "keyword_match_mode",
        "enable_reply_context", "enable_forward_context",
        "enable_vision", "enable_input_audit", "enable_output_audit",
        "enable_mermaid_render", "mermaid_render_service",
        "mermaid_cache_dir", "mermaid_render_timeout",
    ]


class ContextManagerConfig(ConfigViewBase):
    _FIELD_NAMES = [
        "context_max_turns", "context_expire_time",
        "context_max_conversations",
        "short_term_memory_summary_concurrency",
        "short_term_memory_summary_threshold",
        "short_term_memory_summary_model",
        "short_term_memory_summary_temperature",
        "short_term_memory_summary_prompt",
        "agent_history_max_msgs",
    ]


class ContextConfig(ConfigViewBase):
    _FIELD_NAMES = [
        "parse_cache_size", "parse_cache_ttl",
        "max_context_length", "reply_max_depth",
        "enable_reply_context", "enable_forward_context",
        "enable_meme_decision",
        "forward_threshold", "max_message_length",
        "enable_mermaid_render", "mermaid_cache_dir",
    ]


class SecurityScanConfig(ConfigViewBase):
    _FIELD_NAMES = [
        "enable_context_security_scan",
        "context_security_scan_message_count",
        "context_security_scan_prompt",
        "context_security_scan_model",
    ]


class NetworkConfig(ConfigViewBase):
    _FIELD_NAMES = [
        "rerank_api_key", "rerank_api_url", "rerank_model",
        "global_ratelimit_enable", "global_ratelimit_window",
        "global_ratelimit_requests",
        "enable_ratelimit", "admin_ratelimit_exemption",
        "admin_ids", "ratelimit_window", "ratelimit_max_requests",
        "rag_enable_rerank", "rerank_top_k",
        "image_download_concurrency", "ocr_concurrency",
        "one_bot_api_base",
        "aliyun_iqs_api_key", "aliyun_iqs_endpoint",
        "aliyun_iqs_engine_type",
        "web_search_request_timeout", "web_search_max_results",
        "container_host_home_map", "meme_storage_path",
    ]


class WeChatConfig(ConfigViewBase):
    """微信桥接配置。"""
    _FIELD_NAMES = [
        "wechat_enable", "wechat_allow_users", "wechat_rate_limit",
        "wechat_fake_qq_base", "wechat_degrade_mode",
        "wechat_meme_db_path", "wechat_heartbeat_interval",
        "wechat_heartbeat_message", "wechat_max_no_reply_heartbeats",
    ]


class ToolConfig(ConfigViewBase):
    _FIELD_NAMES = [
        "enable_web_search", "enable_search_memory",
        "enable_query_oni_wiki", "enable_oni_rag_search",
        "enable_get_system_time", "enable_fetch_url",
        "web_search_api_type", "web_search_max_results",
        "web_search_user_agent", "web_search_request_timeout",
        "brave_search_api_key", "tavily_api_key",
        "tavily_search_depth", "tavily_include_domains",
        "tavily_exclude_domains", "tavily_search_country",
        "web_search_total_budget", "web_search_max_content_len",
        "long_term_memory_top_k",
        "agent_memory_trunc_single", "agent_memory_trunc_total",
    ]


class WebUIConfig(ConfigViewBase):
    _FIELD_NAMES = [
        "llm_api_key", "llm_api_base", "llm_timeout",
        "llm_model", "deepseek_reasoner_model",
        "admin_ids",
        "dashscope_api_key", "dashscope_embedding_base_url",
        "dashscope_embedding_model", "dashscope_embedding_dimensions",
        "baidu_ocr_api_key", "baidu_ocr_secret_key",
        "rerank_api_key", "rerank_api_url", "rerank_model",
        "webui_secret_key", "webui_token_expire_hours",
        "webui_password", "webui_max_login_attempts",
        "webui_cors_origins", "webui_enabled", "webui_mount_path",
        "webui_enable_docs", "meme_storage_path",
    ]
