# config/fields/message.py
# =============================================================================
# 消息处理
# =============================================================================

FORWARD_THRESHOLD = 150
"""合并转发阈值（字符数）。当消息文本长度超过此值时，自动转为合并转发消息发送，避免单条消息过长。"""

TEXT_IMAGE_FALLBACK = True
"""文字卡片降级。协议不支持合并转发时，把超长文本渲染为图片卡片发送，避免刷屏。"""

TEXT_IMAGE_THRESHOLD = 600
"""文字卡片触发阈值（字符数）。协议不支持合并转发且文本超过此值时，改为渲染图片卡片。"""

TEXT_IMAGE_WIDTH = 720
"""文字卡片宽度（像素）。仅影响降级图片的排版宽度。"""

TEXT_IMAGE_FONT_PATH = ""
"""文字卡片字体路径。留空则自动探测常见中文字体（文泉驿/Noto/微软雅黑等）。"""

TEXT_IMAGE_CACHE_DIR = "data/text_card_cache"
"""文字卡片图片缓存目录。按内容哈希缓存，同一回复不会重复渲染。"""

MESSAGE_DEDUP_TTL = 60
"""消息去重窗口（秒）。在此时间窗口内收到相同消息内容视为重复，跳过处理。"""

MESSAGE_DEDUP_MAXSIZE = 10000
"""消息去重缓存容量。最大缓存的消息 ID 数量，超限时淘汰最早的记录。"""

ENABLE_REPLY_CONTEXT = True
"""是否开启引用回复解析。启用后，机器人会解析用户引用回复中的原始消息作为上下文。"""

ENABLE_FORWARD_CONTEXT = True
"""是否开启合并转发解析。启用后，机器人会解析合并转发消息中的多条消息作为上下文。"""

REPLY_MAX_DEPTH = 3
"""引用回复解析递归深度。限制递归追查被引用消息的层数，防止循环引用导致性能问题。"""

MAX_CONTEXT_LENGTH = 2000
"""上下文消息总长度上限（字符数）。引用/转发消息解析为上下文时，所有消息文本总长度超过此值则截断。"""

PARSE_CACHE_TTL = 300
"""消息解析结果缓存有效期（秒）。引用/转发解析结果会被缓存，此期间内相同消息直接使用缓存。"""

PARSE_CACHE_SIZE = 500
"""消息解析结果缓存容量。最大缓存的消息解析结果数量。"""


# =============================================================================
# 短期上下文
# =============================================================================

CONTEXT_MAX_TURNS = 5
"""短期上下文保留的最大对话轮数。超过此轮数时丢弃最早的消息（保留 2 * N 条消息记录）。"""

CONTEXT_EXPIRE_TIME = 600
"""短期上下文过期时间（秒）。对话在超过此时间内无新消息后自动过期清除。"""

CONTEXT_MAX_CONVERSATIONS = 500
"""短期上下文最大会话数。同时维护的对话数量超过此值时淘汰最旧的会话。"""

SHORT_TERM_MEMORY_SUMMARY_THRESHOLD = 100
"""短期记忆摘要触发阈值（字符数）。对话消息总长度超过此值时触发自动摘要生成。设为 0 禁用。"""

SHORT_TERM_MEMORY_SUMMARY_CONCURRENCY = 2
"""短期记忆摘要生成最大并发数。限制同时进行摘要生成的协程数。"""

SHORT_TERM_MEMORY_SUMMARY_MODEL = "deepseek-v4-flash"
"""短期记忆摘要所用模型名称。"""

SHORT_TERM_MEMORY_SUMMARY_TEMPERATURE = 0.3
"""短期记忆摘要的 temperature 参数。低温度（0.3）确保摘要内容稳定、聚焦关键信息。"""

SHORT_TERM_MEMORY_SUMMARY_PROMPT = """
请将以下内容总结为简洁的摘要，保留关键信息。不要添加无关内容。

内容：
{content}

摘要：
"""
AGENT_HISTORY_MAX_MSGS = 30
"""Agent 短期上下文保留的最大消息条数。Agent 对话历史超过此数量时截断，避免上下文过长。"""

HOT_MIGRATION_PERSONAL_KW = (
    "我叫", "我是", "我的名字", "我今年", "我来自", "我住在",
    "我是一位", "我从事", "我在", "我有",
)
"""热迁移评分 — 个人信息关键词（高价值，+2.0 分）。匹配这些关键词的消息更倾向写入长期记忆。"""

HOT_MIGRATION_OPINION_KW = (
    "我喜欢", "我不喜欢", "我更喜欢", "我最喜欢", "我讨厌",
    "我推荐", "我觉得", "我认为", "我的看法", "我的观点",
    "我建议", "我同意", "我反对",
)
"""热迁移评分 — 偏好与观点关键词（中高价值，+1.5 分）。"""

HOT_MIGRATION_FACT_KW = (
    "我做了", "我去过", "我吃过", "我看过", "我读过", "我学过",
    "我正在", "我打算", "我要去", "我想去", "我记得", "我发现",
    "我已经", "我还没",
)
"""热迁移评分 — 事实与经历关键词（中价值，+1.5 分）。"""

HOT_MIGRATION_GREETING_SIGNALS = ("你好", "你好呀", "嗨", "hi", "hello")
"""热迁移评分 — 助手回复寒暄信号。匹配这些关键词的短回复不认为是实质性内容。"""

HOT_MIGRATION_SCORE_THRESHOLD = 2.0
"""热迁移评分阈值。综合得分 >= 此值时消息被判定为值得迁移到长期记忆。"""


# =============================================================================
# 消息语义聚集
# =============================================================================

ENABLE_MESSAGE_AGGREGATION = True
"""是否启用消息语义聚集。启用后，短时间内同一用户的连续消息会被聚合成一条处理。"""

MESSAGE_AGGREGATION_TIMEOUT = 3.0
"""消息聚集等待超时（秒）。从接收到最后一条消息开始计时，超时后触发聚集处理。"""

MESSAGE_AGGREGATION_MAX_SEGMENTS = 10
"""消息聚集最大片段数。超过此数量立即触发聚集，不再等待超时。"""

MESSAGE_AGGREGATION_SEPARATOR = "\n"
"""消息聚集时各片段之间的连接符。默认换行，可改为空格或空行。"""


# =============================================================================
# 字段元数据（FIELD_META）
#
# 见 config/field_meta.py。仅登记非默认元数据：
#   visibility（默认 read_write）/ label（默认自动生成）/ restart_required /
#   numeric_list / section（WebUI 展示位置，格式 "section/card"）。
# 新增配置项时在此补一条记录即可，无需再改 constants / config_sections。
# =============================================================================

FIELD_META = {
    "forward_threshold": {"label": "合并转发阈值", "section": "message/processing"},
    "text_image_fallback": {"label": "文字卡片降级", "section": "message/processing"},
    "text_image_threshold": {"label": "文字卡片阈值", "section": "message/processing"},
    "text_image_width": {"label": "文字卡片宽度", "section": "message/processing"},
    "text_image_font_path": {"label": "文字卡片字体路径", "section": "message/processing"},
    "text_image_cache_dir": {"label": "文字卡片缓存目录", "section": "message/processing"},
    "message_dedup_ttl": {"label": "去重窗口(秒)", "section": "message/processing"},
    "message_dedup_maxsize": {"label": "去重缓存容量", "section": "message/processing"},
    "enable_reply_context": {"label": "解析引用消息", "section": "message/processing"},
    "enable_forward_context": {"label": "解析转发消息", "section": "message/processing"},
    "reply_max_depth": {"label": "递归深度", "section": "message/processing"},
    "enable_message_aggregation": {"label": "消息语义聚集", "section": "message/aggregation"},
    "message_aggregation_timeout": {"label": "聚集等待超时(秒)", "section": "message/aggregation"},
    "message_aggregation_max_segments": {"label": "最大聚集片段数", "section": "message/aggregation"},
    "message_aggregation_separator": {"label": "片段连接符", "section": "message/aggregation"},
    "context_max_turns": {"label": "上下文最大轮数", "section": "message/context"},
    "context_expire_time": {"label": "上下文过期时间(秒)", "section": "message/context"},
    "context_max_conversations": {"label": "最大会话数", "section": "message/context"},
    "max_context_length": {"label": "上下文最大长度", "section": "message/context"},
    "parse_cache_ttl": {"label": "解析缓存TTL(秒)", "section": "message/context"},
    "parse_cache_size": {"label": "解析缓存容量", "section": "message/context"},
    "agent_history_max_msgs": {"label": "Agent历史消息最大条数", "section": "message/context"},
    "short_term_memory_summary_threshold": {"label": "短消息摘要阈值(字符)", "section": "message/context_summary"},
    "short_term_memory_summary_concurrency": {"label": "摘要并发数", "section": "message/context_summary"},
    "short_term_memory_summary_model": {"label": "摘要模型", "section": "message/context_summary"},
    "short_term_memory_summary_temperature": {"label": "摘要温度", "section": "message/context_summary"},
    "short_term_memory_summary_prompt": {"label": "短期摘要提示词", "section": "message/context_summary"},
}
