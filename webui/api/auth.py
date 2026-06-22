# webui/api/auth.py
"""
WebUI 认证 API — JWT 登录与会话管理。

职责：
  提供管理员登录认证和令牌验证能力：
  - POST /login：使用 QQ 号（+ 可选密码）登录，返回 JWT
  - GET /verify：验证当前令牌是否有效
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

import jwt
import datetime
from datetime import timezone
from typing import Optional, Any
from fastapi import APIRouter, Depends, HTTPException, status, Body, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel

from core.config_view import WebUIConfig
from utils.infra.logger import logger
from utils.text.text_utils import mask_qq


def _get_cfg() -> WebUIConfig:
    return WebUIConfig.from_global()


router = APIRouter()
security = HTTPBearer()

_cfg = _get_cfg()
SECRET_KEY = _cfg.webui_secret_key
ALGORITHM = "HS256"
EXPIRE_HOURS = _cfg.webui_token_expire_hours

class LoginRequest(BaseModel):
    user_id: int
    password: Optional[str] = None

def create_token(user_id: int) -> str:
    payload = {
        "sub": str(user_id),
        "exp": datetime.datetime.now(timezone.utc) + datetime.timedelta(hours=EXPIRE_HOURS),
        "iat": datetime.datetime.now(timezone.utc),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)

def verify_admin(credentials: HTTPAuthorizationCredentials = Depends(security)) -> int:
    """验证 JWT 并返回管理员 QQ 号"""
    token = credentials.credentials
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id = int(payload["sub"])
        if user_id not in _get_cfg().admin_ids:
            raise HTTPException(status_code=403, detail="Not admin")
        return user_id
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")

def get_real_ip(request: Request) -> str:
    """从请求中获取真实 IP（支持反向代理）"""
    # 优先从 X-Forwarded-For 获取第一个非内网 IP
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        # X-Forwarded-For 格式: client, proxy1, proxy2
        ips = [ip.strip() for ip in forwarded.split(",")]
        for ip in ips:
            # 跳过内网地址（简单判断，可扩展）
            if not (ip.startswith("127.") or ip.startswith("10.") or ip.startswith("192.168.") or ip.startswith("172.")):
                return ip
        # 如果都是内网，返回第一个
        return ips[0]
    real_ip = request.headers.get("X-Real-IP")
    if real_ip:
        return real_ip
    if request.client:
        return request.client.host
    return "unknown"

# 简单的失败计数（内存中，重启丢失；生产环境可用 Redis）
_failure_counts = {}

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
        if not password or password != cfg.webui_password:
            key = f"{user_id}_{client_ip}"
            _failure_counts[key] = _failure_counts.get(key, 0) + 1
            if _failure_counts[key] >= cfg.webui_max_login_attempts:
                logger.error(f"WebUI 登录频繁失败 - 可能攻击: user_id={user_id}, IP={client_ip}, 失败次数={_failure_counts[key]}")
            else:
                logger.warning(f"WebUI 登录失败 - 密码错误: user_id={user_id}, IP={client_ip}, UA={user_agent[:50]}")
            raise HTTPException(status_code=401, detail="Invalid password")
        # 成功后清除失败计数
        key = f"{user_id}_{client_ip}"
        _failure_counts.pop(key, None)

    # 登录成功
    token = create_token(user_id)
    logger.success(f"WebUI 登录成功: user_id={mask_qq(user_id)}, IP={client_ip}, UA={user_agent[:50]}")
    return {"access_token": token, "token_type": "bearer"}