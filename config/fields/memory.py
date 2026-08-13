# config/fields/memory.py
from pathlib import Path

# 项目根目录（config/fields/ 的上一级两级），用于推导数据存储路径
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


# =============================================================================
# 长期记忆与 RAG
#
# 包含长期记忆后端（FileMemory / ChromaDB）、嵌入模型、摘要生成、
# 实体提取、查询重写、RAG（检索增强生成）和重排序的完整配置。
# =============================================================================

ENABLE_LONG_TERM_MEMORY = True
"""是否启用长期记忆功能。关闭后机器人将仅有短期上下文而无持久化记忆。"""

MEMORY_BACKEND = "file"
"""长期记忆后端类型。"file" — 基于 SQLite + 全文搜索（FTS）的文件后端；"chromadb" — 基于 ChromaDB 的向量检索后端。"""

DASHSCOPE_API_KEY = "sk-XXXXXX"
"""阿里云 DashScope API 密钥。用于调用通义系列模型的嵌入（Embedding）和重排序（Rerank）服务。"""

DASHSCOPE_EMBEDDING_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
"""DashScope 嵌入模型 API 地址。兼容 OpenAI 接口格式。"""

DASHSCOPE_EMBEDDING_MODEL = "text-embedding-v4"
"""DashScope 嵌入模型名称。用于将文本转换为向量表示。"""

DASHSCOPE_EMBEDDING_DIMENSIONS = 1024
"""嵌入向量维度。需与所选嵌入模型支持的维度一致。"""

CHROMADB_HOST = "localhost"
"""ChromaDB 服务主机地址。MEMORY_BACKEND 为 "chromadb" 时使用。"""

CHROMADB_PORT = 8000
"""ChromaDB 服务端口。MEMORY_BACKEND 为 "chromadb" 时使用。"""

LONG_TERM_MEMORY_PATH = str(_PROJECT_ROOT / "data" / "long_term_memory")
"""ChromaDB 持久化路径（磁盘存储根目录）。MEMORY_BACKEND 为 "chromadb" 时有效。"""

FILE_MEMORY_LOG_DIR = str(_PROJECT_ROOT / "data" / "raw_logs")
"""文件记忆后端原始日志存储目录。存放未处理的对话原始记录。"""

FILE_MEMORY_DB_PATH = str(_PROJECT_ROOT / "data" / "memory_index.db")
"""文件记忆后端 SQLite 数据库路径。存储记忆索引、实体关系等结构化数据。"""

FILE_MEMORY_PERSONALITY_DIR = str(_PROJECT_ROOT / "data" / "personality")
"""文件记忆后端个性数据存储目录。存放机器人的角色设定和个性特征的持久化数据。"""

FILE_MEMORY_PERSONALITY_RETENTION_DAYS = 90
"""个性数据保留天数。超期未更新的个性数据自动清理。"""

FILE_MEMORY_ENHANCED_SEARCH = True
"""是否启用增强搜索。启用后使用 SQLite FTS5 全文搜索 + 向量检索混合检索，提升召回效果。"""

SQLITE_CACHE_SIZE_KB = 1000
"""SQLite 缓存大小（KB）。增大可提升 FTS 查询性能，减少磁盘 I/O。"""

SQLITE_TEMP_STORE = "FILE"
"""SQLite 临时存储模式。"FILE" — 临时文件存储（适合大数据量）；"MEMORY" — 内存存储（更快但占用 RAM）。"""

LONG_TERM_MEMORY_TOP_K = 5
"""长期记忆检索默认返回的 Top-K 结果数。控制每次检索返回的最相关记忆条目数量。"""

MEMORY_SUMMARY_ENABLE = True
"""是否启用记忆摘要。后台定期对对话记录生成摘要，压缩存储空间并提取关键信息。"""

MEMORY_SUMMARY_INTERVAL = 3600
"""记忆摘要后台任务执行间隔（秒）。默认 3600 秒（1 小时）。"""

MEMORY_SUMMARY_BATCH_SIZE = 20
"""记忆摘要每批处理的会话数。每间隔执行时最多处理此数量的会话。"""

MEMORY_SUMMARY_MAX_AGE = 604800
"""记忆摘要允许的最大消息时长（秒）。超过此时长的未摘要消息才会触发摘要。默认 604800（7 天）。"""

MEMORY_SUMMARY_MODEL = "deepseek-v4-flash"
"""记忆摘要所用模型名称。"""

MEMORY_SUMMARY_TEMPERATURE = 0.3
"""记忆摘要的 temperature 参数。低温度（0.3）确保摘要稳定准确。"""

MEMORY_SUMMARY_PROMPT = """
请将以下内容总结为一段简洁的摘要，保留关键信息和上下文。不要添加无关内容。

对话内容：
{conversation}

摘要：
"""

MEMORY_NARRATIVE_SUMMARY_ENABLE = True
"""是否启用叙事性记忆总结。以角色第一人称口吻生成拟人化记忆回顾。"""

MEMORY_NARRATIVE_SUMMARY_PROMPT = """
你是一个机器人的记忆系统。以下是你的角色设定：

{persona}

根据以下数据，用第一人称"小叽"的口吻写一段叙事性记忆总结（100-200字）。
要求：有温度、拟人化、像一个人在看自己的聊天记录后写的回忆。不要列数据，而是讲故事。
必须严格贴合你的角色设定来写，让总结读起来像是"小叽"本人在回顾自己的经历。

总消息数: {total}
会话数: {conversations}
用户: {users}

对话片段:
{samples}

请写一段"小叽的记忆"：
"""

MEMORY_ENTITY_EXTRACTION_ENABLE = True
"""是否启用实体提取。从对话摘要中提取人物、地点、偏好等实体及其关系，用于精确知识检索。"""

MEMORY_ENTITY_EXTRACTION_PROMPT = """
从以下对话摘要中提取实体和关系，以JSON格式输出。
实体类型: person（人）, location（地点）, preference（偏好）, concept（概念）, event（事件）
关系谓词: 住在, 喜欢, 讨厌, 是, 有, 在, 做, 玩, 用

示例输出:
```json
{{
  "entities": [
    {{"name": "小明", "type": "person"}},
    {{"name": "北京", "type": "location"}}
  ],
  "relations": [
    {{"subject": "小明", "predicate": "住在", "object": "北京"}}
  ]
}}
```

对话摘要:
{text}

JSON输出:
"""

EMBEDDING_CACHE_TTL = 3600
"""嵌入向量缓存有效期（秒）。相同文本的嵌入向量在此时间内直接从缓存读取，避免重复 API 调用。"""

EMBEDDING_CACHE_SIZE = 1000
"""嵌入向量缓存容量。最大缓存的嵌入向量数量。"""

MEMORY_SEARCH_RECENT_EXCLUDE_SECONDS = 60
"""记忆检索时排除最近 N 秒内写入的记录。防止刚写入的记忆立即被检索到，避免重复响应同一事件。"""

MEMORY_SUMMARY_TASK_PAUSE = 0.5
"""记忆摘要后台任务循环内部休眠时间（秒）。增大可降低 CPU 占用，减少对主流程的影响。"""

RAG_ENABLE_MULTI_RECALL = True
"""是否启用多路召回。启用后使用多个不同的 top_k 值同时检索，合并结果以提高召回率。"""

RAG_MULTI_RECALL_TOPK_LIST = [5, 8, 15]
"""多路召回时的额外 top_k 列表。每个值会执行一次独立检索，结果合并后去重。"""

RAG_ENABLE_RERANK = True
"""是否启用重排序。对检索结果使用专门的 Rerank 模型重新排序，提升 Top-K 的相关性。"""

RERANK_API_URL = "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank"
"""重排序 API 接口地址。"""

RERANK_API_KEY = "sk-xxx"
"""重排序 API 密钥。"""

RERANK_MODEL = "gte-rerank-v2"
"""重排序模型名称。"""

RERANK_TOP_K = 5
"""重排序后最终返回的 Top-K 结果数。检索经重排序后只保留最相关的此数量结果。"""

MEMORY_RANK_WEIGHT_SIM = 0.5
"""记忆排序权重 — 语义相似度。检索结果按语义相似度排序时的权重系数。"""

MEMORY_RANK_WEIGHT_TIME = 0.3
"""记忆排序权重 — 时间衰减。新近记忆加分权重。"""

MEMORY_RANK_WEIGHT_IMPORTANCE = 0.1
"""记忆排序权重 — 重要性。标记为重要的记忆加分权重。"""

MEMORY_RANK_WEIGHT_ACCESS = 0.1
"""记忆排序权重 — 访问频率。频繁访问的记忆加分权重。"""

MEMORY_RANK_ROLE_BONUS = 0.1
"""记忆排序中角色相关记忆的额外加分。与机器人角色设定相关的记忆获得此加成，确保角色一致性。"""

FILE_MEMORY_FTS_FETCH_CANDIDATES = 20
"""文件后端 FTS 检索候选集大小。全文搜索先召回 N 条候选结果，再通过排序精选。"""

FILE_MEMORY_QUERY_REWRITE_ENABLE = True
"""是否启用文件记忆查询重写。⚠️ 默认启用 — 由 effort 系统在路由层过滤（effort=low 时跳过 rewrite）。"""

FILE_MEMORY_QUERY_REWRITE_MODEL = "deepseek-v4-flash"
"""查询重写所用模型名称。"""

FILE_MEMORY_QUERY_REWRITE_VARIANTS = 2
"""查询重写的变体数量。每条查询生成 N 个同义表述分别检索。"""

FILE_MEMORY_QUERY_REWRITE_TEMPERATURE = 0.3
"""查询重写模型的 temperature 参数。低温度确保改写结果稳定。"""

FILE_MEMORY_QUERY_REWRITE_MAX_TOKENS = 200
"""查询重写单次调用的最大 token 数。查询改写输出较短，无需设大。"""

FILE_MEMORY_QUERY_REWRITE_PROMPT = """将用户的查询改写成 {n} 个不同表述的同义查询，只输出查询文本，每行一个，不要包含序号或其他文字。

用户查询：{query}

同义查询："""

FILE_MEMORY_AUTO_BACKUP = True
"""是否启用文件后端自动备份。定时备份 SQLite 数据库防止数据丢失。"""

FILE_MEMORY_BACKUP_COUNT = 3
"""文件后端最大备份保留数量。超过数量时删除最旧的备份。"""

FILE_MEMORY_BACKUP_INTERVAL = 86400
"""文件后端自动备份间隔（秒）。默认 86400（24 小时）。"""

FILE_MEMORY_SQLITE_MAINTENANCE_ENABLE = True
"""是否启用 SQLite 定期维护（VACUUM + 重建索引）。定期维护可防止数据库膨胀和查询性能退化。"""

FILE_MEMORY_LOG_RETENTION_WEEKS = 52
"""原始日志保留周数。超期的原始日志文件自动删除。默认 52 周（1 年）。"""

FILE_MEMORY_RECONCILIATION_INTERVAL = 3600
"""文件记忆 JSONL ↔ FTS5 数据一致性对账间隔（秒）。默认 3600（1 小时）。设为 0 禁用对账。"""

FILE_MEMORY_RECONCILIATION_MAX_SCAN = 500
"""文件记忆对账任务每次最多扫描的 JSONL 记录数。默认 500 条。"""

# =============================================================================
# AI 驱动检索（AI-Driven Retrieval Gateway）
# =============================================================================

ENABLE_AI_RETRIEVAL = True
"""是否启用 AI 驱动的记忆检索增强。effort=medium/high 时激活。"""

AI_RETRIEVAL_MODEL = "deepseek-v4-flash"
"""AI 检索分析的模型名称。使用轻量模型即可，不需要推理模型。"""

AI_RETRIEVAL_TEMPERATURE = 0.1
"""AI 检索分析的 temperature 参数。低温度确保输出稳定。"""

AI_RETRIEVAL_MAX_QUERIES = 3
"""AI 检索单次生成的最大搜索 query 数量。"""

AI_RETRIEVAL_ENABLE_GAP_DETECTION = True
"""是否启用记忆缺失检测。启用后 LLM 会判断检索结果是否充分。"""

AI_RETRIEVAL_GAP_MAX_RETRIES = 2
"""记忆缺失时最大补充检索次数。"""

AI_RETRIEVAL_RELEVANCE_THRESHOLD = 0.3
"""AI 相关性判断的阈值。低于此值的记忆被过滤。"""

# =============================================================================
# 迭代检索（Iterative Retrieval）
# =============================================================================

MEMORY_ITERATIVE_RETRIEVAL_ENABLE = True
"""是否启用多轮迭代检索。effort=high 时，检索结果不充分时自动补充检索。"""

MEMORY_ITERATIVE_RETRIEVAL_MAX_ROUNDS = 2
"""迭代检索最大轮数（不含首次检索）。超过此轮数不再补充检索。"""


# =============================================================================
# 字段元数据（FIELD_META）
#
# 见 config/field_meta.py。仅登记非默认元数据：
#   visibility（默认 read_write）/ label（默认自动生成）/ restart_required /
#   numeric_list / section（WebUI 展示位置，格式 "section/card"）。
# 新增配置项时在此补一条记录即可，无需再改 constants / config_sections。
# =============================================================================

FIELD_META = {
    "enable_long_term_memory": {"label": "长期记忆", "section": "memory/general"},
    "memory_backend": {"label": "记忆存储后端", "section": "memory/general"},
    "long_term_memory_top_k": {"label": "默认检索条数", "section": "memory/general"},
    "memory_summary_enable": {"label": "记忆摘要", "section": "memory/general"},
    "memory_summary_interval": {"label": "摘要间隔(秒)", "section": "memory/general"},
    "memory_summary_batch_size": {"label": "摘要批次大小", "section": "memory/general"},
    "memory_summary_max_age": {"label": "摘要触发时间(秒)", "section": "memory/general"},
    "memory_summary_model": {"label": "摘要模型", "section": "memory/general"},
    "memory_summary_temperature": {"label": "摘要温度", "section": "memory/general"},
    "memory_summary_prompt": {"label": "记忆摘要提示词", "section": "memory/general"},
    "memory_summary_task_pause": {"label": "摘要任务暂停(秒)", "section": "memory/general"},
    "memory_narrative_summary_enable": {"label": "叙事摘要", "section": "memory/general"},
    "memory_narrative_summary_prompt": {"label": "叙事摘要提示词", "section": "memory/general"},
    "memory_entity_extraction_enable": {"label": "实体提取", "section": "memory/general"},
    "memory_entity_extraction_prompt": {"label": "实体提取提示词", "section": "memory/general"},
    "memory_search_recent_exclude_seconds": {"label": "检索排除最近(秒)", "section": "memory/general"},
    "dashscope_api_key": {"visibility": "write_only",
                          "label": "DashScope API 密钥", "section": "memory/embedding"},
    "dashscope_embedding_model": {"label": "嵌入模型名称", "section": "memory/embedding"},
    "dashscope_embedding_dimensions": {"label": "嵌入维度", "section": "memory/embedding"},
    "dashscope_embedding_base_url": {"label": "嵌入模型API地址", "section": "memory/embedding"},
    "embedding_cache_size": {"label": "嵌入缓存容量", "section": "memory/embedding"},
    "embedding_cache_ttl": {"label": "嵌入缓存TTL(秒)", "section": "memory/embedding"},
    "chromadb_host": {"label": "ChromaDB主机地址", "section": "memory/chromadb"},
    "chromadb_port": {"label": "ChromaDB服务端口", "section": "memory/chromadb"},
    "long_term_memory_path": {"visibility": "read_only",
                              "label": "长期记忆存储路径", "section": "memory/chromadb"},
    "file_memory_log_dir": {"label": "文件记忆日志目录", "section": "memory/file_memory"},
    "file_memory_db_path": {"label": "文件记忆索引路径", "section": "memory/file_memory"},
    "file_memory_personality_dir": {"label": "人格事实目录", "section": "memory/file_memory"},
    "file_memory_personality_retention_days": {"label": "人格保留天数", "section": "memory/file_memory"},
    "file_memory_enhanced_search": {"label": "增强搜索", "section": "memory/file_memory"},
    "file_memory_fts_fetch_candidates": {"label": "FTS5候选条数", "section": "memory/file_memory"},
    "file_memory_query_rewrite_enable": {"label": "查询改写", "section": "memory/file_memory"},
    "file_memory_query_rewrite_model": {"label": "改写模型", "section": "memory/file_memory"},
    "file_memory_query_rewrite_variants": {"label": "改写变体数", "section": "memory/file_memory"},
    "file_memory_query_rewrite_temperature": {"label": "改写温度", "section": "memory/file_memory"},
    "file_memory_query_rewrite_max_tokens": {"label": "改写最大Token", "section": "memory/file_memory"},
    "file_memory_query_rewrite_prompt": {"label": "查询改写提示词", "section": "memory/file_memory"},
    "file_memory_auto_backup": {"label": "自动备份", "section": "memory/file_memory"},
    "file_memory_backup_count": {"label": "备份保留数", "section": "memory/file_memory"},
    "file_memory_backup_interval": {"label": "备份间隔(秒)", "section": "memory/file_memory"},
    "file_memory_reconciliation_interval": {"section": "memory/file_memory"},
    "file_memory_reconciliation_max_scan": {"section": "memory/file_memory"},
    "file_memory_sqlite_maintenance_enable": {"label": "SQLite定期维护", "section": "memory/file_memory"},
    "file_memory_log_retention_weeks": {"label": "日志保留周数", "section": "memory/file_memory"},
    "sqlite_cache_size_kb": {"label": "SQLite缓存(KB)", "section": "memory/file_memory"},
    "sqlite_temp_store": {"label": "SQLite临时存储", "section": "memory/file_memory"},
    "rag_enable_multi_recall": {"label": "多路召回", "section": "memory/rag_search"},
    "rag_multi_recall_topk_list": {"numeric_list": True,
                                   "label": "多路召回额外top_k", "section": "memory/rag_search"},
    "rag_enable_rerank": {"label": "重排序", "section": "memory/rag_search"},
    "rerank_api_url": {"visibility": "read_only",
                       "label": "重排序接口地址", "section": "memory/rag_search"},
    "rerank_api_key": {"visibility": "write_only",
                       "label": "重排序 API 密钥", "section": "memory/rag_search"},
    "rerank_model": {"label": "重排序模型", "section": "memory/rag_search"},
    "rerank_top_k": {"label": "重排序返回数", "section": "memory/rag_search"},
    "memory_rank_weight_sim": {"label": "记忆排序权重"},
    "memory_rank_weight_time": {"label": "记忆排序权重"},
    "memory_rank_weight_importance": {"label": "记忆排序权重"},
    "memory_rank_weight_access": {"label": "记忆排序权重"},
    "memory_rank_role_bonus": {"label": "助手回复额外加分"},
}
