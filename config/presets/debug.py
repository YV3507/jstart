# config/presets/debug.py
"""
调试开发预设（Delta：相对于 minimal 的差异项）

完整 overrides 由 config/presets/__init__.py 自动合并 minimal 基底生成。
"""

PRESET = {
    "description": "调试开发模式 — DEBUG 日志级别、宽松限制、快速超时、关闭安全扫描以减少开发干扰。适合本地开发调试",
    "scenario": "本地开发 / 调试测试 / 功能迭代",
    "suggested_overrides": {
        "LOG_LEVEL": "DEBUG",
        "ENABLE_FORWARD_CONTEXT": True,
        "CONTEXT_MAX_TURNS": 10,
        "CONTEXT_EXPIRE_TIME": 3600,
        "MESSAGE_DEDUP_TTL": 10,
        "PARSE_CACHE_TTL": 5,
        "PARSE_CACHE_SIZE": 50,
        "ROUTING_TIMEOUT": 30,
        "ROUTING_RETRIES": 1,
        "ENABLE_LONG_TERM_MEMORY": True,
        "MEMORY_SEARCH_RECENT_EXCLUDE_SECONDS": 0,
        "POKE_RESPONSE_MODE": "reply_message",
        "POKE_RESPONSE_MESSAGE": "叽！开发者在调试中～",
        "ENABLE_MEME_DECISION": True,
        "ENABLE_RATELIMIT": False,
        "GLOBAL_RATELIMIT_ENABLE": False,
        "ENABLE_AGENT": True,
        "ENABLE_AGENT_ROUTING": True,
        "AGENT_MAX_ITERATIONS": 3,
        "AGENT_TIMEOUT": 60,
        "AGENT_TOOL_TIMEOUT": 10,
        "ENABLE_WEB_SEARCH": True,
        "ENABLE_SEARCH_MEMORY": True,
        "ENABLE_QUERY_ONI_WIKI": True,
        "ENABLE_ONI_RAG_SEARCH": True,
        "WEB_SEARCH_MAX_RESULTS": 5,
        "MAX_MESSAGE_LENGTH": 4000,
        "WEBUI_ENABLED": True,
        "WEBUI_TOKEN_EXPIRE_HOURS": 72,
        "WEBUI_CORS_ORIGINS": ["http://localhost:3000"],
    },
}
