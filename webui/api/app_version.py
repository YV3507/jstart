# webui/api/app_version.py
"""
应用版本检查 API — 移动端 APK 更新检测。

提供 GET /api/app/version 公开端点（无需认证），返回 Jstart 后端版本号，
供 webui-mobile APK 与本地 APK 版本比对，判断是否有新版本可更新。

版本号来源：pyproject.toml（[project].version），缺失时回退包元数据。
轻量设计：仅一个 JSON 接口，不托管静态资源，不构成 OOM 风险。

关联文档：
  - 移动端架构与发布流程：docs/webui-mobile.md
  - 路线图进度：docs/TODO.md 第四节
"""

import re
from importlib import metadata
from pathlib import Path

from fastapi import APIRouter

from base.config_view_base import get_config_view
from core.config_view import WebUIConfig

router = APIRouter()

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_PYPROJECT_PATH = _PROJECT_ROOT / "pyproject.toml"
_FALLBACK_VERSION = "0.0.0"


def _get_cfg() -> WebUIConfig:
    return get_config_view(WebUIConfig)


def get_jstart_version() -> str:
    """读取 Jstart 版本号：优先 pyproject.toml，缺失时回退包元数据。"""
    try:
        text = _PYPROJECT_PATH.read_text(encoding="utf-8")
        match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
        if match:
            return match.group(1)
    except OSError:
        pass
    try:
        return metadata.version("jstart")
    except metadata.PackageNotFoundError:
        return _FALLBACK_VERSION


def _get_download_url() -> str | None:
    """读取 APK 下载直链（可选）：来自配置项
    WEBUI_APP_DOWNLOAD_URL（.env / settings.json）。

    注意：不能直接用 os.environ 读取——.env 的值由 config_loader
    临时注入后即弹出，需经 Settings/ConfigView 读取。
    """
    return _get_cfg().webui_app_download_url.strip() or None


def build_app_version() -> dict:
    """构造版本信息响应体（纯函数，便于测试）。"""
    return {
        "name": "jstart",
        "version": get_jstart_version(),
        "download_url": _get_download_url(),
        "check_enabled": bool(_get_cfg().webui_app_version_check),
    }


@router.get("/version")
async def get_app_version() -> dict:
    """返回 Jstart 版本信息，供 app 端版本比对（公开接口，无需认证）。"""
    return build_app_version()
