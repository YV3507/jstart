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
