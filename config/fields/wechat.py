# config/fields/wechat.py
# =============================================================================
# 微信桥接（WeChat Bridge）
#
# 注意：微信桥接配置仅在 wechat_enable=true 时生效。
# 修改 wechat_enable 需要重启进程才能生效。
# wechat_fake_qq_base 建议使用 800000000 开始号段，避免与真实 QQ 号冲突。
# 映射后的伪 QQ 号需加入 ALLOWED_FRIEND_IDS 中才能被机器人响应。
# =============================================================================

WECHAT_ENABLE = True
"""是否启用微信桥接服务。修改此值需要重启进程。"""

WECHAT_ALLOW_USERS = ""
"""
微信用户白名单（逗号分隔的用户 ID 字符串）。
示例: "user_abc123,user_def456"
为空则允许所有微信用户使用机器人。
"""

WECHAT_RATE_LIMIT = 10
"""微信消息发送频率限制（每分钟最多 N 条）。设为 0 或负数则不限速。"""

WECHAT_FAKE_QQ_BASE = 800000000
"""
伪 QQ 号段基址。

每个微信用户的 user_id 会被映射为 {wechat_fake_qq_base} + hash_offset(0~99999)。
映射后的伪 QQ 号需加入项目配置 ALLOWED_FRIEND_IDS 中才能被机器人响应。
建议使用 800000000 开始的号段，避免与真实 QQ 号冲突。
"""

WECHAT_DEGRADE_MODE = "normal"
"""
降级模式配置项（normal / text_only）。

- normal    ：保留 [表情:标签] 标记，非文本段替换为文字描述
              （发送时会查询 memes.db 解析图片表情标签）
- text_only ：所有非文本段统一替换为 [图片]/[语音]/[表情] 等通用文字标记
              （跳过表情标签解析，发送体积更小）
"""

WECHAT_MEME_DB_PATH = ""
"""
主项目表情包数据库路径（可选）。

默认使用主项目 data/memes/memes.db，通常无需修改。
设置后用于将微信图片哈希映射为标签。
"""

WECHAT_HEARTBEAT_INTERVAL = 79200
"""
心跳间隔（秒），默认 79200（22 小时）。

微信 iLink 连接若 24 小时无活动会自动断开，因此需在此前主动发送保活消息。
设为 0 则禁用心跳保活机制。
"""

WECHAT_HEARTBEAT_MESSAGE = ".keepalive"
"""心跳保活消息内容。使用极短、不打扰用户的文本。"""

WECHAT_MAX_NO_REPLY_HEARTBEATS = 3
"""
连续无回复最大心跳次数。

连续保活 N 次无回复后，标记用户为"被动模式"，不再主动发送。
避免机器人对已删除/不活跃的微信用户持续发送消息。
"""


# =============================================================================
# 字段元数据（FIELD_META）
#
# 见 config/field_meta.py。仅登记非默认元数据：
#   visibility（默认 read_write）/ label（默认自动生成）/ restart_required /
#   numeric_list / section（WebUI 展示位置，格式 "section/card"）。
# 新增配置项时在此补一条记录即可，无需再改 constants / config_sections。
# =============================================================================

FIELD_META = {
    "wechat_enable": {"visibility": "read_only", "restart_required": True,
                      "label": "启用微信桥接", "section": "wechat/wechat_general"},
    "wechat_fake_qq_base": {"visibility": "read_only", "restart_required": True,
                            "label": "微信伪QQ号段基址", "section": "wechat/wechat_general"},
    "wechat_allow_users": {"label": "微信用户白名单", "picker": "wechat_raw_user",
                           "section": "wechat/wechat_general"},
    "wechat_rate_limit": {"label": "微信消息限流(条/分钟)", "section": "wechat/wechat_general"},
    "wechat_degrade_mode": {"label": "微信降级模式", "section": "wechat/wechat_general"},
    "wechat_heartbeat_interval": {"label": "微信心跳间隔(秒)", "section": "wechat/wechat_heartbeat"},
    "wechat_heartbeat_message": {"label": "微信心跳消息内容", "section": "wechat/wechat_heartbeat"},
    "wechat_max_no_reply_heartbeats": {"label": "微信最大无回复次数", "section": "wechat/wechat_heartbeat"},
    "wechat_meme_db_path": {"label": "微信表情包数据库路径", "section": "wechat/wechat_meme"},
}
