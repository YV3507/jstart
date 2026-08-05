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

ENABLE_MEME_DECISION = True
"""是否启用表情包决策。启用后根据回复内容自动匹配并发送合适的表情包。"""

MEME_LIST_PAGE_SIZE = 10
"""表情包列表每页显示数量。供 WebUI 或命令分页展示表情包使用。"""
