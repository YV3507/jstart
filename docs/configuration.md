# 配置参考手册

> 配置默认值和详细说明的**唯一真实来源**是 `config/fields/*.py` 中的注释。本文档仅提供分组索引和加载规则。

---

## 配置体系

- **优先级**：`.env` 文件 > `config/settings.json`（WebUI 持久化）> `config/fields/*.py` 默认值
- **生效方式**：标有"需重启"的字段修改后需重启进程；其余可通过 WebUI 修改后 `/重载服务` 或 WebUI 热重载直接生效
- **敏感字段**：API Key 类在 WebUI 中仅显示为 `******`（write_only 可见性）
- **隐藏字段**：`webui_secret_key`、`webui_password`、`onebot_access_token`、`onebot_secret` 完全不通过 API 暴露

---

## 分组索引

| 分组 | 配置文件 | 主要配置项 |
|------|---------|-----------|
| 基础服务 | `config/fields/core.py` | `host`, `port`, `log_level`, `command_start`, `one_bot_api_base` |
| 管理员与权限 | `config/fields/core.py` | `admin_ids`, `allowed_group_ids`, `allowed_friend_ids`, `keyword_list`, `blacklist_user_ids` |
| LLM 配置 | `config/fields/llm.py` | `llm_api_base`, `llm_api_key`, `llm_model`, `system_prompt`, `enable_vision` |
| Mermaid 图表渲染 | `config/fields/llm.py` | `enable_mermaid_render`, `mermaid_render_service`, `mermaid_cache_dir`, `mermaid_render_timeout` |
| 消息处理 | `config/fields/message.py` | `forward_threshold`, `message_dedup_ttl`, `enable_reply_context`, `reply_max_depth` |
| 短期上下文 | `config/fields/message.py` | `context_max_turns`, `context_expire_time`, `agent_history_max_msgs` |
| OCR 配置 | `config/fields/llm.py` | `baidu_ocr_api_key`, `baidu_ocr_secret_key`, `baidu_ocr_language_type` |
| 内容审核 | `config/fields/message.py` | `enable_input_audit`, `enable_output_audit`, `content_blacklist`, `auto_blacklist_threshold` |
| 自适应路由 | `config/fields/llm.py` | `enable_adaptive_routing`, `routing_model`, `routing_fallback_action` |
| Agent 与工具 | `config/fields/llm.py` | `enable_agent`, `agent_max_iterations`, `agent_tool_timeout`, `warm_cache_chars_threshold` |
| 长期记忆与 RAG | `config/fields/memory.py` | `enable_long_term_memory`, `memory_backend`, `rag_simple_top_k`, `rag_enable_rerank` |
| 记忆摘要 | `config/fields/memory.py` | `memory_summary_enable`, `memory_summary_interval`, `memory_narrative_summary_enable` |
| 排序权重 | `config/fields/memory.py` | `memory_rank_weight_time`, `memory_rank_weight_importance`, `memory_rank_role_bonus` |
| 上下文安全扫描 | `config/fields/message.py` | `enable_context_security_scan`, `context_security_scan_interval`, `context_security_action` |
| 限流 | `config/fields/message.py` | `enable_ratelimit`, `ratelimit_window`, `global_ratelimit_enable` |
| 互动与表情 | `config/fields/core.py` | `poke_response_enable`, `enable_auto_collect_meme`, `enable_auto_learn_mface` |
| WebUI | `config/fields/webui.py` | `webui_enabled`, `webui_mount_path`, `webui_secret_key`, `webui_token_expire_hours` |
| 微信桥接 | `config/fields/core.py` | `wechat_enable`, `wechat_fake_qq_base`, `wechat_degrade_mode` |
| 图像描述 | `config/fields/llm.py` | `aliyun_image_caption_api_key`, `baidu_image_caption_api_key`, `custom_image_caption_url` |
| 外部服务限流 | `config/fields/llm.py` | `web_search_request_timeout`, `embeddings_request_timeout`, `aliyun_iqs_api_key` |
| 文件记忆后端 | `config/fields/memory.py` | `file_memory_log_dir`, `file_memory_auto_backup`, `file_memory_fts_fetch_candidates` |

---

## 预设配置

系统提供 5 个场景化预设（详见 `config/presets/` 源码注释）：

| 预设 | 适用场景 |
|------|---------|
| `minimal` | 低配服务器 / 验证部署 |
| `balanced` | **推荐默认**，功能与资源平衡 |
| `full` | 开启全部高级特性 |
| `performance` | 高并发群聊，吞吐优先 |
| `debug` | 本地开发调试，宽松限制 |

---

> 完整的配置项列表（类型、默认值、热重载支持）请直接阅读 `config/fields/` 目录下的源文件注释，或通过 WebUI 配置页面查看。
