# config/fields/access.py
# =============================================================================
# 管理员与白名单
# =============================================================================

ADMIN_IDS = [987654321]
"""管理员 QQ 号列表。管理员默认拥有所有命令权限和限流豁免权限。"""

ADMIN_RATELIMIT_EXEMPTION = False
"""管理员是否豁免限流限制。启用后管理员不受用户级和全局限流规则约束。"""

ALLOWED_GROUP_IDS = {987654321, 123456789}
"""允许机器人响应的群聊 ID 集合。仅当群号在此集合中时，机器人才会处理该群消息。"""

ALLOWED_FRIEND_IDS = {987654321, 123456789}
"""允许机器人响应的好友/用户 ID 集合。结合 PRIVATE_CHAT_LIST_MODE 控制私聊访问。"""

PRIVATE_CHAT_LIST_MODE = "whitelist"
"""私聊列表模式。"whitelist" — 仅允许 ALLOWED_FRIEND_IDS 中的用户；"blacklist" — 禁止 ALLOWED_FRIEND_IDS 中的用户（名单取反）。"""

BLACKLIST_USER_IDS = []
"""用户黑名单列表。此列表中的用户（私聊或群聊）将被机器人忽略。"""


# =============================================================================
# 最近来源（WebUI 选择器数据源）
# =============================================================================

PEER_ACTIVITY_ENABLED = True
"""是否记录机器人最近接收到的消息来源（用户/群），供 WebUI 白名单选择器使用。"""

PEER_ACTIVITY_TTL_DAYS = 30
"""来源记录保留天数（超过后自动清理）。"""

PEER_ACTIVITY_MAX_ENTRIES = 500
"""来源记录最大条数（超出时淘汰最久未活跃的记录）。"""

PEER_ACTIVITY_PATH = "data/peer_activity.json"
"""来源记录持久化文件路径（相对项目根目录；data/ 已被 gitignore）。"""


# =============================================================================
# 关键词触发
# =============================================================================

ENABLE_KEYWORD_TRIGGER = True
"""是否启用关键词触发。启用后，消息中包含关键词即可触发机器人回复（无需 @）。"""

KEYWORD_LIST = ["Jia", "小叽"]
"""触发关键词列表。消息中包含任一关键词（匹配模式由 KEYWORD_MATCH_MODE 决定）即触发机器人。"""

KEYWORD_MATCH_MODE = "contain"
"""关键词匹配模式："contain" — 消息包含关键词即触发；"exact" — 消息完全等于关键词才触发；"regex" — 关键词按正则表达式匹配。"""

KEYWORD_AT_PRIORITY = True
"""@优先于关键词。启用后，@机器人的消息即使不含关键词也触发；禁用后，必须同时满足 @ 和关键词条件。"""


# =============================================================================
# 字段元数据（FIELD_META）
#
# 见 config/field_meta.py。仅登记非默认元数据：
#   visibility（默认 read_write）/ label（默认自动生成）/ restart_required /
#   numeric_list / section（WebUI 展示位置，格式 "section/card"）。
# 新增配置项时在此补一条记录即可，无需再改 constants / config_sections。
# =============================================================================

FIELD_META = {
    "admin_ids": {"numeric_list": True,
                  "picker": "user",
                  "label": "管理员QQ号",
                  "section": ["access/admin", "ratelimit/user_ratelimit"]},
    "admin_ratelimit_exemption": {"label": "管理员豁免限流",
                                  "section": ["access/admin", "ratelimit/user_ratelimit"]},
    "allowed_group_ids": {"numeric_list": True, "picker": "group",
                          "label": "允许群号", "section": "access/group"},
    "allowed_friend_ids": {"numeric_list": True, "picker": "user",
                           "label": "聊天对象", "section": "access/whitelist"},
    "private_chat_list_mode": {"label": "私聊列表模式", "section": "access/whitelist"},
    "blacklist_user_ids": {"numeric_list": True, "picker": "user",
                           "label": "用户黑名单", "section": "access/whitelist"},
    "enable_keyword_trigger": {"label": "关键词触发", "section": "access/keyword"},
    "keyword_list": {"label": "关键词列表", "section": "access/keyword"},
    "keyword_match_mode": {"label": "匹配模式", "section": "access/keyword"},
    "keyword_at_priority": {"label": "@优先于关键词", "section": "access/keyword"},
    "peer_activity_enabled": {"label": "记录最近消息来源", "section": "access/peer"},
    "peer_activity_ttl_days": {"label": "来源记录保留天数", "section": "access/peer"},
    "peer_activity_max_entries": {"label": "来源记录最大条数", "section": "access/peer"},
    "peer_activity_path": {"label": "来源记录文件路径", "section": "access/peer"},
}

