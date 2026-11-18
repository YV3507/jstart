# config/config_sections.py
"""
WebUI 配置页面的分节与卡片元数据（CONFIG_SECTIONS）。

分节与卡片骨架（key/label/icon）为 UI 布局信息，在此手工维护；
各卡片内的字段归属由 config.field_meta 派生（来源：config/fields/*.py
的 FIELD_META 中 section 项，格式为 "section/card"），按字段声明顺序
自动填充，无需在卡片中重复列出字段名。

注意：卡片内字段顺序由各字段模块 FIELD_META 的声明顺序决定（模块按
字母序聚合）；跨模块卡片（如 llm/chat、message/context、ratelimit/
user_ratelimit）的字段顺序可能与历史手工顺序不同，属预期行为。
"""
from config.field_meta import FIELD_SECTIONS

# 分节与卡片骨架（UI 布局信息）。卡片顺序即 WebUI 展示顺序。
_SECTION_SKELETON = [
    {
        "key": "basic",
        "label": "基础服务",
        "icon": "SettingOutlined",
        "cards": [
            {"key": "service", "label": "服务配置"},
            {"key": "container", "label": "容器路径"},
            {"key": "onebot", "label": "OneBot 适配器"},
        ]
    },
    {
        "key": "access",
        "label": "权限白名单",
        "icon": "SafetyOutlined",
        "cards": [
            {"key": "admin", "label": "管理员"},
            {"key": "whitelist", "label": "私聊黑白名单"},
            {"key": "group", "label": "白名单群"},
            {"key": "keyword", "label": "关键词触发"},
            {"key": "peer", "label": "来源选择器"},
        ]
    },
    {
        "key": "llm",
        "label": "LLM 模型",
        "icon": "RobotOutlined",
        "cards": [
            {"key": "connection", "label": "连接配置"},
            {"key": "effort", "label": "Effort 级别（资源预算）"},
            {"key": "cache", "label": "缓存监控"},
            {"key": "chat", "label": "对话设置"},
            {"key": "mermaid", "label": "Mermaid 图表渲染"},
        ]
    },
    {
        "key": "message",
        "label": "消息处理",
        "icon": "MessageOutlined",
        "cards": [
            {"key": "processing", "label": "消息处理"},
            {"key": "aggregation", "label": "消息语义聚集"},
            {"key": "context", "label": "短期上下文"},
            {"key": "context_summary", "label": "短期摘要"},
        ]
    },
    {
        "key": "vision",
        "label": "视觉识别",
        "icon": "EyeOutlined",
        "cards": [
            {"key": "ocr", "label": "OCR 文字识别"},
            {"key": "image_caption", "label": "图像内容理解"},
        ]
    },
    {
        "key": "security",
        "label": "安全审核",
        "icon": "SecurityScanOutlined",
        "cards": [
            {"key": "audit", "label": "内容审核"},
            {"key": "routing", "label": "智能路由与注入检测"},
            {"key": "context_scan", "label": "上下文安全扫描"},
            {"key": "auto_blacklist", "label": "自动黑名单"},
        ]
    },
    {
        "key": "memory",
        "label": "长期记忆",
        "icon": "DatabaseOutlined",
        "cards": [
            {"key": "general", "label": "通用配置"},
            {"key": "embedding", "label": "嵌入模型"},
            {"key": "chromadb", "label": "ChromaDB 配置"},
            {"key": "file_memory", "label": "文件记忆存储"},
            {"key": "rag_search", "label": "检索与重排序"},
        ]
    },
    {
        "key": "interaction",
        "label": "互动娱乐",
        "icon": "SmileOutlined",
        "cards": [
            {"key": "poke", "label": "戳一戳"},
            {"key": "meme", "label": "表情包"},
        ]
    },
    {
        "key": "ratelimit",
        "label": "限流控制",
        "icon": "DashboardOutlined",
        "cards": [
            {"key": "user_ratelimit", "label": "用户级限流"},
            {"key": "global_ratelimit", "label": "全局 API 限流"},
        ]
    },
    {
        "key": "agent",
        "label": "Agent 工具",
        "icon": "ToolOutlined",
        "cards": [
            {"key": "agent_config", "label": "Agent 配置"},
            {"key": "water_level", "label": "上下文水位管理"},
            {"key": "web_search", "label": "联网搜索"},
            {"key": "agnes_image", "label": "图像生成"},
            {"key": "tool_toggles", "label": "工具独立开关"},
            {"key": "reply", "label": "回复与拟人"},
            {"key": "session", "label": "会话与等待"},
            {"key": "gate", "label": "决策闸门与预算"},
            {"key": "skills_sandbox", "label": "Skills 沙箱执行"},
            {"key": "trace", "label": "运行追踪"},
        ]
    },
    {
        "key": "webui",
        "label": "WebUI 管理",
        "icon": "DesktopOutlined",
        "cards": [
            {"key": "webui_access", "label": "访问配置"},
            {"key": "webui_app", "label": "移动端 App"},
        ]
    },
    {
        "key": "wechat",
        "label": "微信桥接",
        "icon": "WechatOutlined",
        "cards": [
            {"key": "wechat_general", "label": "基础配置"},
            {"key": "wechat_heartbeat", "label": "心跳保活"},
            {"key": "wechat_meme", "label": "表情包映射"},
        ]
    },
    {
        "key": "qqbot",
        "label": "官方 QQ Bot",
        "icon": "QqOutlined",
        "cards": [
            {"key": "qqbot_general", "label": "基础配置"},
            {"key": "qqbot_access", "label": "开放平台凭据"},
            {"key": "qqbot_message", "label": "消息与限流"},
        ]
    },
]


def _build_sections() -> list[dict]:
    """根据骨架与 FIELD_SECTIONS 组装 CONFIG_SECTIONS，字段归属自动填充。"""
    sections = []
    for section in _SECTION_SKELETON:
        cards = []
        for card in section["cards"]:
            card_key = f"{section['key']}/{card['key']}"
            fields = [name for name, locs in FIELD_SECTIONS.items() if card_key in locs]
            cards.append({**card, "fields": fields})
        sections.append({**section, "cards": cards})
    return sections


CONFIG_SECTIONS: list[dict] = _build_sections()
