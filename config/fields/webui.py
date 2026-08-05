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

WEBUI_SECRET_KEY = "change-this-secret-key-in-production"
"""WebUI JWT 令牌签名密钥。生产环境务必修改为随机字符串，防止令牌伪造。"""

WEBUI_TOKEN_EXPIRE_HOURS = 8
"""WebUI 登录 JWT 令牌有效期（小时）。过期后需重新登录。"""

WEBUI_CORS_ORIGINS = ["https://localhost", "capacitor://localhost"]
"""CORS 允许的跨域来源列表（如 ["http://localhost:3000"]）。非空时启用跨域中间件。
默认放行 Capacitor 移动端 APK（Android 为 https://localhost，iOS/旧版为 capacitor://localhost），
使手机应用（webui-mobile APK）连接本服务器时无需额外配置。"""

WEBUI_PASSWORD = ""
"""WebUI 登录密码。留空则不使用密码验证（需通过 QQ 管理员身份登录）。"""

WEBUI_ENABLE_DOCS = False
"""是否启用 Swagger UI (/docs) 和 ReDoc (/redoc) 文档页面。
生产环境建议关闭，防止泄露 API 端点结构给未认证用户。修改此值需要重启进程。"""

WEBUI_MAX_LOGIN_ATTEMPTS = 5
"""WebUI 登录最大失败尝试次数。超过后临时锁定 IP，防止暴力破解。"""
