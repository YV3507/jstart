# config/fields/ratelimit.py
# =============================================================================
# 限流策略
# =============================================================================

ENABLE_RATELIMIT = True
"""是否启用用户级限流。限制每个用户在时间窗口内的最大请求次数。"""

RATELIMIT_WINDOW = 60
"""用户级限流时间窗口（秒）。"""

RATELIMIT_MAX_REQUESTS = 5
"""用户级限流时间窗口内最大请求次数。用户在 RATELIMIT_WINDOW 秒内最多发送 RATELIMIT_MAX_REQUESTS 条消息。"""

RATELIMIT_MESSAGE = ""
"""用户触发限流时的提示消息。留空则使用默认提示。"""

GLOBAL_RATELIMIT_ENABLE = True
"""是否启用全局限流。限制所有用户在同一时间窗口内的总请求次数，用于保护后端 API。"""

GLOBAL_RATELIMIT_REQUESTS = 30
"""全局限流时间窗口内最大请求次数。"""

GLOBAL_RATELIMIT_WINDOW = 30
"""全局限流时间窗口（秒）。"""


# =============================================================================
# 字段元数据（FIELD_META）
#
# 见 config/field_meta.py。仅登记非默认元数据：
#   visibility（默认 read_write）/ label（默认自动生成）/ restart_required /
#   numeric_list / section（WebUI 展示位置，格式 "section/card"）。
# 新增配置项时在此补一条记录即可，无需再改 constants / config_sections。
# =============================================================================

FIELD_META = {
    "enable_ratelimit": {"label": "用户限流", "section": "ratelimit/user_ratelimit"},
    "ratelimit_window": {"label": "时间窗口(秒)", "section": "ratelimit/user_ratelimit"},
    "ratelimit_max_requests": {"label": "窗口最大请求数", "section": "ratelimit/user_ratelimit"},
    "ratelimit_message": {"label": "限流提示", "section": "ratelimit/user_ratelimit"},
    "global_ratelimit_enable": {"label": "全局限流", "section": "ratelimit/global_ratelimit"},
    "global_ratelimit_window": {"label": "全局时间窗口(秒)", "section": "ratelimit/global_ratelimit"},
    "global_ratelimit_requests": {"label": "全局窗口请求数", "section": "ratelimit/global_ratelimit"},
}
