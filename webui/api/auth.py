# webui/api/auth.py
"""
WebUI 认证 API — JWT 登录与会话管理。

职责：
  提供管理员登录认证和令牌验证能力：
  - POST /login：使用 QQ 号（+ 可选密码）登录，返回 JWT
  - verify_admin 依赖：供其他 API 路由复用

安全设计：
  - 密码保护：仅当 WEBUI_PASSWORD 设置时需额外密码
  - HS256 签名：使用 WEBUI_SECRET_KEY（默认从 ADMIN_IDS 派生）
  - Token 过期：由 WEBUI_TOKEN_EXPIRE_HOURS 控制
  - 401/403 统一处理为"认证失败"（不区分具体原因）

关联文档：
  - 前端认证流程：webui-frontend/src/services/auth.ts
  - HTTP 异常统一处理：webui/server.py _http_exception_handler
"""

import datetime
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
from utils.text.text_utils import mask_qq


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
    user_id: int
    password: str | None = None

def create_token(user_id: int) -> str:
    cfg = _get_cfg()
    _warn_weak_secret(cfg.webui_secret_key)
    payload = {
        "sub": str(user_id),
        "exp": datetime.datetime.now(timezone.utc) + datetime.timedelta(hours=cfg.webui_token_expire_hours),
        "iat": datetime.datetime.now(timezone.utc),
    }
    return jwt.encode(payload, cfg.webui_secret_key, algorithm=ALGORITHM)

def verify_admin(credentials: HTTPAuthorizationCredentials = Depends(security)) -> int:
    """验证 JWT 并返回管理员 QQ 号"""
    token = credentials.credentials
    cfg = _get_cfg()
    _warn_weak_secret(cfg.webui_secret_key)
    try:
        payload = jwt.decode(token, cfg.webui_secret_key, algorithms=[ALGORITHM])
        sub = payload.get("sub")
        if sub is None:
            raise HTTPException(status_code=401, detail="Invalid token")
        try:
            user_id = int(sub)
        except (ValueError, TypeError):
            # 恶意构造的 sub 非法数字（如用可推导默认密钥伪造），统一按无效令牌拒绝
            raise HTTPException(status_code=401, detail="Invalid token") from None
        if user_id not in cfg.admin_ids:
            raise HTTPException(status_code=403, detail="Not admin")
        return user_id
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
# 键格式: f"{user_id}_{client_ip}"，值为 [失败次数, 最后失败时间(monotonic)]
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

@router.post("/login")
async def login(request: Request, login_req: LoginRequest = Body(...)):
    """
    登录接口，记录详细的安全审计信息。
    """
    user_id = login_req.user_id
    password = login_req.password
    client_ip = get_real_ip(request)
    user_agent = request.headers.get("User-Agent", "unknown")

    # 检查用户是否为管理员
    cfg = _get_cfg()
    if user_id not in cfg.admin_ids:
        logger.warning(f"WebUI 登录失败 - 无效的管理员账号: user_id={user_id}, IP={client_ip}, UA={user_agent[:50]}")
        raise HTTPException(status_code=401, detail="Invalid user")

    if cfg.webui_password and cfg.webui_password.strip():
        key = f"{user_id}_{client_ip}"
        # 先检查锁定状态：达到最大失败次数后直接拒绝，不再校验密码
        if _is_locked(key):
            logger.error(f"WebUI 登录已锁定 - 尝试次数过多: user_id={user_id}, IP={client_ip}")
            raise HTTPException(status_code=401, detail="Too many failed attempts, please try later")
        if not password or password != cfg.webui_password:
            fail_count = _record_login_failure(key)
            if fail_count >= cfg.webui_max_login_attempts:
                logger.error(f"WebUI 登录频繁失败 - 已锁定: user_id={user_id}, IP={client_ip}, 失败次数={fail_count}")
            else:
                logger.warning(f"WebUI 登录失败 - 密码错误: user_id={user_id}, IP={client_ip}, UA={user_agent[:50]}")
            raise HTTPException(status_code=401, detail="Invalid password")
        # 成功后清除失败计数
        _failure_counts.pop(key, None)

    # 登录成功
    token = create_token(user_id)
    logger.success(f"WebUI 登录成功: user_id={mask_qq(user_id)}, IP={client_ip}, UA={user_agent[:50]}")
    return {"access_token": token, "token_type": "bearer"}
