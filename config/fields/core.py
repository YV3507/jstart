# config/fields/core.py


# =============================================================================
# 服务基础配置
# =============================================================================

HOST = "0.0.0.0"
"""NoneBot2 服务监听地址。设为 "0.0.0.0" 监听所有网络接口，"127.0.0.1" 仅本机访问。"""

PORT = 8080
"""NoneBot2 服务监听端口。需与 OneBot 客户端配置的端口一致。"""

PROTOCOL_ADAPTER = "onebot_v11"
"""协议适配器选择： "onebot_v11"（QQ，经 NapCat/LLOneBot）、"wechat"（微信桥接）、"qqbot"（QQ 官方机器人）。启动级，修改需重启。"""

LOG_LEVEL = "SUCCESS"
"""日志级别。支持: "SUCCESS", "DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"。"SUCCESS" 为自定义级别（数值 25），介于 INFO 与 WARNING 之间。"""

LOG_FORMAT = "text"
"""日志格式。"text" — 人类可读文本；"json" — JSON Lines 格式，适合 ELK/Loki 等日志系统。"""

COMMAND_START = {"#"}
"""命令前缀集合。消息以这些字符开头时被识别为命令（如 "#help"）。空集合则禁用命令识别。"""

COMMAND_SEP = ""
"""命令分隔符集合。留空表示无分隔符；非空时（如 {"/"}）命令参数按分隔符切分。"""


# =============================================================================
# 容器路径映射
# =============================================================================

CONTAINER_HOST_HOME_MAP = "/host"
"""Docker 容器中宿主机家目录的挂载路径。用于在容器内访问宿主机文件系统，如记忆数据持久化。"""


# =============================================================================
# OneBot 适配器
# =============================================================================

ONE_BOT_API_BASE = "http://127.0.0.1:3000"
"""OneBot 客户端 HTTP API 地址。用于调用 OneBot 接口发送消息、获取群信息等。"""

# ⚠️ 将实际 Access Token 配置在 .env 或环境变量 onebot_access_token 中
#    此默认值仅用于本地开发，部署前请务必修改
onebot_access_token = "tGBEeUBgzW-TUAZ."
"""OneBot 客户端访问令牌（Access Token）。用于 API 请求鉴权，需与 OneBot 客户端配置一致。"""

onebot_secret = ""
"""OneBot 客户端签名密钥（Secret）。用于事件上报的 HMAC-SHA1 签名验证。留空则不验证。"""

ONE_BOT_ADAPTER_MODE = "standard"
"""
OneBot 适配器运行模式。
"standard" — 标准 OneBot v11 模式（默认），适用于 go-cqhttp 等标准实现。
"napcat"   — NapCat 模式，适配 NapCat 的行为差异与 API 限制。
"""


# =============================================================================
# 其他
# =============================================================================

MAX_MESSAGE_LENGTH = 2000
"""单条消息最大字符长度。超长消息会被截断或分段发送（取决于具体实现），避免触发 QQ 消息长度限制。"""


# =============================================================================
# 字段元数据（FIELD_META）
#
# 见 config/field_meta.py。仅登记非默认元数据：
#   visibility（默认 read_write）/ label（默认自动生成）/ restart_required /
#   numeric_list / section（WebUI 展示位置，格式 "section/card"）。
# 新增配置项时在此补一条记录即可，无需再改 constants / config_sections。
# =============================================================================

FIELD_META = {
    "host": {"visibility": "read_only", "restart_required": True,
             "label": "监听地址", "section": "basic/service"},
    "port": {"visibility": "read_only", "restart_required": True,
             "label": "监听端口", "section": "basic/service"},
    "protocol_adapter": {"visibility": "read_only", "restart_required": True,
                         "label": "协议适配器", "section": "basic/service"},
    "log_level": {"visibility": "read_only", "restart_required": True,
                  "label": "日志级别", "section": "basic/service"},
    "log_format": {"restart_required": True,
                   "label": "日志格式", "section": "basic/service"},
    "command_start": {"visibility": "read_only", "restart_required": True,
                      "label": "命令前缀", "section": "basic/service"},
    "container_host_home_map": {"visibility": "read_only",
                                "label": "宿主机家目录映射", "section": "basic/container"},
    "one_bot_api_base": {"label": "OneBot API基础地址", "section": "basic/onebot"},
    "onebot_access_token": {"visibility": "hidden",
                            "label": "OneBot Access Token", "section": "basic/onebot"},
    "onebot_secret": {"visibility": "hidden",
                      "label": "OneBot Secret", "section": "basic/onebot"},
    "max_message_length": {"label": "单条消息最大长度", "section": "llm/chat"},
}
