# config/fields/interaction.py
# =============================================================================
# 互动与表情
# =============================================================================

POKE_RESPONSE_ENABLE = True
"""是否启用戳一戳（Poke）回复。用户戳机器人时自动回复。"""

POKE_RESPONSE_MODE = "poke_back"
"""戳一戳回复模式。"poke_back" — 回戳用户；"reply_message" — 回复文字消息。"""

POKE_RESPONSE_MESSAGE = "怎么了吗"
"""戳一戳回复文字内容。POKE_RESPONSE_MODE 为 "reply_message" 时发送此文本。"""

ENABLE_AUTO_COLLECT_MEME = False
"""是否自动收集表情包。启用后自动下载并存储群聊中出现的自定义表情（非 QQ 官方表情）。"""

ENABLE_AUTO_LEARN_MFACE = False
"""是否自动学习表情包映射。启用后自动建立收藏表情的标签与图片哈希的对应关系。"""

MEME_STORAGE_PATH = "data/memes/images"
"""表情包图片存储目录。自动收集的表情图片保存到该路径下。"""

MEME_LIST_PAGE_SIZE = 10
"""表情包列表每页显示数量。供 WebUI 或命令分页展示表情包使用。"""

# 已删除：ENABLE_MEME_DECISION（"LLM表情决策"）。
# 该开关从未被任何代码消费——表情包的解析与发送由 MessageSender + MemeService
# 直接完成，链路中没有 LLM 决策环节（core/services/meme.py 无相关逻辑）。
# 需要真正的 LLM 表情决策时应先实现功能，再补配置项与元数据。


# =============================================================================
# 字段元数据（FIELD_META）
#
# 见 config/field_meta.py。仅登记非默认元数据：
#   visibility（默认 read_write）/ label（默认自动生成）/ restart_required /
#   numeric_list / section（WebUI 展示位置，格式 "section/card"）。
# 新增配置项时在此补一条记录即可，无需再改 constants / config_sections。
# =============================================================================

FIELD_META = {
    "poke_response_enable": {"label": "响应戳一戳", "section": "interaction/poke"},
    "poke_response_mode": {"label": "响应模式", "section": "interaction/poke"},
    "poke_response_message": {"label": "响应内容", "section": "interaction/poke"},
    "enable_auto_collect_meme": {"label": "自动收集表情包", "section": "interaction/meme"},
    "enable_auto_learn_mface": {"label": "自动学习商城表情", "section": "interaction/meme"},
    "meme_storage_path": {"visibility": "read_only",
                          "label": "表情包存储路径", "section": "interaction/meme"},
    "meme_list_page_size": {"label": "表情列表分页大小", "section": "interaction/meme"},
}
