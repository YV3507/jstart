# config/fields/agent.py
# =============================================================================
# Agent 与工具
# =============================================================================

ENABLE_AGENT = True
"""是否启用 Agent 模式。启用后，可根据 ENABLE_AGENT_ROUTING 决定是否走 Agent 路由。"""

ENABLE_AGENT_ROUTING = True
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
"""是否启用 Agent 插件系统。关闭后所有插件不再生效，即使插件文件存在于目录中。"""

PLUGIN_EXTERNAL_DIR = "data/plugins"
"""外部插件目录（相对于项目根目录）。用户将 .py 文件或包放入此目录后自动发现并注册。"""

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
"""是否启用《缺氧》Wiki 查询工具。启用后 Agent 可查询缺氧游戏 Wiki 攻略。"""

ENABLE_ONI_RAG_SEARCH = True
"""是否启用《缺氧》本地 RAG 知识库工具。启用后 Agent 可检索本地缺氧知识库。"""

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
