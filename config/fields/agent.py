# config/fields/agent.py
# =============================================================================
# Agent 与工具
# =============================================================================

ENABLE_AGENT = True
"""是否启用 Agent 模式。启用后，可根据 ENABLE_AGENT_ROUTING 决定是否走 Agent 路由。"""

ENABLE_AGENT_ROUTING = True

# ── Agent-only：回复工具化（docs/TODO.md 一节 P0–P3）────────────
ENABLE_AGENT_ONLY = True
# P3 收口：默认全量（私聊 + 群聊均走回复工具化）；置 True 可回滚到
# P0 灰度形态（仅管理员私聊），其余会话回到 direct 回复主路径。
AGENT_ONLY_ADMIN_PRIVATE = False
ENABLE_SEND_REPLY_TOOL = True
# 模型未调用 send_reply 但产出了最终文本时，用该文本兜底直发（关闭则严格沉默）
AGENT_ONLY_FALLBACK_SEND = True

# ── 拟人回复延迟（仅延迟回复动作）──────────────────────────
HUMAN_PACING_ENABLED = True
HUMAN_PACING_CHARS_PER_SEC = 10
HUMAN_PACING_MIN_DELAY = 0.6
HUMAN_PACING_MAX_DELAY = 6.0
HUMAN_PACING_JITTER = 0.15

# 输出审核 API 故障连续失败多少次后熔断回 fail-open（内容拦截不计入）
AUDIT_FAIL_OPEN_THRESHOLD = 3

# 「输入中」指示（仅平台支持时生效；官方 QQ 单聊支持，群聊不支持）
TYPING_INDICATOR_ENABLED = False

# ── AgentSession：会话级常驻（docs/TODO.md 1.2）────────────
AGENT_WAIT_MAX_SECONDS = 30
AGENT_DEBOUNCE_MS = 500
AGENT_SESSION_IDLE_SECONDS = 1800
AGENT_SESSION_MAX_ROUNDS = 8
AGENT_SESSION_DIR = "data/agent_sessions"
AGENT_SESSION_QUEUE_MAX = 50
AGENT_SESSION_MAX_AGE_SECONDS = 86400
"""会话快照保留上限（秒）：属文件化短期记忆，超期快照在回收周期清理。"""
ENABLE_WAIT_TOOL = True

# ── P2：并发 / 被动回复配额 / 决策闸门（docs/TODO.md 1.3）────
AGENT_SESSION_MAX_CONCURRENT = 4
"""跨会话并发上限（同一会话始终串行，此值限制同时运行的会话数）。"""
AGENT_PASSIVE_REPLY_WINDOW_SECONDS = 300
"""官方被动回复窗口（秒）；同一 msg_id 的配额有效期。"""
AGENT_PASSIVE_REPLY_MAX_PER_MESSAGE = 5
"""同一 msg_id 允许的被动回复次数上限。"""
ENABLE_AGENT_GATE = False
"""群聊决策闸门（P2）：开启后由规则/预算决定是否进入 agent 决策。"""
AGENT_GATE_MIN_INTERVAL_SECONDS = 3.0
"""同一会话两次发言的最小间隔（秒）。"""
AGENT_GATE_MAX_REPLIES_PER_WINDOW = 5
"""同一会话在窗口内允许的发言次数上限。"""
AGENT_GATE_WINDOW_SECONDS = 60
"""发言预算统计窗口（秒）。"""
AGENT_DAILY_TOKEN_BUDGET = 0
"""单会话每日 token 上限（0=关闭）；按自然日重置，超出后安静跳过。"""

ENABLE_AGENT_TRACE = True
"""是否记录 Agent 运行追踪（独立 JSONL：logs/agent.log）。

记录每次 agent 运行的 LLM 调用、工具调用与 send_reply 三态结果，
用于排查「消息已到达但无回复」等静默故障；关闭时零开销。"""

AGENT_TRACE_TEXT_LIMIT = 2000
"""Agent 追踪中单段文本（入站消息/LLM 返回/工具结果）的最大字符数。"""

"""是否启用 Agent 路由模式。启用后消息走 Agent 工具调用循环（由 effort 决定资源预算）。
关闭时保持非 Agent 直接回复。"""

AGENT_MAX_ITERATIONS = 10
"""Agent 单次对话的最大迭代次数。限制工具调用链长度，避免无限循环。"""

AGENT_TOOL_MODEL = "deepseek-v4-flash"
"""Agent 工具调用所用模型。选用低延迟模型以加快工具调用响应。"""

AGENT_TIMEOUT = 300
"""Agent 对话超时时间（秒）。超过后强制终止当前 Agent 会话。"""

AGENT_TOOL_TIMEOUT = 30
"""Agent 单次工具调用的超时时间（秒）。单个工具执行超时不会终止整个 Agent 会话。"""

AGENT_MEMORY_TRUNC_SINGLE = 500
"""Agent 记忆单条截断阈值（字符数）。超长记忆条目被截断后送入 LLM，减少 token 消耗。"""

AGENT_MEMORY_TRUNC_TOTAL = 2000
"""Agent 记忆总长度截断阈值（字符数）。所有记忆条目总长度超过时按时间顺序裁剪。"""

WARM_CACHE_CHARS_THRESHOLD = 5000
"""预热缓存字符阈值。工具结果总字符数超过此值时，异步发送微请求触发 Provider 磁盘缓存写入。"""


# =============================================================================
# 上下文水位管理（Water Level）
# =============================================================================

WATER_LEVEL_GREEN_RATIO = 0.50
"""上下文水位绿色阈值。使用率低于此比例时表示上下文充裕，无需任何操作。"""

WATER_LEVEL_YELLOW_RATIO = 0.70
"""上下文水位黄色阈值。使用率超过此比例时触发工具对回收（Tool Pair Recycling）。"""

CONTEXT_WINDOW_SIZE = 1_000_000
"""LLM 上下文窗口大小（tokens）。用于计算上下文使用率百分比。设为 0 时自动从模型配置推断。"""


# =============================================================================
# 自动压缩（Auto Compaction）
# =============================================================================

AUTO_COMPACT_PCT = 80
"""自动压缩触发百分比。上下文使用率达到 ContextWindow × 此百分比时触发全量压缩。"""

COMPACTION_BACKOFF_LIMIT = 3
"""压缩 backoff 上限。连续压缩超过此次数后暂停压缩，避免在对话边界反复压缩。"""

COMPACTION_KEEP_MSGS = 10
"""压缩后保留的最远消息数。压缩完成后 Workspace 中保存最近的 N 条消息。"""


# =============================================================================
# 工具结果卸载（Tool Result Offload）
# =============================================================================

DEFAULT_MAX_RESULT_CHARS = 5000
"""工具结果最大字符数。超过此值时将工具结果卸载到磁盘存储，替换为预览摘要消息。"""

CUMULATIVE_OFFLOAD_THRESHOLD = 150000
"""累积卸载阈值（字符）。单轮中所有工具结果总大小超过此值时强制卸载所有结果，防止缓存前缀断裂。"""


# =============================================================================
# Agent 插件系统
# =============================================================================

ENABLE_PLUGIN_SYSTEM = True
"""是否启用 Agent 插件系统。关闭后所有插件不再生效（内置插件包存在也不加载）。

插件唯一位置为 core/plugins/builtin/（仓库内代码，随版本发布/回滚、可 review、
被测试与类型检查覆盖）。历史配置项 PLUGIN_EXTERNAL_DIR（data/plugins）已移除：
插件与主进程同权，不应放在不受版本控制、且与沙箱化 Skills 形成安全等级倒挂的
data/ 目录下。需要用户可热插拔且不可信的代码请使用 Skills（data/skills/）。
"""

PLUGIN_ENABLE_LIST: list[str] = []
"""启用的插件名称白名单。空列表表示全部启用（除非被禁用列表排除）。"""

PLUGIN_DISABLE_LIST: list[str] = []
"""禁用的插件名称黑名单。优先级高于 PLUGIN_ENABLE_LIST，可用于临时禁用特定插件而不删除文件。"""

PLUGIN_HOOK_TIMEOUT = 5.0
"""单个插件钩子的超时时间（秒）。超时后该钩子被跳过，不影响后续插件或 Agent 主流程。"""


# =============================================================================
# Agent 历史与压缩
# =============================================================================

# 注意：AGENT_HISTORY_MAX_MSGS 唯一定义于 config/fields/message.py（短期上下文段），
# 本文件不再重复定义，避免因导入顺序产生静默覆盖。

COMPRESSION_SUMMARY_MODEL = ""
"""压缩摘要所用模型名称。留空时使用默认对话模型。"""

COMPRESSION_SUMMARY_TEMPERATURE = 0.3
"""压缩摘要生成的 temperature 参数。低温度确保摘要稳定准确。"""


# =============================================================================
# 联网搜索工具
# =============================================================================

ENABLE_WEB_SEARCH = True
"""是否启用联网搜索能力。启用后 Agent 可在需要时调用搜索引擎获取实时信息。"""

ENABLE_SEARCH_MEMORY = True
"""是否启用长期记忆检索工具。启用后 Agent 可检索用户的长期记忆信息。"""

ENABLE_QUERY_ONI_WIKI = True
"""是否启用《缺氧》知识库查询工具（搜索 + 查找 + 实时刷新 + 离线回退）。

数据源为 data/oni_rag 明文 Markdown 数据库（SSOT）：top_k=1 返回最佳条目完整
内容、top_k>1 返回排序列表（支持分类过滤），本地命中即后台刷新保持最新；
未命中时经 bwiki MediaWiki API 拉取并写回 Markdown——已有条目就地更新，新条目
按分类落到 <分类目录>/_auto.md（分类词汇分两层：用户输入词表 + Wiki 分类词表；
判定不出则落 99_uncategorized/），并按标题序插入；Wiki 侧删除/重命名时同步
移除/改名本地副本——删除仅在确认真实缺页（API 回报 missingtitle / pageid=-1）
时执行，"有页面但无正文""opensearch 请求失败"等一律视为不确定、绝不删除；
页面标题取 API 规范化页名并去除 [[..]] 等 wiki 标记，避免污染本地条目名。
网络不可用自动回退纯本地检索。"""

ENABLE_ONI_RAG_SEARCH = True
"""【兼容别名】原《缺氧》本地 RAG 搜索开关，已随工具合并并入 ENABLE_QUERY_ONI_WIKI
（2026-08：oni_rag_search 并入 query_oni_wiki）。

保留常量仅为兼容既有 .env / settings.json 配置：任一开关开启即启用合并后的
缺氧知识库工具（见 core/services/agent.py get_tools()）。"""

ENABLE_GET_SYSTEM_TIME = True
"""是否启用系统时间查询工具。启用后 Agent 可获取服务器当前时间。"""

ENABLE_FETCH_URL = True
"""是否启用 URL 获取工具。启用后 Agent 可获取指定网页内容并提取可读文本。"""

ENABLE_SKILL_EXECUTION = True
"""是否启用 Skill 执行工具。启用后 Agent 可执行用户自定义的 Skills。"""

ENABLE_GET_GROUP_MSG_HISTORY = True
"""是否启用群聊历史消息工具。启用后 Agent 可查询指定群的近期聊天记录。"""

ENABLE_GET_FRIEND_MSG_HISTORY = True
"""是否启用好友历史消息工具。启用后 Agent 可查询与指定好友的近期聊天记录。"""

ENABLE_LIST_MEMES = True
"""是否启用表情包列表工具。启用后 Agent 可分页浏览表情包图片表（可按标签过滤）。"""

ENABLE_GET_MEME_IMAGE = True
"""是否启用按 ID 查看表情包图片工具。启用后 Agent 可按表情包 ID 查看图片真实内容。"""

ENABLE_GET_MEME_IMAGE_BY_KEYWORD = True
"""是否启用按关键词检索表情包工具。启用后 Agent 可按标签/关键词找到表情包并查看图片。"""

WEB_SEARCH_API_TYPE = "aliyun_iqs"
"""联网搜索 API 类型。可选值: "aliyun_iqs" — 阿里云智能开放搜索；"duckduckgo" — DuckDuckGo；"brave" — Brave Search；"tavily" — Tavily Search。配置为空时回退 duckduckgo。"""

ALIYUN_IQS_API_KEY = "your-aliyun-iqs-api-key"
"""阿里云 IQS（智能开放搜索）API 密钥。用于调用阿里云 AI 搜索服务。"""

ALIYUN_IQS_ENDPOINT = "https://cloud-iqs.aliyuncs.com"
"""阿里云 IQS API 端点地址。"""

ALIYUN_IQS_ENGINE_TYPE = "LiteAdvanced"
"""阿里云 IQS 引擎类型。可选值: "LiteAdvanced" — 轻量高级版；"Standard" — 标准版。"""

WEB_SEARCH_MAX_RESULTS = 3
"""联网搜索单次最大返回结果数。结果较多会增加 token 消耗和响应延迟。"""

WEB_SEARCH_MAX_CONTENT_LEN = 1500
"""搜索结果单条内容截断长度（字符数）。超出部分将被截断以减少 token 消耗。"""

WEB_SEARCH_TOTAL_BUDGET = 3000
"""联网搜索结果总预算（字符数）。所有搜索结果内容总和超过此值时截断。"""

WEB_SEARCH_REQUEST_TIMEOUT = 10
"""联网搜索 API 请求超时时间（秒）。"""

WEB_SEARCH_USER_AGENT = "Jstart/1.1"
"""联网搜索 HTTP 请求的 User-Agent 标识。"""

BRAVE_SEARCH_API_KEY = ""
"""Brave Search API 密钥。WEB_SEARCH_API_TYPE 设为 "brave" 时必填。"""

TAVILY_API_KEY = ""
"""Tavily Search API 密钥。WEB_SEARCH_API_TYPE 设为 "tavily" 时必填。"""

TAVILY_SEARCH_DEPTH = "basic"
"""Tavily 搜索深度。"basic" — 快速基础搜索；"advanced" — 深度搜索（返回更丰富内容）。"""

TAVILY_INCLUDE_DOMAINS = []
"""Tavily 搜索限定包含的域名列表。仅返回这些域名的结果。"""

TAVILY_EXCLUDE_DOMAINS = []
"""Tavily 搜索排除的域名列表。从结果中过滤掉这些域名。"""

TAVILY_SEARCH_COUNTRY = ""
"""Tavily 搜索地域偏好（ISO 3166-1 alpha-2 国家代码，如 "CN"）。"""


# =============================================================================
# 图像生成（Agnes AI）
# =============================================================================

ENABLE_AGNES_IMAGE = False
"""是否启用 AI 图像生成工具（generate_image）。

启用后 Agent 可在用户要求画图时调用 Agnes AI 图像接口生成图片，
图片落盘到 data/generated_images/，并通过 [表情:gen:<id>] 标签走正常回复管线发送。
"""

AGNES_API_KEY = ""
"""Agnes AI API Key（Bearer 认证）。启用图像生成时必填。"""

AGNES_BASE_URL = "https://api.agnes-ai.cn/v1"
"""Agnes AI API Base URL（OpenAI 兼容）。

国内站为 https://api.agnes-ai.cn/v1，国际站为 https://apihub.agnes-ai.com/v1；
密钥属于哪个站点就用哪个 Base URL（两边鉴权互不通用）。"""

AGNES_IMAGE_MODEL = "agnes-image-2.5-flash"
"""图像生成模型名称。"""

AGNES_IMAGE_SIZE = "1K"
"""默认分辨率档位。可选值: "1K" / "2K" / "3K" / "4K"。"""

AGNES_IMAGE_RATIO = "1:1"
"""默认画面比例。可选值: "1:1" / "3:4" / "4:3" / "16:9" / "9:16" / "2:3" / "3:2" / "21:9"。"""

AGNES_IMAGE_TIMEOUT = 180
"""图像生成请求超时时间（秒）。高分辨率档位可能需要更久。"""

AGNES_IMAGE_COOLDOWN_SECONDS = 30
"""同一会话两次图像生成的最小间隔（秒）。0 表示不限制。"""


# =============================================================================
# Skills 沙箱执行
# =============================================================================

SKILL_ENABLED = True
"""是否启用 Skills 沙箱执行系统。全局开关，关闭后所有 Skill 相关功能不可用。"""

SKILL_DIR = "data/skills"
"""Skill 目录（相对于项目根目录）。Agent 从该目录自动发现并注册 Skill。"""

SKILL_MAX_WORKERS = 0
"""Worker 进程数。0 表示自动：Linux 默认 2，Windows 默认 1。"""

SKILL_WORKER_TIMEOUT = 60
"""单次 Skill 执行的超时时间（秒）。超过后强制终止 Worker 进程。"""

SKILL_WORKER_MEMORY_MB = 64
"""每个 Worker 进程的内存限制（MB）。Linux 通过 setrlimit(RLIMIT_AS) 实施，Windows 仅靠超时控制。"""


# =============================================================================
# 字段元数据（FIELD_META）
#
# 见 config/field_meta.py。仅登记非默认元数据：
#   visibility（默认 read_write）/ label（默认自动生成）/ restart_required /
#   numeric_list / section（WebUI 展示位置，格式 "section/card"）。
# 新增配置项时在此补一条记录即可，无需再改 constants / config_sections。
# =============================================================================

FIELD_META = {
    "enable_agent": {"label": "启用Agent", "section": "agent/agent_config"},
    "enable_agent_routing": {"label": "Agent 路由模式", "section": "agent/agent_config"},
    "agent_max_iterations": {"label": "最大迭代次数", "section": "agent/agent_config"},
    "agent_tool_model": {"label": "工具调用模型", "section": "agent/agent_config"},
    "agent_timeout": {"label": "Agent超时(秒)", "section": "agent/agent_config"},
    "agent_tool_timeout": {"label": "工具调用超时(秒)", "section": "agent/agent_config"},
    "agent_memory_trunc_single": {"label": "记忆截断(单条)", "section": "agent/agent_config"},
    "agent_memory_trunc_total": {"label": "记忆截断(总计)", "section": "agent/agent_config"},
    "warm_cache_chars_threshold": {"label": "缓存预热触发(字符)", "section": "agent/agent_config"},
    "water_level_green_ratio": {"label": "水位绿色阈值", "section": "agent/water_level"},
    "water_level_yellow_ratio": {"label": "水位黄色阈值", "section": "agent/water_level"},
    "context_window_size": {"label": "上下文窗口大小", "section": "agent/water_level"},
    "auto_compact_pct": {"label": "压缩触发百分比(%)", "section": "agent/water_level"},
    "compaction_backoff_limit": {"label": "压缩连续上限", "section": "agent/water_level"},
    "compaction_keep_msgs": {"label": "压缩保留消息数", "section": "agent/water_level"},
    "default_max_result_chars": {"label": "工具结果最大字符", "section": "agent/water_level"},
    "cumulative_offload_threshold": {"label": "累积卸载阈值(字符)", "section": "agent/water_level"},
    "compression_summary_model": {"label": "压缩摘要模型", "section": "agent/water_level"},
    "compression_summary_temperature": {"label": "压缩摘要温度", "section": "agent/water_level"},
    "enable_web_search": {"label": "联网搜索", "section": "agent/web_search"},
    "web_search_api_type": {"label": "搜索引擎类型", "section": "agent/web_search"},
    "aliyun_iqs_api_key": {"visibility": "write_only",
                           "label": "阿里云 IQS API Key", "section": "agent/web_search"},
    "aliyun_iqs_endpoint": {"label": "IQS服务端点", "section": "agent/web_search"},
    "aliyun_iqs_engine_type": {"label": "IQS搜索格式", "section": "agent/web_search"},
    "web_search_max_results": {"label": "最大结果数", "section": "agent/web_search"},
    "web_search_max_content_len": {"label": "结果最大字符数", "section": "agent/web_search"},
    "web_search_total_budget": {"label": "总字符预算", "section": "agent/web_search"},
    "web_search_request_timeout": {"label": "搜索超时(秒)", "section": "agent/web_search"},
    "web_search_user_agent": {"label": "搜索User-Agent", "section": "agent/web_search"},
    "brave_search_api_key": {"visibility": "write_only",
                             "label": "Brave Search API Key", "section": "agent/web_search"},
    "tavily_api_key": {"visibility": "write_only",
                       "label": "Tavily Search API Key", "section": "agent/web_search"},
    "tavily_search_depth": {"label": "Tavily 搜索深度", "section": "agent/web_search"},
    "tavily_include_domains": {"label": "Tavily 域名白名单", "section": "agent/web_search"},
    "tavily_exclude_domains": {"label": "Tavily 域名黑名单", "section": "agent/web_search"},
    "tavily_search_country": {"label": "Tavily 搜索地区", "section": "agent/web_search"},
    "enable_search_memory": {"label": "记忆检索工具", "section": "agent/tool_toggles"},
    "enable_query_oni_wiki": {"label": "缺氧Wiki查询工具", "section": "agent/tool_toggles"},
    "enable_oni_rag_search": {"label": "缺氧RAG知识库工具", "section": "agent/tool_toggles"},
    "enable_get_system_time": {"label": "系统时间工具", "section": "agent/tool_toggles"},
    "enable_fetch_url": {"label": "URL获取工具", "section": "agent/tool_toggles"},
    "enable_skill_execution": {"label": "Skill 执行工具", "section": "agent/tool_toggles"},
    "enable_get_group_msg_history": {"label": "群聊历史消息工具", "section": "agent/tool_toggles"},
    "enable_get_friend_msg_history": {"label": "好友历史消息工具", "section": "agent/tool_toggles"},
    "enable_list_memes": {"label": "表情包列表工具", "section": "agent/tool_toggles"},
    "enable_get_meme_image": {"label": "表情包图片查看工具（按 ID）", "section": "agent/tool_toggles"},
    "enable_get_meme_image_by_keyword": {"label": "表情包图片查看工具（按关键词）", "section": "agent/tool_toggles"},
    "skill_enabled": {"label": "Skills 沙箱执行", "section": "agent/skills_sandbox"},
    "skill_worker_timeout": {"label": "Skill 执行超时(秒)", "section": "agent/skills_sandbox"},
    "skill_worker_memory_mb": {"label": "Worker 内存限制(MB)", "section": "agent/skills_sandbox"},
    "skill_max_workers": {"visibility": "read_only", "restart_required": True,
                          "label": "Worker 进程数", "section": "agent/skills_sandbox"},
    "skill_dir": {"visibility": "read_only", "restart_required": True,
                  "label": "Skill 目录", "section": "agent/skills_sandbox"},
    "enable_agent_only": {"label": "Agent-only 模式（回复工具化）", "section": "agent/reply"},
    "agent_only_admin_private": {"label": "仅管理员私聊（回滚灰度用）", "section": "agent/reply"},
    "enable_send_reply_tool": {"label": "回复工具（send_reply）", "section": "agent/tool_toggles"},
    "agent_only_fallback_send": {"label": "未调用回复工具时兜底发送", "section": "agent/reply"},
    "human_pacing_enabled": {"label": "拟人回复延迟", "section": "agent/reply"},
    "human_pacing_chars_per_sec": {"label": "拟人打字速度(字/秒)", "section": "agent/reply"},
    "human_pacing_min_delay": {"label": "拟人最小延迟(秒)", "section": "agent/reply"},
    "human_pacing_max_delay": {"label": "拟人最大延迟(秒)", "section": "agent/reply"},
    "human_pacing_jitter": {"label": "拟人抖动比例", "section": "agent/reply"},
    "typing_indicator_enabled": {"label": "输入中指示（平台支持时）", "section": "agent/reply"},
    "audit_fail_open_threshold": {"label": "审核失败熔断阈值(次)", "section": "agent/reply"},
    "agent_wait_max_seconds": {"label": "单次等待上限(秒)", "section": "agent/session"},
    "agent_debounce_ms": {"label": "消息聚合窗口(毫秒)", "section": "agent/session"},
    "agent_session_idle_seconds": {"label": "会话空闲回收(秒)", "section": "agent/session"},
    "agent_session_max_rounds": {"label": "会话最大轮次", "section": "agent/session"},
    "agent_session_dir": {"label": "会话快照目录", "section": "agent/session"},
    "agent_session_queue_max": {"label": "会话 inbox 上限", "section": "agent/session"},
    "agent_session_max_age_seconds": {"label": "会话快照保留上限(秒)", "section": "agent/session"},
    "enable_wait_tool": {"label": "等待工具（wait）", "section": "agent/tool_toggles"},
    "agent_session_max_concurrent": {"label": "跨会话并发上限", "section": "agent/session"},
    "agent_passive_reply_window_seconds": {"label": "被动回复窗口(秒)", "section": "agent/reply"},
    "agent_passive_reply_max_per_message": {"label": "同一消息最大回复次数", "section": "agent/reply"},
    "enable_agent_gate": {"label": "群聊决策闸门（P2）", "section": "agent/gate"},
    "agent_gate_min_interval_seconds": {"label": "最小发言间隔(秒)", "section": "agent/gate"},
    "agent_gate_max_replies_per_window": {"label": "窗口内最大发言数", "section": "agent/gate"},
    "agent_gate_window_seconds": {"label": "发言预算窗口(秒)", "section": "agent/gate"},
    "agent_daily_token_budget": {"label": "每日 token 上限（0=关闭）", "section": "agent/session"},
    "enable_agent_trace": {"label": "Agent 运行追踪", "section": "agent/trace"},
    "agent_trace_text_limit": {"label": "追踪文本上限(字符)", "section": "agent/trace"},
    "enable_agnes_image": {"label": "图像生成工具", "section": "agent/agnes_image"},
    "agnes_api_key": {"visibility": "write_only",
                      "label": "Agnes API Key", "section": "agent/agnes_image"},
    "agnes_base_url": {"label": "Agnes Base URL", "section": "agent/agnes_image"},
    "agnes_image_model": {"label": "图像模型", "section": "agent/agnes_image"},
    "agnes_image_size": {"label": "默认分辨率档位", "section": "agent/agnes_image"},
    "agnes_image_ratio": {"label": "默认画面比例", "section": "agent/agnes_image"},
    "agnes_image_timeout": {"label": "生成超时(秒)", "section": "agent/agnes_image"},
    "agnes_image_cooldown_seconds": {"label": "同会话生成冷却(秒)", "section": "agent/agnes_image"},
}
