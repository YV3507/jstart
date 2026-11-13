# config/fields/qqbot.py
# =============================================================================
# 官方 QQ Bot（QQ 机器人开放平台）
#
# 说明：官方 bot 通过 AppID + AppSecret 换取 access_token 后调用 OpenAPI，
# 事件通过 WebSocket 或 Webhook 接收。用户/群标识是 openid（不是 QQ 号），
# 在 base/identity.py 中映射为 qqbot:u:<openid> / qqbot:g:<group_openid>。
#
# 安全：AppSecret 只在服务端使用，请通过 .env / 系统环境变量配置，
# 不要写入 config/settings.json 或提交到仓库。
# 修改 qqbot_enable 等需要重启进程才能生效。
# =============================================================================

QQBOT_ENABLE = False
"""是否启用官方 QQ Bot 适配器。修改此值需要重启进程。"""

QQBOT_APP_ID = ""
"""机器人 AppID（开放平台 → 开发设置 → 机器人信息）。"""

QQBOT_APP_SECRET = ""
"""机器人 AppSecret（开放平台 → 开发设置）。仅服务端使用，勿提交到仓库。"""

QQBOT_API_BASE = "https://api.bot.qq.com"
"""OpenAPI 基址。生产环境默认 api.bot.qq.com；沙箱环境可用 sandbox.api.sgroup.qq.com。"""

QQBOT_INTENTS = 33554432
"""事件订阅位图。默认 33554432（1<<25 = GROUP_AND_C2C_EVENT，群 @ 与单聊消息）。"""

QQBOT_SHARD_INDEX = 0
"""WebSocket 分片序号（从 0 开始，小于 qqbot_shard_count）。"""

QQBOT_SHARD_COUNT = 1
"""WebSocket 分片总数；单连接场景保持 1。"""

QQBOT_ALLOW_USERS = ""
"""
单聊白名单（逗号分隔的 user_openid 字符串）。
示例: "TEST_USER_OPENID_0000000000000000000001"
为空则允许所有用户使用机器人。
"""

QQBOT_ALLOW_GROUPS = ""
"""
群聊白名单（逗号分隔的 group_openid 字符串）。
为空则允许机器人在所有已加入的群中响应 @。
"""

QQBOT_PASSIVE_REPLY_MAX = 5
"""同一 msg_id 的被动回复次数上限（开放平台限制：5 分钟内最多 5 次）。"""

QQBOT_RATE_LIMIT_QPM = 30
"""主动消息发送频率限制（条/分钟）。被动回复不计入此配额，受平台频控约束。"""

QQBOT_ACTIVE_MESSAGES = False
"""是否允许主动消息（不依赖 msg_id 的发送）。默认关闭，仅按事件被动回复。"""

QQBOT_MEDIA_ENABLE = True
"""是否启用富媒体发送（图片/文件，需要先把资源上传到开放平台换取 file_info）。"""

QQBOT_RECEIVE_MODE = "websocket"
"""事件接收方式：``websocket``（长连接，默认）或 ``webhook``（HTTP 回调）。"""

QQBOT_WEBHOOK_PATH = "/qqbot/webhook"
"""Webhook 回调路径；需在开放平台管理端配置为同路径的 HTTPS 地址。"""

QQBOT_QUOTE_REPLY = True
"""被动回复时是否附加 message_reference 引用用户消息（取事件的 msg_idx）。"""

QQBOT_SEND_QUEUE_SIZE = 100
"""同一会话等待发送的队列上限；超出时拒绝发送，避免消息堆积。"""


# =============================================================================
# 字段元数据（FIELD_META）
#
# 见 config/field_meta.py。仅登记非默认元数据：
#   visibility（默认 read_write）/ label（默认自动生成）/ restart_required /
#   numeric_list / section（WebUI 展示位置，格式 "section/card"）。
# =============================================================================

FIELD_META = {
    "qqbot_enable": {"visibility": "read_write", "restart_required": True,
                     "label": "启用官方 QQ Bot", "section": "qqbot/qqbot_general"},
    "qqbot_app_id": {"label": "AppID", "section": "qqbot/qqbot_access"},
    "qqbot_app_secret": {"visibility": "write_only",
                         "label": "AppSecret", "section": "qqbot/qqbot_access"},
    "qqbot_api_base": {"label": "OpenAPI 基址", "section": "qqbot/qqbot_access"},
    "qqbot_intents": {"label": "事件订阅位图", "section": "qqbot/qqbot_access"},
    "qqbot_shard_index": {"label": "分片序号", "section": "qqbot/qqbot_access"},
    "qqbot_shard_count": {"label": "分片总数", "section": "qqbot/qqbot_access"},
    "qqbot_allow_users": {"label": "单聊白名单", "section": "qqbot/qqbot_access"},
    "qqbot_allow_groups": {"label": "群聊白名单", "section": "qqbot/qqbot_access"},
    "qqbot_passive_reply_max": {"label": "被动回复次数上限",
                                "section": "qqbot/qqbot_message"},
    "qqbot_rate_limit_qpm": {"label": "主动消息限流(条/分钟)",
                             "section": "qqbot/qqbot_message"},
    "qqbot_active_messages": {"label": "允许主动消息", "section": "qqbot/qqbot_message"},
    "qqbot_media_enable": {"label": "启用富媒体发送", "section": "qqbot/qqbot_message"},
    "qqbot_receive_mode": {"visibility": "read_only", "restart_required": True,
                           "label": "事件接收方式（websocket/webhook）",
                           "section": "qqbot/qqbot_general"},
    "qqbot_webhook_path": {"label": "Webhook 回调路径",
                           "section": "qqbot/qqbot_access"},
    "qqbot_quote_reply": {"label": "被动回复附带引用",
                          "section": "qqbot/qqbot_message"},
    "qqbot_send_queue_size": {"label": "会话发送队列上限",
                              "section": "qqbot/qqbot_message"},
}
