# webui/api/auth.py
"""
WebUI 认证 API — JWT 登录与会话管理。

职责：
  提供管理员登录认证和令牌验证能力：
  - POST /login：使用 WebUI 账号 + 密码登录，返回 JWT
  - verify_admin 依赖：供其他 API 路由复用

与平台身份的关系：
  WebUI 登录凭据（WEBUI_USERNAME / WEBUI_PASSWORD）与 QQ / 微信账号完全解耦，
  不再要求「管理员 QQ 号」；JWT 的 sub 字段是 WebUI 账号名，不是平台用户 ID。

安全设计：
  - 必须同时配置 WEBUI_USERNAME 与 WEBUI_PASSWORD 才允许登录，否则返回 503
  - HS256 签名：使用 WEBUI_SECRET_KEY（默认从 WebUI 凭据派生）
  - Token 过期：由 WEBUI_TOKEN_EXPIRE_HOURS 控制
  - 401/403 统一处理为"认证失败"（不区分具体原因）

关联文档：
  - 前端认证流程：webui-frontend/src/services/auth.ts
  - HTTP 异常统一处理：webui/server.py _http_exception_handler
"""

import datetime
import hmac
import ipaddress
import time
from datetime import timezone

import jwt
from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from base.config_view_base import get_config_view
from core.config_view import WebUIConfig
from utils.infra.logger import logger


def _get_cfg() -> WebUIConfig:
    return get_config_view(WebUIConfig)


router = APIRouter()
security = HTTPBearer()

ALGORITHM = "HS256"

# 公开可预测的默认密钥标记：命中即视为"生产未配置随机密钥"
_WEAK_SECRET_MARKERS = ("change-this-secret-key-in-production", "jstart-secret-")
_secret_warned: list[bool] = [False]


def _warn_weak_secret(secret: str) -> None:
    """检测到默认/派生密钥时记录一条告警（进程内只告警一次）。"""
    if _secret_warned[0]:
        return
    if not secret or any(
        secret.startswith(m) or secret == m for m in _WEAK_SECRET_MARKERS
    ):
        logger.error(
            "WEBUI_SECRET_KEY 为默认/派生值（可从源码推导），"
            "生产环境务必通过 .env 或环境变量设置随机密钥，"
            "否则攻击者可伪造管理员 JWT！"
        )
        _secret_warned[0] = True

class LoginRequest(BaseModel):
    username: str = ""
    password: str | None = None

def create_token(username: str) -> str:
    cfg = _get_cfg()
    _warn_weak_secret(cfg.webui_secret_key)
    payload = {
        "sub": str(username),
        "exp": datetime.datetime.now(timezone.utc) + datetime.timedelta(hours=cfg.webui_token_expire_hours),
        "iat": datetime.datetime.now(timezone.utc),
    }
    return jwt.encode(payload, cfg.webui_secret_key, algorithm=ALGORITHM)

def verify_admin(credentials: HTTPAuthorizationCredentials = Depends(security)) -> str:
    """验证 JWT 并返回 WebUI 登录账号名。

    只校验令牌本身（签名/有效期/非空 sub），不再与平台管理员列表比对：
    WebUI 的授权边界由 WEBUI_USERNAME / WEBUI_PASSWORD 配置决定。
    """
    token = credentials.credentials
    cfg = _get_cfg()
    _warn_weak_secret(cfg.webui_secret_key)
    try:
        payload = jwt.decode(token, cfg.webui_secret_key, algorithms=[ALGORITHM])
        sub = payload.get("sub")
        if not isinstance(sub, str) or not sub.strip():
            raise HTTPException(status_code=401, detail="Invalid token")
        return sub
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired") from None
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token") from None

def _is_private_ip(ip: str) -> bool:
    """精确判断 IP 是否为内网/回环/链路本地/保留地址（IPv4/IPv6 通用）。"""
    try:
        addr = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        # 无法解析的地址按非内网处理（不拦截），交由上层逻辑兜底
        return False
    return (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_reserved
        or addr.is_multicast
    )


def get_real_ip(request: Request) -> str:
    """从请求中获取真实 IP。

    仅当 WEBUI_TRUST_PROXY_HEADERS=True 时信任 X-Forwarded-For / X-Real-IP
    （适用于部署在可信反向代理之后）；否则一律使用 TCP 对端地址，
    防止攻击者伪造代理头绕过基于 IP 的登录失败锁定。
    """
    if _get_cfg().webui_trust_proxy_headers:
        # 优先从 X-Forwarded-For 获取第一个非内网 IP
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            # X-Forwarded-For 格式: client, proxy1, proxy2
            ips = [ip.strip() for ip in forwarded.split(",")]
            for ip in ips:
                if ip and not _is_private_ip(ip):
                    return ip
            # 如果都是内网，返回第一个
            return ips[0] if ips else "unknown"
        real_ip = request.headers.get("X-Real-IP")
        if real_ip:
            return real_ip
    if request.client:
        return request.client.host
    return "unknown"

# 简单的失败计数（内存中，重启丢失；生产环境可用 Redis）
# 键格式: f"{username}_{client_ip}"，值为 [失败次数, 最后失败时间(monotonic)]
_failure_counts: dict[str, tuple[int, float]] = {}
_FAILURE_WINDOW_SECONDS = 15 * 60  # 15 分钟滑动窗口
_FAILURE_MAX_KEYS = 1024  # 内存上限，防止伪造 X-Forwarded-For 导致无界增长


def _record_login_failure(key: str) -> int:
    """记录一次登录失败并返回累计失败次数（带 TTL 过期与容量上限）。"""
    now = time.monotonic()
    # 惰性清理：剔除窗口外的旧计数
    for k in [
        k for k, (_, ts) in _failure_counts.items()
        if now - ts > _FAILURE_WINDOW_SECONDS
    ]:
        _failure_counts.pop(k, None)
    # 容量上限：仍满则丢弃最旧的一半
    if len(_failure_counts) >= _FAILURE_MAX_KEYS:
        for k in sorted(
            _failure_counts, key=lambda k: _failure_counts[k][1]
        )[:_FAILURE_MAX_KEYS // 2]:
            _failure_counts.pop(k, None)
    count, _ = _failure_counts.get(key, (0, now))
    count += 1
    _failure_counts[key] = (count, now)
    return count


def _is_locked(key: str) -> bool:
    """检查指定 key 是否处于锁定状态。

    仅在 _FAILURE_WINDOW_SECONDS 窗口内的累计失败次数达到
    webui_max_login_attempts 时才算锁定；过期计数自动失效。
    """
    entry = _failure_counts.get(key)
    if not entry:
        return False
    count, ts = entry
    if time.monotonic() - ts > _FAILURE_WINDOW_SECONDS:
        return False
    return count >= _get_cfg().webui_max_login_attempts

async def authenticate(
    username: str,
    password: str | None,
    client_ip: str,
    user_agent: str = "unknown",
) -> dict[str, str]:
    """校验 WebUI 账号/密码并签发 JWT（与平台用户 ID 无关）。

    独立于 FastAPI 路由，便于单元测试直接调用；未配置凭据时返回 503。
    """
    username = (username or "").strip()

    cfg = _get_cfg()
    expected_username = (cfg.webui_username or "").strip()
    expected_password = cfg.webui_password or ""

    # 未配置凭据时拒绝登录（避免默认空密码直接进入管理界面）
    if not expected_username or not expected_password:
        logger.error(
            "WebUI 登录被拒绝：未配置 WEBUI_USERNAME / WEBUI_PASSWORD"
        )
        raise HTTPException(
            status_code=503,
            detail="WebUI login is not configured (set WEBUI_USERNAME and WEBUI_PASSWORD)",
        )

    key = f"{username}_{client_ip}"
    if _is_locked(key):
        logger.error(f"WebUI 登录已锁定 - 尝试次数过多: username={username}, IP={client_ip}")
        raise HTTPException(status_code=401, detail="Too many failed attempts, please try later")

    username_ok = hmac.compare_digest(username, expected_username)
    password_ok = hmac.compare_digest(password or "", expected_password)
    if not (username_ok and password_ok):
        fail_count = _record_login_failure(key)
        if fail_count >= cfg.webui_max_login_attempts:
            logger.error(f"WebUI 登录频繁失败 - 已锁定: username={username}, IP={client_ip}, 失败次数={fail_count}")
        else:
            logger.warning(f"WebUI 登录失败 - 账号或密码错误: username={username}, IP={client_ip}, UA={user_agent[:50]}")
        raise HTTPException(status_code=401, detail="Invalid username or password")

    # 成功后清除失败计数
    _failure_counts.pop(key, None)

    token = create_token(username)
    logger.success(f"WebUI 登录成功: username={username}, IP={client_ip}, UA={user_agent[:50]}")
    return {"access_token": token, "token_type": "bearer"}


@router.post("/login")
async def login(request: Request, login_req: LoginRequest = Body(...)):
    """
    WebUI 登录接口，使用独立的 WebUI 账号/密码认证（与平台用户 ID 无关）。
    """
    return await authenticate(
        login_req.username,
        login_req.password,
        get_real_ip(request),
        request.headers.get("User-Agent", "unknown"),
    )
