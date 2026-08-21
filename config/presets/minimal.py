# config/presets/minimal.py
"""
最小化配置预设（作为所有预设的合并基底）。

仅保留核心对话能力，关闭全部可选功能（内容审核、路由、长期记忆、
Agent、联网搜索、WebUI 等），适合 1C1G 低配云服务器或功能子集验证。

config/presets/__init__.py 以本预设的 suggested_overrides 作为基底，
与其他预设的差异项合并生成完整 overrides。
"""
# 注意：仅保留与字段默认值不同的覆盖项（no-op 覆盖已于 2026-08-01 清理）
PRESET = {
    "description": "最小化配置 — 仅保留核心对话，关闭所有可选功能。适合 1C1G 低配云服务器或功能验证",
    "scenario": "低配服务器 / 测试环境 / 功能子集验证",
    "suggested_overrides": {
        "FORWARD_THRESHOLD": 200,
        "ENABLE_FORWARD_CONTEXT": False,
        "CONTEXT_MAX_TURNS": 3,
        "SHORT_TERM_MEMORY_SUMMARY_THRESHOLD": 0,
        "ENABLE_INPUT_AUDIT": False,
        "ENABLE_OUTPUT_AUDIT": False,
        "ENABLE_ADAPTIVE_ROUTING": False,
        "ENABLE_LONG_TERM_MEMORY": False,
        "MEMORY_SUMMARY_ENABLE": False,
        "ENABLE_CONTEXT_SECURITY_SCAN": False,
        "ENABLE_MEME_DECISION": False,
        "RATELIMIT_MAX_REQUESTS": 10,
        "GLOBAL_RATELIMIT_REQUESTS": 20,
        "ENABLE_AGENT": False,
        "ENABLE_WEB_SEARCH": False,
        "ENABLE_SEARCH_MEMORY": False,
        "ENABLE_QUERY_ONI_WIKI": False,
        "ENABLE_ONI_RAG_SEARCH": False,
        "IMAGE_CAPTION_PROVIDER": "mock",
        "IMAGE_DOWNLOAD_CONCURRENCY": 1,
        "OCR_CONCURRENCY": 1,
        "WEBUI_ENABLED": False,
    }
}
