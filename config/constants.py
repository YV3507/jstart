# config/constants.py
"""
配置模块中的常量定义：字段可见性分类、类型转换等。

字段可见性分类（v4）：

  FIELD_VISIBILITY 字典是可见性的唯一真实来源（Single Source of Truth），
  直接从其推导出四个分类集合：

    read_write  = 可读可写 — 普通配置项
    write_only  = 不可读可写 — API Key 类，读取时返回 null
    read_only   = 可读不可写 — 需重启/仅文件配置，不可通过 WebUI 修改
    hidden      = 不可读不可写 — 安全/内部字段，完全不暴露
"""


# =============================================================================
# 字段可见性（唯一真实来源）
# =============================================================================

FIELD_VISIBILITY: dict[str, str] = {
    # --- read_only: 需重启生效 ---
    "host": "read_only",
    "port": "read_only",
    "log_level": "read_only",
    "command_start": "read_only",
    "webui_enabled": "read_only",
    "webui_mount_path": "read_only",
    "webui_enable_docs": "read_only",
    # --- read_only: 内部路径/结构 ---
    "long_term_memory_path": "read_only",
    "meme_storage_path": "read_only",
    "container_host_home_map": "read_only",
    "custom_image_caption_url": "read_only",
    "aliyun_image_caption_app_id": "read_only",
    "rerank_api_url": "read_only",
    "webui_cors_origins": "read_only",
    # --- read_only: Mermaid 缓存路径（内部路径，启动后固定） ---
    "mermaid_cache_dir": "read_only",
    # --- read_only: 微信桥接（需重启） ---
    "wechat_enable": "read_only",
    "wechat_fake_qq_base": "read_only",
    # --- read_only: Skills 沙箱（注册表/Worker 池启动后固定，需重启） ---
    "skill_dir": "read_only",
    "skill_max_workers": "read_only",
    # --- write_only: API Key 类 ---
    "llm_api_key": "write_only",
    "dashscope_api_key": "write_only",
    "baidu_ocr_api_key": "write_only",
    "baidu_ocr_secret_key": "write_only",
    "baidu_audit_api_key": "write_only",
    "baidu_audit_secret_key": "write_only",
    "aliyun_iqs_api_key": "write_only",
    "brave_search_api_key": "write_only",
    "tavily_api_key": "write_only",
    "rerank_api_key": "write_only",
    "aliyun_image_caption_api_key": "write_only",
    "baidu_image_caption_api_key": "write_only",
    "baidu_image_caption_secret_key": "write_only",
    "custom_image_caption_key": "write_only",
    # --- hidden: 安全敏感 ---
    "webui_secret_key": "hidden",
    "webui_password": "hidden",
    "onebot_access_token": "hidden",
    "onebot_secret": "hidden",
}

# =============================================================================
# 从 FIELD_VISIBILITY 推导的四类集合
# =============================================================================

READ_WRITE_FIELDS: set[str] = set()
WRITE_ONLY_FIELDS: set[str] = set()
READ_ONLY_FIELDS: set[str] = set()
HIDDEN_FIELDS: set[str] = set()


def _derive_all_from_visibility() -> None:
    """从 FIELD_VISIBILITY 派生四个分类集合，原地更新以保持跨模块引用有效。

    不在 FIELD_VISIBILITY 中的字段视为隐式 read_write。
    """
    global READ_WRITE_FIELDS, WRITE_ONLY_FIELDS, READ_ONLY_FIELDS, HIDDEN_FIELDS
    READ_WRITE_FIELDS.clear()
    WRITE_ONLY_FIELDS.clear()
    READ_ONLY_FIELDS.clear()
    HIDDEN_FIELDS.clear()
    for k, v in FIELD_VISIBILITY.items():
        if v == "read_write":
            READ_WRITE_FIELDS.add(k)
        elif v == "write_only":
            WRITE_ONLY_FIELDS.add(k)
        elif v == "read_only":
            READ_ONLY_FIELDS.add(k)
        elif v == "hidden":
            HIDDEN_FIELDS.add(k)
    # 从 Settings.model_fields 补全隐式 read_write 字段
    try:
        from config.config_loader import Settings
        for field_name in Settings.model_fields:
            if field_name not in FIELD_VISIBILITY and field_name != "model_config":
                READ_WRITE_FIELDS.add(field_name)
    except Exception:
        pass

# =============================================================================
# 需要重启才生效的字段（与可见性正交的概念，仅用于热重载差异提示）
# =============================================================================

RESTART_REQUIRED_FIELDS: set[str] = {
    "host", "port", "log_level", "log_format", "command_start",
    "webui_enabled", "webui_mount_path", "webui_enable_docs",
    "webui_cors_origins",
    "wechat_enable",
    "wechat_fake_qq_base",
    "skill_dir", "skill_max_workers",
}

# =============================================================================
# 初始同步 & 校验
# =============================================================================

# 所有可写字段的便捷别名（sync 后 = READ_WRITE_FIELDS ∪ WRITE_ONLY_FIELDS）
WRITABLE_FIELDS: set[str] = set()


def sync_webui_editable_fields() -> None:
    """启动时调用，从 FIELD_VISIBILITY 补全所有派生集合。原地更新以保证跨模块引用有效。"""
    global WRITABLE_FIELDS
    try:
        _derive_all_from_visibility()
        WRITABLE_FIELDS.clear()
        WRITABLE_FIELDS.update(READ_WRITE_FIELDS | WRITE_ONLY_FIELDS)
    except Exception:
        pass


def validate_field_visibility() -> list[tuple[str, str]]:
    """校验所有 Settings 字段的可见性分类。返回 [(level, message), ...]。

    缺失字段（不在 FIELD_VISIBILITY 中）视为隐式 read_write。
    """
    results = []
    try:
        from config.config_loader import Settings

        settings_fields = set(Settings.model_fields.keys())
        settings_fields.discard("model_config")
        classified = set(FIELD_VISIBILITY.keys())

        extra = classified - settings_fields
        implicit_read_write = settings_fields - classified

        if extra:
            results.append(("error",
                f"FIELD_VISIBILITY 包含 {len(extra)} 个不在 Settings 中的字段: "
                + ", ".join(sorted(extra))
            ))
        rw_count = len(READ_WRITE_FIELDS)
        if not extra:
            results.append(("success",
                f"字段分类校验通过: {len(settings_fields)} 字段 "
                f"(rw={rw_count} wo={len(WRITE_ONLY_FIELDS)} "
                f"ro={len(READ_ONLY_FIELDS)} h={len(HIDDEN_FIELDS)})"
            ))
    except Exception:
        pass
    return results

# =============================================================================
# 字段自动标签 & 配置页面元数据
# =============================================================================


def _snake_to_label(name: str) -> str:
    parts = name.replace("_", " ").split()
    acronyms = {"llm", "api", "ocr", "pii", "url", "ids", "rag", "gpu", "ip", "qq", "ui", "spa"}
    result = []
    for p in parts:
        upper = p.upper()
        if upper in acronyms or p.lower() in acronyms:
            result.append(upper)
        else:
            result.append(p.capitalize())
    return " ".join(result)


def get_field_label(field_name: str) -> str:
    overrides = _FIELD_LABEL_OVERRIDES.get(field_name)
    if overrides:
        return overrides
    return _snake_to_label(field_name)


_FIELD_LABEL_OVERRIDES = {
    # ===== 基础 =====
    "host": "监听地址",
    "port": "监听端口",
    "log_level": "日志级别",
    "log_format": "日志格式",
    "command_start": "命令前缀",
    "container_host_home_map": "宿主机家目录映射",
    # ===== 管理员 =====
    "admin_ids": "管理员QQ号",
    "admin_ratelimit_exemption": "管理员豁免限流",
    "allowed_group_ids": "允许群号",
    "allowed_friend_ids": "聊天对象",
    "private_chat_list_mode": "私聊列表模式",
    "blacklist_user_ids": "用户黑名单",
    # ===== 关键词 =====
    "enable_keyword_trigger": "关键词触发",
    "keyword_list": "关键词列表",
    "keyword_match_mode": "匹配模式",
    "keyword_at_priority": "@优先于关键词",
    # ===== OneBot =====
    "one_bot_api_base": "OneBot API基础地址",
    "onebot_access_token": "OneBot Access Token",
    "onebot_secret": "OneBot Secret",
    # ===== LLM =====
    "llm_api_base": "LLM API地址",
    "llm_api_key": "LLM API 密钥",
    "llm_model": "默认模型",
    "llm_timeout": "请求超时(秒)",
    "llm_http_max_connections": "HTTP最大连接数",
    "llm_http_max_keepalive_connections": "HTTP最大保持连接数",
    "llm_http_keepalive_expiry": "HTTP连接保持时间(秒)",
    "enable_vision": "启用主模型视觉识别",
    "system_prompt": "系统提示词",
    "max_message_length": "单条消息最大长度",
    # ===== Mermaid 渲染 =====
    "enable_mermaid_render": "Mermaid 图表渲染",
    "mermaid_render_service": "Mermaid 渲染服务地址",
    "mermaid_cache_dir": "Mermaid 缓存路径",
    "mermaid_render_timeout": "Mermaid 渲染超时(秒)",
    # ===== 消息发送/去重 =====
    "forward_threshold": "合并转发阈值",
    "message_dedup_ttl": "去重窗口(秒)",
    "message_dedup_maxsize": "去重缓存容量",
    # ===== 消息语义聚集 =====
    "enable_message_aggregation": "消息语义聚集",
    "message_aggregation_timeout": "聚集等待超时(秒)",
    "message_aggregation_max_segments": "最大聚集片段数",
    "message_aggregation_separator": "片段连接符",
    # ===== 引用/转发解析 =====
    "enable_reply_context": "解析引用消息",
    "enable_forward_context": "解析转发消息",
    "reply_max_depth": "递归深度",
    "max_context_length": "上下文最大长度",
    "parse_cache_ttl": "解析缓存TTL(秒)",
    "parse_cache_size": "解析缓存容量",
    # ===== 短期上下文 =====
    "context_max_turns": "上下文最大轮数",
    "context_expire_time": "上下文过期时间(秒)",
    "context_max_conversations": "最大会话数",
    # ===== 短期摘要 =====
    "short_term_memory_summary_threshold": "短消息摘要阈值(字符)",
    "short_term_memory_summary_model": "摘要模型",
    "short_term_memory_summary_temperature": "摘要温度",
    "short_term_memory_summary_concurrency": "摘要并发数",
    "short_term_memory_summary_prompt": "短期摘要提示词",
    # ===== OCR =====
    "baidu_ocr_api_key": "百度 OCR API Key",
    "baidu_ocr_secret_key": "百度 OCR Secret Key",
    "baidu_ocr_url": "OCR接口地址",
    "baidu_ocr_language_type": "OCR识别语言",
    "baidu_ocr_detect_direction": "检测图片方向",
    "ocr_concurrency": "OCR并发",
    # ===== 审核 =====
    "baidu_audit_api_key": "百度审核 API Key",
    "baidu_audit_secret_key": "百度审核 Secret Key",
    "text_censor_url": "审核接口地址",
    "enable_input_audit": "输入审核",
    "enable_output_audit": "输出审核",
    "input_audit_reject_message": "输入拦截回复",
    "audit_suspicious_action": "疑似处理",
    "output_audit_fail_message": "输出拦截回复",
    "content_blacklist": "本地黑名单",
    "audit_blacklist_mask": "黑名单替换掩码",
    # ===== 智能路由 =====
    "enable_adaptive_routing": "启用自适应路由",
    "routing_model": "路由模型",
    "routing_temperature": "路由温度",
    "routing_max_tokens": "路由最大token",
    "routing_timeout": "路由超时(秒)",
    "routing_retries": "路由重试次数",
    "routing_fallback_action": "路由降级动作",
    "deepseek_reasoner_model": "深度思考模型",
    "unified_routing_prompt_template": "路由提示词模板",
    "enable_deepseek_message": "复杂问题提示",
    "deepseek_message": "复杂问题提示内容",
    "injection_reject_message": "注入拦截回复",
    # ===== Effort 级别系统 =====
    "effort_low_model": "Low Effort 模型",
    "effort_low_max_tokens": "Low Effort 最大 Token",
    "effort_low_temperature": "Low Effort 温度",
    "effort_low_memory_top_k": "Low Effort 记忆检索条数",
    "effort_low_enable_query_rewrite": "Low Effort 查询改写",
    "effort_low_enable_ai_retrieval": "Low Effort AI 检索",
    "effort_medium_model": "Medium Effort 模型",
    "effort_medium_max_tokens": "Medium Effort 最大 Token",
    "effort_medium_temperature": "Medium Effort 温度",
    "effort_medium_memory_top_k": "Medium Effort 记忆检索条数",
    "effort_medium_enable_query_rewrite": "Medium Effort 查询改写",
    "effort_medium_enable_ai_retrieval": "Medium Effort AI 检索",
    "effort_high_model": "High Effort 模型",
    "effort_high_max_tokens": "High Effort 最大 Token",
    "effort_high_temperature": "High Effort 温度",
    "effort_high_memory_top_k": "High Effort 记忆检索条数",
    "effort_high_enable_query_rewrite": "High Effort 查询改写",
    "effort_high_enable_ai_retrieval": "High Effort AI 检索",
    "effort_adjust_cooldown": "Effort 调整冷却期",
    "effort_adjust_max_level": "Effort 调整上限",
    # ===== 上下文安全 =====
    "enable_context_security_scan": "上下文安全扫描",
    "context_security_scan_interval": "扫描间隔(轮)",
    "context_security_scan_message_count": "扫描消息数",
    "context_security_scan_model": "扫描模型",
    "context_security_action": "安全动作",
    "context_security_reject_message": "安全拦截回复",
    "context_security_scan_prompt": "扫描提示词",
    # ===== ChromaDB =====
    "chromadb_host": "ChromaDB主机地址",
    "chromadb_port": "ChromaDB服务端口",
    "long_term_memory_path": "长期记忆存储路径",
    # ===== 文件记忆 =====
    "memory_backend": "记忆存储后端",
    "file_memory_log_dir": "文件记忆日志目录",
    "file_memory_db_path": "文件记忆索引路径",
    "file_memory_personality_dir": "人格事实目录",
    "file_memory_personality_retention_days": "人格保留天数",
    "file_memory_enhanced_search": "增强搜索",
    "file_memory_fts_fetch_candidates": "FTS5候选条数",
    "file_memory_query_rewrite_enable": "查询改写",
    "file_memory_query_rewrite_model": "改写模型",
    "file_memory_query_rewrite_variants": "改写变体数",
    "file_memory_query_rewrite_temperature": "改写温度",
    "file_memory_query_rewrite_max_tokens": "改写最大Token",
    "file_memory_query_rewrite_prompt": "查询改写提示词",
    "file_memory_auto_backup": "自动备份",
    "file_memory_backup_count": "备份保留数",
    "file_memory_backup_interval": "备份间隔(秒)",
    "file_memory_sqlite_maintenance_enable": "SQLite定期维护",
    "file_memory_log_retention_weeks": "日志保留周数",
    # ===== 长期记忆 =====
    "enable_long_term_memory": "长期记忆",
    "long_term_memory_top_k": "默认检索条数",
    "memory_summary_enable": "记忆摘要",
    "memory_summary_interval": "摘要间隔(秒)",
    "memory_summary_batch_size": "摘要批次大小",
    "memory_summary_max_age": "摘要触发时间(秒)",
    "memory_summary_model": "摘要模型",
    "memory_summary_temperature": "摘要温度",
    "memory_summary_prompt": "记忆摘要提示词",
    "memory_summary_task_pause": "摘要任务暂停(秒)",
    "memory_narrative_summary_enable": "叙事摘要",
    "memory_narrative_summary_prompt": "叙事摘要提示词",
    "memory_entity_extraction_enable": "实体提取",
    "memory_entity_extraction_prompt": "实体提取提示词",
    "embedding_cache_ttl": "嵌入缓存TTL(秒)",
    "embedding_cache_size": "嵌入缓存容量",
    "memory_search_recent_exclude_seconds": "检索排除最近(秒)",
    "sqlite_cache_size_kb": "SQLite缓存(KB)",
    "sqlite_temp_store": "SQLite临时存储",
    # ===== 嵌入 =====
    "dashscope_api_key": "DashScope API 密钥",
    "dashscope_embedding_model": "嵌入模型名称",
    "dashscope_embedding_dimensions": "嵌入维度",
    "dashscope_embedding_base_url": "嵌入模型API地址",
    # ===== RAG =====
    "rag_enable_multi_recall": "多路召回",
    "rag_multi_recall_topk_list": "多路召回额外top_k",
    "rag_enable_rerank": "重排序",
    "rerank_api_url": "重排序接口地址",
    "rerank_api_key": "重排序 API 密钥",
    "rerank_model": "重排序模型",
    "rerank_top_k": "重排序返回数",
    # ===== 记忆权重 =====
    "memory_rank_weight_sim": "记忆排序权重",
    "memory_rank_weight_time": "记忆排序权重",
    "memory_rank_weight_importance": "记忆排序权重",
    "memory_rank_weight_access": "记忆排序权重",
    "memory_rank_role_bonus": "助手回复额外加分",
    # ===== 互动 =====
    "enable_auto_blacklist": "自动黑名单",
    "auto_blacklist_threshold": "自动黑名单阈值",
    "auto_blacklist_notify_message": "自动黑名单通知消息",
    "poke_response_enable": "响应戳一戳",
    "poke_response_mode": "响应模式",
    "poke_response_message": "响应内容",
    # ===== 表情包 =====
    "enable_auto_collect_meme": "自动收集表情包",
    "enable_auto_learn_mface": "自动学习商城表情",
    "meme_storage_path": "表情包存储路径",
    "enable_meme_decision": "LLM表情决策",
    "meme_list_page_size": "表情列表分页大小",
    # ===== 限流 =====
    "enable_ratelimit": "用户限流",
    "ratelimit_window": "时间窗口(秒)",
    "ratelimit_max_requests": "窗口最大请求数",
    "ratelimit_message": "限流提示",
    "global_ratelimit_enable": "全局限流",
    "global_ratelimit_requests": "全局窗口请求数",
    "global_ratelimit_window": "全局时间窗口(秒)",
    # ===== Agent =====
    "enable_agent": "启用Agent",
    "enable_agent_routing": "Agent 路由模式",
    "agent_max_iterations": "最大迭代次数",
    "agent_tool_model": "工具调用模型",
    "agent_timeout": "Agent超时(秒)",
    "agent_tool_timeout": "工具调用超时(秒)",
    "agent_memory_trunc_single": "记忆截断(单条)",
    "agent_memory_trunc_total": "记忆截断(总计)",
    "warm_cache_chars_threshold": "缓存预热触发(字符)",
    # ===== LLM 缓存监控 =====
    "enable_cache_monitor": "缓存命中率监控",
    "enable_cache_hit_warning": "缓存命中率告警",
    "enable_cache_system_prompt_warning": "系统提示词变更检测",
    "cache_hit_rate_threshold": "缓存命中率阈值(%)",
    "cache_hit_streak_limit": "缓存命中率连续告警次数",
    # ===== 上下文水位管理 =====
    "water_level_green_ratio": "水位绿色阈值",
    "water_level_yellow_ratio": "水位黄色阈值",
    "context_window_size": "上下文窗口大小",
    # ===== 自动压缩 =====
    "auto_compact_pct": "压缩触发百分比(%)",
    "compaction_backoff_limit": "压缩连续上限",
    "compaction_keep_msgs": "压缩保留消息数",
    # ===== 工具结果卸载 =====
    "default_max_result_chars": "工具结果最大字符",
    "cumulative_offload_threshold": "累积卸载阈值(字符)",
    # ===== Agent 历史与压缩 =====
    "agent_history_max_msgs": "Agent历史消息最大条数",
    "compression_summary_model": "压缩摘要模型",
    "compression_summary_temperature": "压缩摘要温度",
    # ===== 联网搜索 =====
    "enable_web_search": "联网搜索",
    "enable_search_memory": "记忆检索工具",
    "enable_query_oni_wiki": "缺氧Wiki查询工具",
    "enable_oni_rag_search": "缺氧RAG知识库工具",
    "enable_get_system_time": "系统时间工具",
    "enable_fetch_url": "URL获取工具",
    "enable_get_group_msg_history": "群聊历史消息工具",
    "enable_get_friend_msg_history": "好友历史消息工具",
    "web_search_api_type": "搜索引擎类型",
    "aliyun_iqs_api_key": "阿里云 IQS API Key",
    "aliyun_iqs_endpoint": "IQS服务端点",
    "aliyun_iqs_engine_type": "IQS搜索格式",
    "web_search_max_results": "最大结果数",
    "web_search_max_content_len": "结果最大字符数",
    "web_search_total_budget": "总字符预算",
    "web_search_request_timeout": "搜索超时(秒)",
    "web_search_user_agent": "搜索User-Agent",
    "brave_search_api_key": "Brave Search API Key",
    "tavily_api_key": "Tavily Search API Key",
    "tavily_search_depth": "Tavily 搜索深度",
    "tavily_include_domains": "Tavily 域名白名单",
    "tavily_exclude_domains": "Tavily 域名黑名单",
    "tavily_search_country": "Tavily 搜索地区",
    # ===== Skills 沙箱 =====
    "enable_skill_execution": "Skill 执行工具",
    "skill_enabled": "Skills 沙箱执行",
    "skill_dir": "Skill 目录",
    "skill_max_workers": "Worker 进程数",
    "skill_worker_timeout": "Skill 执行超时(秒)",
    "skill_worker_memory_mb": "Worker 内存限制(MB)",
    # ===== 图像描述 =====
    "image_caption_provider": "图像描述提供商",
    "aliyun_image_caption_app_id": "阿里云图像描述 App ID",
    "aliyun_image_caption_api_key": "阿里云图像描述 Key",
    "aliyun_image_caption_timeout": "阿里云描述超时(秒)",
    "baidu_image_caption_api_key": "百度图像描述 Key",
    "baidu_image_caption_secret_key": "百度图像描述 Secret",
    "baidu_image_caption_timeout": "百度描述超时(秒)",
    "custom_image_caption_url": "自定义图像描述 URL",
    "custom_image_caption_key": "自定义图像描述 Key",
    "custom_image_caption_model": "自定义描述模型",
    "custom_image_caption_timeout": "自定义描述超时(秒)",
    "image_download_concurrency": "图片下载并发",
    # ===== 微信桥接 =====
    "wechat_enable": "启用微信桥接",
    "wechat_allow_users": "微信用户白名单",
    "wechat_rate_limit": "微信消息限流(条/分钟)",
    "wechat_fake_qq_base": "微信伪QQ号段基址",
    "wechat_degrade_mode": "微信降级模式",
    "wechat_meme_db_path": "微信表情包数据库路径",
    "wechat_heartbeat_interval": "微信心跳间隔(秒)",
    "wechat_heartbeat_message": "微信心跳消息内容",
    "wechat_max_no_reply_heartbeats": "微信最大无回复次数",
    # ===== WebUI =====
    "webui_enabled": "启用 WebUI",
    "webui_mount_path": "WebUI 挂载路径",
    "webui_enable_docs": "启用 API 文档页",
    "webui_password": "WebUI 登录密码",
    "webui_secret_key": "WebUI JWT 密钥",
    "webui_token_expire_hours": "WebUI令牌有效期(小时)",
    "webui_max_login_attempts": "最大登录失败次数",
    "webui_cors_origins": "CORS 允许来源",
}


CONFIG_SECTIONS = [
    {
        "key": "basic",
        "label": "基础服务",
        "icon": "SettingOutlined",
        "cards": [
            {"key": "service", "label": "服务配置",
             "fields": ["host", "port", "log_level", "log_format", "command_start"]},
            {"key": "container", "label": "容器路径",
             "fields": ["container_host_home_map"]},
            {"key": "onebot", "label": "OneBot 适配器",
             "fields": ["one_bot_api_base", "onebot_access_token", "onebot_secret"]},
        ]
    },
    {
        "key": "access",
        "label": "权限白名单",
        "icon": "SafetyOutlined",
        "cards": [
            {"key": "admin", "label": "管理员",
             "fields": ["admin_ids", "admin_ratelimit_exemption"]},
            {"key": "whitelist", "label": "私聊黑白名单",
             "fields": ["allowed_friend_ids", "private_chat_list_mode", "blacklist_user_ids"]},
            {"key": "group", "label": "白名单群",
             "fields": ["allowed_group_ids"]},
            {"key": "keyword", "label": "关键词触发",
             "fields": ["enable_keyword_trigger", "keyword_list", "keyword_match_mode",
                        "keyword_at_priority"]},
        ]
    },
    {
        "key": "llm",
        "label": "LLM 模型",
        "icon": "RobotOutlined",
        "cards": [
            {"key": "connection", "label": "连接配置",
             "fields": ["llm_api_base", "llm_api_key", "llm_model", "llm_timeout",
                        "llm_http_max_connections", "llm_http_max_keepalive_connections",
                        "llm_http_keepalive_expiry"]},
            {"key": "effort", "label": "Effort 级别（资源预算）",
             "fields": ["effort_low_model", "effort_low_max_tokens",
                        "effort_low_temperature", "effort_low_memory_top_k",
                        "effort_low_enable_query_rewrite", "effort_low_enable_ai_retrieval",
                        "effort_medium_model", "effort_medium_max_tokens",
                        "effort_medium_temperature", "effort_medium_memory_top_k",
                        "effort_medium_enable_query_rewrite", "effort_medium_enable_ai_retrieval",
                        "effort_high_model", "effort_high_max_tokens",
                        "effort_high_temperature", "effort_high_memory_top_k",
                        "effort_high_enable_query_rewrite", "effort_high_enable_ai_retrieval",
                        "effort_adjust_cooldown", "effort_adjust_max_level"]},
            {"key": "cache", "label": "缓存监控",
             "fields": ["enable_cache_monitor", "enable_cache_hit_warning",
                        "enable_cache_system_prompt_warning",
                        "cache_hit_rate_threshold", "cache_hit_streak_limit"]},
            {"key": "chat", "label": "对话设置",
             "fields": ["system_prompt", "enable_vision", "max_message_length"]},
            {"key": "mermaid", "label": "Mermaid 图表渲染",
             "fields": ["enable_mermaid_render", "mermaid_render_service",
                        "mermaid_cache_dir", "mermaid_render_timeout"]},
        ]
    },
    {
        "key": "message",
        "label": "消息处理",
        "icon": "MessageOutlined",
        "cards": [
            {"key": "processing", "label": "消息处理",
             "fields": ["forward_threshold", "message_dedup_ttl", "message_dedup_maxsize",
                        "enable_reply_context", "enable_forward_context", "reply_max_depth"]},
            {"key": "aggregation", "label": "消息语义聚集",
             "fields": ["enable_message_aggregation",
                        "message_aggregation_timeout",
                        "message_aggregation_max_segments",
                        "message_aggregation_separator"]},
            {"key": "context", "label": "短期上下文",
             "fields": ["context_max_turns", "context_expire_time", "context_max_conversations",
                        "max_context_length",
                        "parse_cache_ttl", "parse_cache_size",
                        "agent_history_max_msgs"]},
            {"key": "context_summary", "label": "短期摘要",
             "fields": ["short_term_memory_summary_threshold",
                        "short_term_memory_summary_concurrency",
                        "short_term_memory_summary_model",
                        "short_term_memory_summary_temperature",
                        "short_term_memory_summary_prompt"]},
        ]
    },
    {
        "key": "vision",
        "label": "视觉识别",
        "icon": "EyeOutlined",
        "cards": [
            {"key": "ocr", "label": "OCR 文字识别",
             "fields": ["baidu_ocr_api_key", "baidu_ocr_secret_key",
                        "baidu_ocr_url", "baidu_ocr_language_type",
                        "baidu_ocr_detect_direction",
                        "ocr_concurrency", "image_download_concurrency"]},
            {"key": "image_caption", "label": "图像内容理解",
             "fields": ["image_caption_provider",
                        "aliyun_image_caption_app_id",
                        "aliyun_image_caption_api_key",
                        "aliyun_image_caption_timeout",
                        "baidu_image_caption_api_key",
                        "baidu_image_caption_secret_key",
                        "baidu_image_caption_timeout",
                        "custom_image_caption_url",
                        "custom_image_caption_key",
                        "custom_image_caption_model",
                        "custom_image_caption_timeout"]},
        ]
    },
    {
        "key": "security",
        "label": "安全审核",
        "icon": "SecurityScanOutlined",
        "cards": [
            {"key": "audit", "label": "内容审核",
             "fields": ["baidu_audit_api_key", "baidu_audit_secret_key",
                        "enable_input_audit", "enable_output_audit",
                        "input_audit_reject_message",
                        "output_audit_fail_message",
                        "audit_suspicious_action",
                        "content_blacklist", "audit_blacklist_mask",
                        "text_censor_url"]},
            {"key": "routing", "label": "智能路由与注入检测",
             "fields": ["enable_adaptive_routing", "routing_model",
                        "routing_temperature", "routing_max_tokens",
                        "routing_timeout", "routing_retries",
                        "routing_fallback_action",
                        "deepseek_reasoner_model",
                        "unified_routing_prompt_template",
                        "enable_deepseek_message",
                        "deepseek_message",
                        "injection_reject_message"]},
            {"key": "context_scan", "label": "上下文安全扫描",
             "fields": ["enable_context_security_scan",
                        "context_security_scan_interval",
                        "context_security_scan_message_count",
                        "context_security_scan_model",
                        "context_security_action",
                        "context_security_reject_message",
                        "context_security_scan_prompt"]},
            {"key": "auto_blacklist", "label": "自动黑名单",
             "fields": ["enable_auto_blacklist",
                        "auto_blacklist_threshold",
                        "auto_blacklist_notify_message"]},
        ]
    },
    {
        "key": "memory",
        "label": "长期记忆",
        "icon": "DatabaseOutlined",
        "cards": [
            {"key": "general", "label": "通用配置",
             "fields": ["enable_long_term_memory", "memory_backend",
                        "long_term_memory_top_k",
                        "memory_summary_enable",
                        "memory_summary_interval",
                        "memory_summary_batch_size",
                        "memory_summary_max_age",
                        "memory_summary_model",
                        "memory_summary_temperature",
                        "memory_summary_prompt",
                        "memory_summary_task_pause",
                        "memory_narrative_summary_enable",
                        "memory_narrative_summary_prompt",
                        "memory_entity_extraction_enable",
                        "memory_entity_extraction_prompt",
                        "memory_search_recent_exclude_seconds"]},
            {"key": "embedding", "label": "嵌入模型",
             "fields": ["dashscope_api_key",
                        "dashscope_embedding_model",
                        "dashscope_embedding_dimensions",
                        "dashscope_embedding_base_url",
                        "embedding_cache_size",
                        "embedding_cache_ttl"]},
            {"key": "chromadb", "label": "ChromaDB 配置",
             "fields": ["chromadb_host", "chromadb_port",
                        "long_term_memory_path"]},
            {"key": "file_memory", "label": "文件记忆存储",
             "fields": ["file_memory_log_dir", "file_memory_db_path",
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
                        "file_memory_auto_backup",
                        "file_memory_backup_count",
                        "file_memory_backup_interval",
                        "file_memory_reconciliation_interval",
                        "file_memory_reconciliation_max_scan",
                        "file_memory_sqlite_maintenance_enable",
                        "file_memory_log_retention_weeks",
                        "sqlite_cache_size_kb",
                        "sqlite_temp_store"]},
            {"key": "rag_search", "label": "检索与重排序",
             "fields": ["rag_enable_multi_recall",
                        "rag_multi_recall_topk_list",
                        "rag_enable_rerank", "rerank_api_url",
                        "rerank_api_key", "rerank_model",
                        "rerank_top_k"]},
        ]
    },
    {
        "key": "interaction",
        "label": "互动娱乐",
        "icon": "SmileOutlined",
        "cards": [
            {"key": "poke", "label": "戳一戳",
             "fields": ["poke_response_enable", "poke_response_mode",
                        "poke_response_message"]},
            {"key": "meme", "label": "表情包",
             "fields": ["enable_auto_collect_meme", "enable_auto_learn_mface",
                        "meme_storage_path",
                        "enable_meme_decision", "meme_list_page_size"]},
        ]
    },
    {
        "key": "ratelimit",
        "label": "限流控制",
        "icon": "DashboardOutlined",
        "cards": [
            {"key": "user_ratelimit", "label": "用户级限流",
             "fields": ["enable_ratelimit", "ratelimit_window",
                        "ratelimit_max_requests", "ratelimit_message",
                        "admin_ratelimit_exemption", "admin_ids"]},
            {"key": "global_ratelimit", "label": "全局 API 限流",
             "fields": ["global_ratelimit_enable",
                        "global_ratelimit_window",
                        "global_ratelimit_requests"]},
        ]
    },
    {
        "key": "agent",
        "label": "Agent 工具",
        "icon": "ToolOutlined",
        "cards": [
            {"key": "agent_config", "label": "Agent 配置",
             "fields": ["enable_agent", "enable_agent_routing",
                        "agent_max_iterations", "agent_tool_model",
                        "agent_timeout", "agent_tool_timeout",
                        "agent_memory_trunc_single",
                        "agent_memory_trunc_total",
                        "warm_cache_chars_threshold"]},
            {"key": "water_level", "label": "上下文水位管理",
             "fields": ["water_level_green_ratio",
                        "water_level_yellow_ratio",
                        "context_window_size",
                        "auto_compact_pct",
                        "compaction_backoff_limit",
                        "compaction_keep_msgs",
                        "default_max_result_chars",
                        "cumulative_offload_threshold",
                        "compression_summary_model",
                        "compression_summary_temperature"]},
            {"key": "web_search", "label": "联网搜索",
             "fields": ["enable_web_search", "web_search_api_type",
                        "aliyun_iqs_api_key",
                        "aliyun_iqs_endpoint",
                        "aliyun_iqs_engine_type",
                        "web_search_max_results",
                        "web_search_max_content_len",
                        "web_search_total_budget",
                        "web_search_request_timeout",
                        "web_search_user_agent",
                        "brave_search_api_key",
                        "tavily_api_key",
                        "tavily_search_depth",
                        "tavily_include_domains",
                        "tavily_exclude_domains",
                        "tavily_search_country"]},
            {"key": "tool_toggles", "label": "工具独立开关",
             "fields": ["enable_search_memory",
                        "enable_query_oni_wiki",
                        "enable_oni_rag_search",
                        "enable_get_system_time",
                        "enable_fetch_url",
                        "enable_skill_execution",
                        "enable_get_group_msg_history",
                        "enable_get_friend_msg_history"]},
            {"key": "skills_sandbox", "label": "Skills 沙箱执行",
             "fields": ["skill_enabled",
                        "skill_worker_timeout",
                        "skill_worker_memory_mb",
                        "skill_max_workers",
                        "skill_dir"]},
        ]
    },
    {
        "key": "webui",
        "label": "WebUI 管理",
        "icon": "DesktopOutlined",
        "cards": [
            {"key": "webui_access", "label": "访问配置",
             "fields": ["webui_enabled", "webui_mount_path",
                        "webui_enable_docs",
                        "webui_secret_key", "webui_password",
                        "webui_token_expire_hours",
                        "webui_max_login_attempts",
                        "webui_cors_origins"]},
        ]
    },
    {
        "key": "wechat",
        "label": "微信桥接",
        "icon": "WechatOutlined",
        "cards": [
            {"key": "wechat_general", "label": "基础配置",
             "fields": ["wechat_enable", "wechat_fake_qq_base",
                        "wechat_allow_users", "wechat_rate_limit",
                        "wechat_degrade_mode"]},
            {"key": "wechat_heartbeat", "label": "心跳保活",
             "fields": ["wechat_heartbeat_interval",
                        "wechat_heartbeat_message",
                        "wechat_max_no_reply_heartbeats"]},
            {"key": "wechat_meme", "label": "表情包映射",
             "fields": ["wechat_meme_db_path"]},
        ]
    },
]


# =============================================================================
# 类型转换分类（config_loader 中使用）
# =============================================================================

NUMERIC_LIST_FIELDS: set[str] = {
    "admin_ids",
    "allowed_group_ids",
    "allowed_friend_ids",
    "rag_multi_recall_topk_list",
    "blacklist_user_ids",
}

INT_FIELDS: set[str] = {
    "port", "llm_timeout", "llm_http_max_connections",
    "llm_http_max_keepalive_connections", "forward_threshold", "message_dedup_ttl", "message_dedup_maxsize", "reply_max_depth",
    "message_aggregation_max_segments",
    "max_context_length", "parse_cache_ttl", "parse_cache_size",
    "context_max_turns", "context_expire_time", "context_max_conversations",
    "short_term_memory_summary_threshold",
    "short_term_memory_summary_concurrency",
    "routing_retries", "routing_max_tokens", "routing_timeout",
    "context_security_scan_interval", "context_security_scan_message_count",
    "long_term_memory_top_k",
    "file_memory_personality_retention_days",
    "file_memory_fts_fetch_candidates",
    "file_memory_query_rewrite_variants",
    "file_memory_query_rewrite_max_tokens",
    "file_memory_backup_count", "file_memory_backup_interval",
    "file_memory_log_retention_weeks",
    "sqlite_cache_size_kb",
    "embedding_cache_size", "embedding_cache_ttl",
    "memory_search_recent_exclude_seconds",
    "memory_summary_interval", "memory_summary_batch_size",
    "memory_summary_max_age",
    "memory_rank_weight_sim", "memory_rank_weight_time",
    "memory_rank_weight_importance", "memory_rank_weight_access",
    "memory_rank_role_bonus",
    "rerank_top_k",
    "agent_max_iterations", "agent_tool_timeout", "agent_timeout",
    "agent_memory_trunc_single", "agent_memory_trunc_total",
    "web_search_max_results", "web_search_max_content_len",
    "web_search_total_budget", "web_search_request_timeout",
    "aliyun_image_caption_timeout", "baidu_image_caption_timeout",
    "custom_image_caption_timeout",
    "webui_token_expire_hours", "webui_max_login_attempts",
    "global_ratelimit_window", "global_ratelimit_requests",
    "ratelimit_window", "ratelimit_max_requests",
    "meme_list_page_size", "image_download_concurrency",
    "dashscope_embedding_dimensions",
    "ocr_concurrency",
    "wechat_rate_limit",
    "wechat_heartbeat_interval",
    "wechat_max_no_reply_heartbeats",
    "warm_cache_chars_threshold",
    "cache_hit_streak_limit",
    "agent_history_max_msgs",
    "skill_max_workers", "skill_worker_timeout", "skill_worker_memory_mb",
    "auto_blacklist_threshold",
    # Effort 级别系统
    "effort_low_max_tokens", "effort_low_memory_top_k",
    "effort_medium_max_tokens", "effort_medium_memory_top_k",
    "effort_high_max_tokens", "effort_high_memory_top_k",
    "effort_adjust_cooldown",
}

FLOAT_FIELDS: set[str] = {
    "routing_temperature",
    "short_term_memory_summary_temperature",
    "message_aggregation_timeout",
    "file_memory_query_rewrite_temperature",
    "memory_summary_temperature",
    "memory_summary_task_pause",
    "memory_rank_weight_sim", "memory_rank_weight_time",
    "memory_rank_weight_importance", "memory_rank_weight_access",
    "memory_rank_role_bonus",
    "llm_http_keepalive_expiry",
    "cache_hit_rate_threshold",
    "hot_migration_score_threshold",
    # Effort 级别系统
    "effort_low_temperature",
    "effort_medium_temperature",
    "effort_high_temperature",
}
