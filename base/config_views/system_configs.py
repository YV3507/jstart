# base/config_views/system_configs.py
"""
系统配置视图（System ConfigViews）。

定义基础设施和编排层的配置视图，与服务层 ConfigView 分开管理。
每个 ConfigView 对应一个非服务模块的配置需求。

设计原则：
  - 接口隔离：每个 ConfigView 只包含对应模块需要的字段
  - 与 service_configs.py 互补：服务相关配置在 service_configs.py 中定义

关联文档：
  - 服务配置视图：base/config_views/service_configs.py
  - ConfigView 基类：base/config_view_base.py
  - 架构文档：docs/architecture.md#24-配置管理与热重载
"""

from base.config_view_base import ConfigViewBase


class OneBotConfig(ConfigViewBase):
    """OneBot 适配器配置视图。

    用于 adapters/onebot_v11/ 下的消息模型转换和 Bot 适配，
    控制适配器运行模式（standard / napcat）及其行为差异。
    """
    _FIELD_NAMES = [
        "one_bot_adapter_mode",
    ]


class EntryConfig(ConfigViewBase):
    """入口配置视图。

    用于 bot.py 和 config/logging_config.py，
    控制启动参数、日志设置和基础设施配置（需重启生效）。
    """
    _FIELD_NAMES = [
        "admin_ids", "system_prompt",
        "log_level", "log_format", "content_blacklist",
        "host", "port", "command_start",
    ]


class HandlerConfig(ConfigViewBase):
    """事件处理器配置视图。

    用于 handlers/ 和 commands/ 目录下的纯函数处理器，
    控制权限、限流、注入拦截、表情包收集等行为。
    """
    _FIELD_NAMES = [
        "admin_ids",
        "enable_agent", "enable_agent_routing",
        "agent_max_iterations", "agent_timeout", "agent_tool_model",
        "message_dedup_maxsize", "message_dedup_ttl", "command_start",
        "ratelimit_message", "input_audit_reject_message",
        "injection_reject_message",
        "enable_context_security_scan", "context_security_scan_interval",
        "context_security_action", "context_security_reject_message",
        "output_audit_fail_message",
        "enable_agent_only", "agent_only_admin_private", "agent_only_fallback_send",
        "human_pacing_enabled", "human_pacing_chars_per_sec",
        "human_pacing_min_delay", "human_pacing_max_delay",
        "human_pacing_jitter", "audit_fail_open_threshold",
        "typing_indicator_enabled",
        "agent_wait_max_seconds", "agent_debounce_ms",
        "agent_session_idle_seconds", "agent_session_max_rounds",
        "agent_session_dir", "agent_session_queue_max",
        "agent_session_max_age_seconds",
        "agent_session_max_concurrent",
        "agent_passive_reply_window_seconds", "agent_passive_reply_max_per_message",
        "enable_agent_gate", "agent_gate_min_interval_seconds",
        "agent_gate_max_replies_per_window", "agent_gate_window_seconds",
        "agent_daily_token_budget",
        "enable_agent_trace", "agent_trace_text_limit",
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
    """消息上下文配置视图。

    用于 pipeline/message_context.py（核心编排器），
    控制消息处理的完整生命周期参数：LLM 调用、Agent 模式、
    权限检查、关键词触发、多媒体处理等。
    """
    _FIELD_NAMES = [
        "llm_api_key", "llm_api_base", "llm_timeout",
        "llm_model", "deepseek_reasoner_model",
        "system_prompt",
        "enable_agent", "enable_agent_routing",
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
        # 消息语义聚集
        "enable_message_aggregation",
        "message_aggregation_timeout",
        "message_aggregation_max_segments",
        "message_aggregation_separator",
        # AI 驱动检索
        "enable_ai_retrieval",
        "ai_retrieval_model",
        "ai_retrieval_temperature",
        "ai_retrieval_max_queries",
        "ai_retrieval_enable_gap_detection",
        "ai_retrieval_gap_max_retries",
        "ai_retrieval_relevance_threshold",
        # 迭代检索
        "memory_iterative_retrieval_enable",
        "memory_iterative_retrieval_max_rounds",
    ]


class ContextManagerConfig(ConfigViewBase):
    """短期上下文管理器配置视图。

    用于 pipeline/manager.py，控制短期对话上下文的轮数、
    过期时间、摘要生成和 Agent 历史保留策略。
    """
    _FIELD_NAMES = [
        "context_max_turns", "context_expire_time",
        "context_max_conversations",
        "short_term_memory_summary_concurrency",
        "short_term_memory_summary_threshold",
        "short_term_memory_summary_model",
        "short_term_memory_summary_temperature",
        "short_term_memory_summary_prompt",
        "agent_history_max_msgs",
        # 热迁移评分
        "hot_migration_personal_kw",
        "hot_migration_opinion_kw",
        "hot_migration_fact_kw",
        "hot_migration_greeting_signals",
        "hot_migration_score_threshold",
    ]


class ContextConfig(ConfigViewBase):
    """消息解析与发送配置视图。

    用于 pipeline/parser.py 和 pipeline/message_sender.py，
    控制消息解析缓存、转发阈值与 Mermaid 渲染。
    """
    _FIELD_NAMES = [
        "parse_cache_size", "parse_cache_ttl",
        "max_context_length", "reply_max_depth",
        "enable_reply_context", "enable_forward_context",
        "forward_threshold", "max_message_length",
        "enable_mermaid_render", "mermaid_cache_dir",
        "text_image_fallback", "text_image_width",
        "text_image_font_path", "text_image_cache_dir",
    ]


class SecurityScanConfig(ConfigViewBase):
    """上下文安全扫描配置视图。

    用于 pipeline/security.py，控制多轮对话渐进式攻击检测的开关和参数。
    """
    _FIELD_NAMES = [
        "enable_context_security_scan",
        "context_security_scan_message_count",
        "context_security_scan_prompt",
        "context_security_scan_model",
    ]


class NetworkConfig(ConfigViewBase):
    """网络与限流配置视图。

    用于 utils/throttle/、utils/network/、utils/media/ 等基础设施模块，
    控制 API 重排序、全局/用户级限流、图片并发下载、OneBot 连接等。
    """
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
    """微信桥接配置视图。

    用于 handlers/wechat_bridge.py，控制微信 iLink 连接的启用、
    降级模式、心跳保活与伪 QQ 号展示兼容。用户身份统一由
    access 配置（ALLOWED_FRIEND_IDS / BLACKLIST_USER_IDS）控制。
    """
    _FIELD_NAMES = [
        "wechat_enable", "wechat_rate_limit",
        "wechat_fake_qq_base", "wechat_degrade_mode",
        "wechat_meme_db_path", "wechat_heartbeat_interval",
        "wechat_heartbeat_message", "wechat_max_no_reply_heartbeats",
    ]


class QQBotConfig(ConfigViewBase):
    """官方 QQ Bot 配置视图。

    用于 adapters/qqbot/，控制开放平台 AppID/AppSecret、事件订阅、
    分片参数、用户/群白名单与消息发送策略。
    """
    _FIELD_NAMES = [
        "qqbot_enable", "qqbot_app_id", "qqbot_app_secret",
        "qqbot_api_base", "qqbot_intents", "qqbot_shard_index",
        "qqbot_shard_count", "qqbot_allow_users", "qqbot_allow_groups",
        "qqbot_passive_reply_max", "qqbot_rate_limit_qpm",
        "qqbot_active_messages", "qqbot_media_enable",
        "qqbot_receive_mode", "qqbot_webhook_path",
        "qqbot_quote_reply", "qqbot_send_queue_size",
    ]


class ToolConfig(ConfigViewBase):
    """Agent 工具配置视图。

    用于 core/tools/ 下的各工具实现，
    控制网络搜索、记忆检索、Wiki 查询等各工具的启用开关和参数。
    """
    _FIELD_NAMES = [
        "enable_web_search", "enable_search_memory",
        "enable_query_oni_wiki", "enable_oni_rag_search",
        "enable_get_system_time", "enable_fetch_url",
        "enable_skill_execution",
        "enable_get_group_msg_history", "enable_get_friend_msg_history",
        "enable_list_memes", "enable_get_meme_image",
        "enable_get_meme_image_by_keyword",
        "enable_send_reply_tool", "enable_wait_tool",
        "enable_agnes_image", "agnes_api_key", "agnes_base_url",
        "agnes_image_model", "agnes_image_size", "agnes_image_ratio",
        "agnes_image_timeout", "agnes_image_cooldown_seconds",
        "web_search_api_type", "web_search_max_results",
        "web_search_user_agent", "web_search_request_timeout",
        "brave_search_api_key", "tavily_api_key",
        "tavily_search_depth", "tavily_include_domains",
        "tavily_exclude_domains", "tavily_search_country",
        "web_search_total_budget", "web_search_max_content_len",
        "long_term_memory_top_k",
        "agent_memory_trunc_single", "agent_memory_trunc_total",
        # AI 驱动检索（工具使用）
        "enable_ai_retrieval",
        "ai_retrieval_model",
        "ai_retrieval_temperature",
        "ai_retrieval_max_queries",
        "ai_retrieval_enable_gap_detection",
        "ai_retrieval_gap_max_retries",
        "ai_retrieval_relevance_threshold",
    ]


class PluginConfig(ConfigViewBase):
    """Agent 插件系统配置视图。

    用于 core/services/agent_hook_mixin.py，
    控制插件系统总开关与插件启用/禁用列表（插件位置固定在
    core/plugins/builtin/，不做目录配置）。
    """
    _FIELD_NAMES = [
        "enable_plugin_system",
        "plugin_enable_list",
        "plugin_disable_list",
        "plugin_hook_timeout",
    ]


class SkillConfig(ConfigViewBase):
    """Skills 沙箱执行配置视图。

    用于 core/skills/ 下的注册与执行模块，
    控制沙箱系统的全局开关、Skill 发现目录和 Worker 进程资源限制。
    """
    _FIELD_NAMES = [
        "skill_enabled",
        "skill_dir",
        "skill_max_workers",
        "skill_worker_timeout",
        "skill_worker_memory_mb",
    ]


class WebUIConfig(ConfigViewBase):
    """WebUI 管理界面配置视图。

    用于 webui/ 模块，控制 FastAPI 子应用的挂载路径、
    JWT 认证、CORS 跨域和 API 文档开关。
    """
    _FIELD_NAMES = [
        "llm_api_key", "llm_api_base", "llm_timeout",
        "llm_model", "deepseek_reasoner_model",
        "admin_ids",
        "dashscope_api_key", "dashscope_embedding_base_url",
        "dashscope_embedding_model", "dashscope_embedding_dimensions",
        "baidu_ocr_api_key", "baidu_ocr_secret_key",
        "baidu_audit_api_key", "baidu_audit_secret_key",
        "aliyun_iqs_api_key", "aliyun_iqs_endpoint", "aliyun_iqs_engine_type",
        "rerank_api_key", "rerank_api_url", "rerank_model",
        "webui_secret_key", "webui_token_expire_hours",
        "webui_username", "webui_password", "webui_max_login_attempts",
        "webui_cors_origins", "webui_enabled", "webui_mount_path",
        "webui_enable_docs", "webui_app_version_check", "webui_trust_proxy_headers",
        "webui_app_download_url", "meme_storage_path",
    ]


class PeerActivityConfig(ConfigViewBase):
    """最近消息来源记录配置视图。

    供 ``core/peer_activity`` 与 WebUI 白名单选择器使用：控制是否记录、
    保留天数、最大条数以及持久化文件路径。
    """
    _FIELD_NAMES = [
        "peer_activity_enabled",
        "peer_activity_ttl_days",
        "peer_activity_max_entries",
        "peer_activity_path",
    ]

