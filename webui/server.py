# webui/server.py
"""
WebUI 管理面服务 — FastAPI 应用挂载与路径配置。

职责：
  将 FastAPI 子应用挂载到 NoneBot 驱动的 ASGI 服务器，提供：
  - SPA 静态文件托管（需前置构建 webui-frontend/dist/）
  - RESTful API 路由注册
  - 统一 HTTP 异常处理（隐私安全，不泄露端点信息）
  - CORS 中间件配置

使用方式（由 Application 在启动时调用）：
    from webui.server import mount_webui_app
    mount_webui_app()

关联文档：
  - WebUI 前端架构：docs/webui-frontend.md
  - 后端 API 路由一览：docs/webui-frontend.md#后端-api-路由一览
  - 应用生命周期：core/application.py（mount_webui 阶段）
"""

from pathlib import Path
from typing import Any, cast

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request

from base.config_view_base import get_config_view
from core.config_view import WebUIConfig
from utils.infra.logger import logger

from . import get_asgi_app


def _get_cfg() -> WebUIConfig:
    return get_config_view(WebUIConfig)


from .api import (
    agent_stats,
    app_version,
    auth,
    expression,
    files,
    meme,
    memory,
    peers,
    status,
    test_endpoints,
    wechat,
)
from .api import config as config_api
from .api import metrics as metrics_api

# ── 请求体大小限制 ─────────────────────────────────────────────
_MAX_REQUEST_BODY_SIZE = 10 * 1024 * 1024  # 10 MB


def _generic_response(status_code: int) -> JSONResponse:
    """返回统一的泛化错误响应，不泄露任何端点/系统信息。"""
    messages = {
        401: "认证失败",
        403: "认证失败",
        404: "请求的资源不存在",
        405: "请求的资源不存在",
        429: "请求过于频繁，请稍后再试",
        500: "服务器内部错误",
    }
    return JSONResponse(
        status_code=status_code,
        content={"detail": messages.get(status_code, "请求失败")},
    )


async def _http_exception_handler(request: Request[Any], exc: Exception) -> JSONResponse:
    """统一处理所有 HTTP 异常。

    - 401/403 → 统一返回 401（不区分 "Token expired"/"Not admin"/"Invalid"，防未认证探测）
    - 404/405 → 统一返回 404（隐藏端点是否存在，防路由枚举）
    - 其余业务状态码（400/413/422/429/500/502/503/504 等）→ 透传原始 detail。
      所有业务端点均需 verify_admin 认证，透传的错误详情只对已登录管理员可见，
      是前端 err.response.data.detail 的契约来源（如配置回滚原因、模型测试失败原因）。
    """
    http_exc = cast("StarletteHTTPException", exc)
    status_code = http_exc.status_code
    if status_code in (401, 403):
        return _generic_response(401)
    if status_code in (404, 405):
        return _generic_response(404)
    detail = http_exc.detail
    if not isinstance(detail, str):
        # detail 可能是 list/dict（如手动抛出的 422 校验详情），统一转为字符串
        detail = str(detail)
    return JSONResponse(status_code=status_code, content={"detail": detail})


async def _general_exception_handler(request: Request[Any], exc: Exception) -> JSONResponse:
    """兜底异常处理器，防止意外泄露内部错误信息。"""
    logger.error(f"WebUI 未捕获异常: {type(exc).__name__}", exc_info=True)
    return _generic_response(500)


async def _request_body_size_middleware(request: Request[Any], call_next):
    """限制请求体大小，防止恶意大请求耗尽内存。

    content-length 头可被伪造或缺失（如 HTTP chunked 编码），
    因此无有效 content-length 时改为实际读取 body 后校验大小，再放回供下游使用。
    """
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > _MAX_REQUEST_BODY_SIZE:
                return _generic_response(413)
        except ValueError:
            pass
    else:
        try:
            body = await request.body()
        except Exception:
            return _generic_response(400)
        if len(body) > _MAX_REQUEST_BODY_SIZE:
            return _generic_response(413)
        request._body = body
    return await call_next(request)


async def _security_headers_middleware(request: Request[Any], call_next):
    """添加安全响应头，隐藏服务器信息。"""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    # 移除可能泄露服务器信息的 Server 头
    if "server" in response.headers:
        del response.headers["server"]
    return response


def create_webui_app() -> FastAPI:
    """创建 FastAPI 应用实例"""
    cfg = _get_cfg()
    enable_docs = cfg.webui_enable_docs

    app = FastAPI(
        title="Jstart WebUI API",
        version="1.0.0",
        docs_url="/docs" if enable_docs else None,
        redoc_url="/redoc" if enable_docs else None,
        # 关闭默认的 422 错误详情（模型校验失败时也不泄露 schema）
        # 保持默认 422 开启，因为这是参数校验的正常反馈
    )

    # ── 安全异常处理器 ──────────────────────────────────────────
    # 覆盖 FastAPI/Starlette 默认错误响应，所有路径统一返回泛化信息
    app.add_exception_handler(StarletteHTTPException, _http_exception_handler)
    app.add_exception_handler(Exception, _general_exception_handler)

    # ── 请求体大小限制中间件 ────────────────────────────────────
    app.middleware("http")(_request_body_size_middleware)

    # ── 安全响应头中间件 ────────────────────────────────────────
    app.middleware("http")(_security_headers_middleware)

    # CORS 配置
    cors_origins = cfg.webui_cors_origins or []
    if cors_origins:
        # 通配符 * 与 allow_credentials=True 是不安全组合（浏览器拒收且可能被中间层利用），
        # 出现通配符时禁用凭据携带
        allow_credentials = "*" not in cors_origins
        if not allow_credentials:
            logger.warning("WEBUI_CORS_ORIGINS 包含通配符 *，已禁用携带凭据（allow_credentials=False）")
        app.add_middleware(
            CORSMiddleware,
            allow_origins=cors_origins,
            allow_credentials=allow_credentials,
            allow_methods=["*"],
            allow_headers=["*"],
        )
        logger.info(f"WebUI CORS 已启用，允许来源: {cors_origins}")

    # 注册 API 路由
    api_router = APIRouter(prefix="/api")
    api_router.include_router(auth.router, prefix="/auth", tags=["认证"])
    api_router.include_router(status.router, prefix="/status", tags=["状态"])
    api_router.include_router(meme.router, prefix="/meme", tags=["表情包"])
    api_router.include_router(wechat.router, prefix="/wechat", tags=["微信桥接"])
    api_router.include_router(expression.router, prefix="/expression", tags=["表情映射管理"])
    api_router.include_router(config_api.router, prefix="/config", tags=["配置管理"])
    api_router.include_router(test_endpoints.test_router, prefix="/config", tags=["模型测试"])
    api_router.include_router(memory.router, prefix="/memory", tags=["记忆管理"])
    api_router.include_router(peers.router, prefix="/peers", tags=["来源选择器"])
    api_router.include_router(metrics_api.router, prefix="", tags=["指标"])
    api_router.include_router(agent_stats.router, prefix="/agent", tags=["Agent 观测"])
    api_router.include_router(app_version.router, prefix="/app", tags=["版本"])
    api_router.include_router(files.router, prefix="/files", tags=["文件管理"])

    app.include_router(api_router)

    # 静态文件托管
    static_dir = Path(__file__).parent / "static"
    if static_dir.exists() and static_dir.is_dir():
        assets_dir = static_dir / "assets"
        if assets_dir.exists() and assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")
            logger.info(f"WebUI assets 目录已挂载: {assets_dir}")
        index_path = static_dir / "index.html"
        if index_path.exists():
            @app.get("/{full_path:path}")
            async def serve_spa(full_path: str):
                if full_path.startswith("api/"):
                    return _generic_response(404)
                return FileResponse(index_path)
            logger.info(f"WebUI SPA fallback 已启用，index: {index_path}")
        else:
            logger.warning(f"WebUI static 目录存在但 index.html 缺失: {static_dir}")
    else:
        logger.info("WebUI 静态文件目录不存在，仅提供 API 服务（前端未构建）")

    return app


def mount_webui():
    """将 WebUI 挂载到 ASGI 应用中"""
    cfg = _get_cfg()
    if not cfg.webui_enabled:
        logger.info("WebUI 未启用，跳过挂载")
        return

    asgi_app = get_asgi_app()
    webui_app = create_webui_app()
    mount_path = cfg.webui_mount_path.rstrip("/")
    asgi_app.mount(mount_path, webui_app)
    logger.info(f"WebUI 已挂载到路径 {mount_path}")
    if cfg.webui_enable_docs:
        logger.info(f"API 文档地址 {mount_path}/docs (公开访问)")
    else:
        logger.info("API 文档页已关闭（WEBUI_ENABLE_DOCS=False）")
