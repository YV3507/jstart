# config/fields/webui.py
# =============================================================================
# WebUI 配置
#
# 基于 FastAPI 构建的后台管理界面配置，提供系统状态查看、配置编辑（热重载）、
# 表情包管理、长期记忆浏览、微信桥接控制等功能。
# 挂载于 NoneBot2 ASGI 应用之下，访问路径由 WEBUI_MOUNT_PATH 控制。
# =============================================================================

WEBUI_ENABLED = True
"""是否启用 WebUI 管理界面。修改此值需要重启进程。"""

WEBUI_MOUNT_PATH = "/webui"
"""WebUI 在 NoneBot2 ASGI 上的挂载路径。访问地址为 http://host:port/webui。"""

import hashlib as _hashlib

# WebUI 登录凭据与 QQ 管理员身份完全解耦：
#   - 账号：WEBUI_USERNAME
#   - 密码：WEBUI_PASSWORD（必填；留空则 WebUI 登录被禁用）
# 两者均应通过 .env / settings.json / 环境变量配置，源码中不写任何真实凭据。

WEBUI_USERNAME = "admin"
"""WebUI 登录账号。与任何平台（QQ/微信）的用户 ID 无关，仅用于 WebUI 自身认证。
默认值仅为占位，生产环境请通过 .env / settings.json 设置自定义账号。"""

WEBUI_PASSWORD = ""
"""WebUI 登录密码。必须与 WEBUI_USERNAME 一起配置登录才可用；
留空（默认）时 WebUI 登录接口返回 503，管理界面保持不可登录状态。
请通过 .env / settings.json / 环境变量设置，禁止把真实密码写入被 git 跟踪的文件。"""


def _derive_default_secret_key() -> str:
    """从 WebUI 登录凭据派生默认 JWT 密钥。

    注意：派生算法公开于源码，且默认凭据为空，因此派生值仅作为"未配置时
    的最低保护"，生产环境必须通过 .env / 环境变量设置随机 WEBUI_SECRET_KEY，
    否则攻击者可推导默认密钥并伪造管理员 JWT。
    """
    material = f"jstart::{WEBUI_USERNAME}::{WEBUI_PASSWORD}"
    return "jstart-secret-" + _hashlib.sha256(material.encode()).hexdigest()[:32]


WEBUI_SECRET_KEY = _derive_default_secret_key()
"""WebUI JWT 令牌签名密钥。默认从 WebUI 登录凭据派生，生产环境务必通过
环境变量设置为随机字符串，防止令牌伪造。"""

WEBUI_TOKEN_EXPIRE_HOURS = 8
"""WebUI 登录 JWT 令牌有效期（小时）。过期后需重新登录。"""

WEBUI_CORS_ORIGINS = ["https://localhost", "capacitor://localhost"]
"""CORS 允许的跨域来源列表（如 ["http://localhost:3000"]）。非空时启用跨域中间件。
默认放行 Capacitor 移动端 APK（Android 为 https://localhost，iOS/旧版为 capacitor://localhost），
使手机应用（webui-mobile APK）连接本服务器时无需额外配置。"""

WEBUI_ENABLE_DOCS = False
"""是否启用 Swagger UI (/docs) 和 ReDoc (/redoc) 文档页面。
生产环境建议关闭，防止泄露 API 端点结构给未认证用户。修改此值需要重启进程。"""

WEBUI_MAX_LOGIN_ATTEMPTS = 5
"""WebUI 登录最大失败尝试次数。超过后临时锁定 IP，防止暴力破解。"""

WEBUI_TRUST_PROXY_HEADERS = False
"""是否信任 X-Forwarded-For / X-Real-IP 等反向代理头。
仅在 WebUI 部署于可信反向代理（Nginx/Caddy 等）之后时设为 True；
否则攻击者可直接伪造代理头，绕过基于 IP 的登录失败锁定。"""

WEBUI_APP_VERSION_CHECK = True
"""是否启用移动端（webui-mobile APK）的版本检查。
关闭后 /api/app/version 仍可用（返回版本信息），但 check_enabled=false，
App 内的版本提示与更新引导将不再显示。"""

WEBUI_APP_DOWNLOAD_URL = ""
"""移动端 APK 下载直链（可选）。设置后 /api/app/version 的 download_url 返回该值，
App 检测到新版本时可直接跳转下载。留空则不提供下载入口。"""


# =============================================================================
# 字段元数据（FIELD_META）
#
# 见 config/field_meta.py。仅登记非默认元数据：
#   visibility（默认 read_write）/ label（默认自动生成）/ restart_required /
#   numeric_list / section（WebUI 展示位置，格式 "section/card"）。
# 新增配置项时在此补一条记录即可，无需再改 constants / config_sections。
# =============================================================================

FIELD_META = {
    "webui_enabled": {"visibility": "read_only", "restart_required": True,
                      "label": "启用 WebUI", "section": "webui/webui_access"},
    "webui_mount_path": {"visibility": "read_only", "restart_required": True,
                         "label": "WebUI 挂载路径", "section": "webui/webui_access"},
    "webui_enable_docs": {"visibility": "read_only", "restart_required": True,
                          "label": "启用 API 文档页", "section": "webui/webui_access"},
    "webui_secret_key": {"visibility": "hidden",
                         "label": "WebUI JWT 密钥", "section": "webui/webui_access"},
    "webui_username": {"visibility": "hidden",
                       "label": "WebUI 登录账号", "section": "webui/webui_access"},
    "webui_password": {"visibility": "hidden",
                       "label": "WebUI 登录密码", "section": "webui/webui_access"},
    "webui_token_expire_hours": {"label": "WebUI令牌有效期(小时)", "section": "webui/webui_access"},
    "webui_max_login_attempts": {"label": "最大登录失败次数", "section": "webui/webui_access"},
    "webui_cors_origins": {"visibility": "read_only", "restart_required": True,
                           "label": "CORS 允许来源", "section": "webui/webui_access"},
    "webui_trust_proxy_headers": {"label": "信任反向代理头", "section": "webui/webui_access"},
    "webui_app_version_check": {"label": "启用 App 版本检查", "section": "webui/webui_app"},
    "webui_app_download_url": {"label": "App 下载直链", "section": "webui/webui_app"},
}
