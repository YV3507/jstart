# config/presets/balanced.py
"""
均衡配置预设（Delta：相对于 minimal 的差异项）

定位：适当阉割高级特性 — 保留核心能力（内容审核、自适应路由、长期记忆、
Agent、WebUI、OCR），关闭依赖外部 API 的重量级高级特性（联网搜索、
图像描述、知识库检索、重排序），换取更低的资源与 API 消耗。

完整 overrides 由 config/presets/__init__.py 自动合并 minimal 基底生成。
"""

PRESET = {
    "description": "均衡配置 — 适当阉割高级特性（联网搜索/图像描述/知识库/重排序），保留核心能力。适合 1C2G 或追求更省的 2C2G 服务器",
    "scenario": "日常使用 / 低配服务器 / 资源效率优先",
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
        # 重排序为高级特性，均衡档关闭以节省 API 调用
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
        "AGENT_MEMORY_TRUNC_SINGLE": 500,
        "AGENT_MEMORY_TRUNC_TOTAL": 2000,
        "WEBUI_TOKEN_EXPIRE_HOURS": 8,
        "WEBUI_MAX_LOGIN_ATTEMPTS": 5,
        # ── 相比 full 阉割的高级特性（保持 minimal 基底默认关闭，无需重复覆盖）──
        # ENABLE_WEB_SEARCH / ENABLE_SEARCH_MEMORY / ENABLE_QUERY_ONI_WIKI /
        # ENABLE_ONI_RAG_SEARCH 保持 False（无联网搜索、无知识库检索）
        # IMAGE_CAPTION_PROVIDER 保持 mock（无图像描述）
    },
}
