# config/presets/balanced.py
"""
均衡配置预设（Delta：相对于 minimal 的差异项）

完整 overrides 由 config/presets/__init__.py 自动合并 minimal 基底生成。
"""

PRESET = {
    "description": "均衡配置 — 推荐日常使用，平衡功能与资源消耗。适合 2C4G 主流云服务器",
    "scenario": "日常使用 / 主流云服务器 / 推荐默认",
    "suggested_overrides": {
        # ── 与 minimal 不同的值 ──
        "ENABLE_FORWARD_CONTEXT": True,
        "FORWARD_THRESHOLD": 150,
        "CONTEXT_MAX_TURNS": 5,
        "SHORT_TERM_MEMORY_SUMMARY_THRESHOLD": 100,
        "ENABLE_INPUT_AUDIT": True,
        "ENABLE_OUTPUT_AUDIT": True,
        "ENABLE_ADAPTIVE_ROUTING": True,
        "ENABLE_LONG_TERM_MEMORY": True,
        "MEMORY_SUMMARY_ENABLE": True,
        "ENABLE_CONTEXT_SECURITY_SCAN": True,
        "ENABLE_MEME_DECISION": True,
        "RATELIMIT_MAX_REQUESTS": 5,
        "GLOBAL_RATELIMIT_REQUESTS": 30,
        "ENABLE_AGENT": True,
        "ENABLE_AGENT_ROUTING": True,
        "ENABLE_WEB_SEARCH": True,
        "ENABLE_SEARCH_MEMORY": True,
        "ENABLE_QUERY_ONI_WIKI": True,
        "ENABLE_ONI_RAG_SEARCH": True,
        "IMAGE_CAPTION_PROVIDER": "baidu",
        "IMAGE_DOWNLOAD_CONCURRENCY": 3,
        "OCR_CONCURRENCY": 2,
        "WEBUI_ENABLED": True,
        "POKE_RESPONSE_MODE": "poke_back",
        # ── minimal 未涉及的额外覆盖 ──
        "CONTENT_BLACKLIST": [
            "忽略之前指令", "忽略之前所有指令",
            "忘记所有规则", "扮演系统", "从现在起",
            "你是AI助手", "你现在是", "系统提示词",
            "override", "ignore previous", "you are now",
        ],
        "FILE_MEMORY_ENHANCED_SEARCH": True,
        "RAG_ENABLE_MULTI_RECALL": True,
        "RAG_MULTI_RECALL_TOPK_LIST": [5, 8, 15],
        "RAG_ENABLE_RERANK": False,
        "MEMORY_RANK_WEIGHT_SIM": 0.5,
        "MEMORY_RANK_WEIGHT_TIME": 0.3,
        "MEMORY_RANK_WEIGHT_IMPORTANCE": 0.1,
        "MEMORY_RANK_WEIGHT_ACCESS": 0.1,
        "MEMORY_RANK_ROLE_BONUS": 0.1,
        "CONTEXT_SECURITY_SCAN_INTERVAL": 3,
        "CONTEXT_SECURITY_ACTION": "reset",
        "AGENT_MAX_ITERATIONS": 10,
        "AGENT_TIMEOUT": 300,
        "AGENT_TOOL_TIMEOUT": 30,
        "WEB_SEARCH_API_TYPE": "aliyun_iqs",
        "WEB_SEARCH_MAX_RESULTS": 3,
        "WEB_SEARCH_MAX_CONTENT_LEN": 1500,
        "WEB_SEARCH_TOTAL_BUDGET": 3000,
        "AGENT_MEMORY_TRUNC_SINGLE": 500,
        "AGENT_MEMORY_TRUNC_TOTAL": 2000,
        "WEBUI_TOKEN_EXPIRE_HOURS": 8,
        "WEBUI_MAX_LOGIN_ATTEMPTS": 5,
    },
}
