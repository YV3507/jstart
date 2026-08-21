# webui/api/files.py
"""
文件管理 / 配置备份 API — 浏览运行目录 + 配置导出导入。

安全设计：
  - 所有路径统一经 `_safe_path` 解析：resolve 后必须位于项目根内，防目录穿越
    （复用 webui/api/meme.py 的 is_relative_to 校验模式）
  - verify_admin 保护所有端点
  - 删除仅限文件与空目录，不递归删除目录树，防误删
  - 上传文件名剥离路径成分，仅取 basename
  - 配置导入校验字段白名单 + 类型转换，写盘/热重载失败自动回滚 settings.json

关联文档：
  - 前端页面：webui-frontend/src/pages/Files/index.tsx
  - 配置写盘/回滚模式：webui/api/config.py（update_config）
"""

import asyncio
import contextlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from config.config_loader import (
    SETTINGS_JSON_PATH,
    WRITABLE_FIELDS,
    _convert_value_type,
    reload_settings,
    restore_settings_backup,
    write_json_settings,
)
from utils.infra.logger import logger

from .auth import verify_admin

router = APIRouter()

# 项目根目录（webui/api/files.py → 上溯两级到 webui/，再上溯一级到项目根）
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# 文件浏览时隐藏的巨型/无关目录（避免列表无意义拉长）
_HIDDEN_DIRS = {
    ".git",
    ".venv",
    ".idea",
    ".vscode",
    "node_modules",
    "__pycache__",
    ".ruff_cache",
    ".pytest_cache",
    ".benchmarks",
    "dist",
    "build",
    "webui-frontend/dist",
    "webui-mobile/dist",
}

# ── 在线编辑白名单与限制 ─────────────────────────────────────────
# 仅这些扩展名可在线编辑；.env 无后缀需单独命中（Path(".env").suffix == ""）
# 刻意排除运行产物：.log（进程实时追加，编辑会篡改运行记录/被覆盖）与
# .jsonl（raw_logs 机器生成数据，手改会造成与派生索引不一致，应走数据管理 API）
_EDITABLE_EXTENSIONS = {
    ".json", ".yaml", ".yml", ".txt", ".md", ".ini", ".conf",
    ".py", ".toml", ".csv", ".xml", ".html", ".css",
    ".js", ".ts", ".tsx", ".sql", ".sh", ".bat",
}
_MAX_EDIT_SIZE = 256 * 1024
# 通用写端点禁止直接改 settings.json：会绕过 WRITABLE_FIELDS 白名单与
# 类型校验/热重载回滚语义，配置修改应走设置页（PUT /config）或导入
_SETTINGS_REL_PATH = "config/settings.json"


def _is_editable(target: Path) -> bool:
    """是否在白名单文本类型内（.env 等无后缀文件特殊处理）。"""
    return target.name == ".env" or target.suffix.lower() in _EDITABLE_EXTENSIONS


def _decode_text(data: bytes) -> tuple[str, str] | None:
    """UTF-8 → GBK 顺序嗅探文本编码，返回 (text, encoding)；均失败视为非文本。

    中文 Windows 下配置文件常见 GBK 编码，写回需用同一编码防乱码。
    """
    for enc in ("utf-8", "gbk"):
        try:
            return data.decode(enc), enc
        except (UnicodeDecodeError, LookupError):
            continue
    return None


def _safe_path(path: str) -> Path:
    """将相对路径解析为项目根内绝对路径，越界即拒绝。

    通过 resolve() 展开符号链接与 `..`，再以 is_relative_to 校验，
    防止目录穿越攻击（如 `path=../../etc/passwd`）。
    """
    req = (PROJECT_ROOT / (path or "")).resolve()
    if not req.is_relative_to(PROJECT_ROOT):
        raise HTTPException(status_code=400, detail="Invalid path")
    return req


def _entry_info(p: Path) -> dict[str, Any]:
    stat = p.stat()
    return {
        "name": p.name,
        "path": p.relative_to(PROJECT_ROOT).as_posix(),
        "is_dir": p.is_dir(),
        "size": stat.st_size,
        "mtime": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
    }


@router.get("/list")
async def list_files(path: str = "", _=Depends(verify_admin)):
    """列出项目根（或指定子目录）下的文件与目录。"""
    target = _safe_path(path)
    if not target.is_dir():
        raise HTTPException(status_code=400, detail="Path is not a directory")
    items = []
    for p in sorted(target.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
        # 仅隐藏顶层巨型目录（相对路径判断），避免误伤同名用户目录
        rel = p.relative_to(PROJECT_ROOT).as_posix()
        if p.is_dir() and rel in _HIDDEN_DIRS:
            continue
        items.append(_entry_info(p))
    return {
        "root": PROJECT_ROOT.as_posix(),
        "path": target.relative_to(PROJECT_ROOT).as_posix(),
        "items": items,
    }


@router.get("/download")
async def download_file(path: str, _=Depends(verify_admin)):
    """下载项目根内的文件。"""
    target = _safe_path(path)
    if not target.is_file():
        raise HTTPException(status_code=400, detail="Path is not a file")
    return FileResponse(target, filename=target.name)


@router.delete("/delete")
async def delete_file(path: str, _=Depends(verify_admin)):
    """删除项目根内的文件或空目录（不递归删除目录，防误删）。"""
    target = _safe_path(path)
    if not target.exists():
        raise HTTPException(status_code=404, detail="Path not found")
    if target == PROJECT_ROOT:
        raise HTTPException(status_code=400, detail="Cannot delete root directory")
    if target.is_dir():
        # 仅允许删除空目录
        if any(target.iterdir()):
            raise HTTPException(status_code=400, detail="Directory is not empty")
        target.rmdir()
    else:
        target.unlink()
    logger.info(f"WebUI 文件管理删除: {target}")
    return {"message": "Deleted"}


@router.post("/upload")
async def upload_file(
    path: str = Form(""),
    file: UploadFile = File(...),
    _=Depends(verify_admin),
):
    """上传文件到项目根内指定目录。"""
    target_dir = _safe_path(path)
    if not target_dir.is_dir():
        raise HTTPException(status_code=400, detail="Target directory does not exist")
    # 文件名剥离路径成分，防止上传时通过文件名写入任意位置
    name = Path(file.filename or "").name
    if not name:
        raise HTTPException(status_code=400, detail="Invalid filename")
    dest = target_dir / name
    content = await file.read()
    dest.write_bytes(content)
    logger.info(f"WebUI 文件管理上传: {dest} ({len(content)} bytes)")
    return {"message": "Uploaded", "path": dest.relative_to(PROJECT_ROOT).as_posix()}


# ── 在线编辑：读取 / 写入（白名单文本） ───────────────────────────

async def _read_editable(target: Path) -> dict[str, Any]:
    """校验并读取白名单内小文本文件（纯逻辑，供端点与测试直接调用）。"""
    if not target.is_file():
        raise HTTPException(status_code=400, detail="Path is not a file")
    if not _is_editable(target):
        raise HTTPException(status_code=400, detail="文件类型不支持在线编辑")
    size = target.stat().st_size
    if size > _MAX_EDIT_SIZE:
        raise HTTPException(
            status_code=400,
            detail=f"文件过大（{size // 1024}KB > {_MAX_EDIT_SIZE // 1024}KB），不支持在线编辑",
        )
    data = target.read_bytes()
    decoded = _decode_text(data)
    if decoded is None:
        raise HTTPException(status_code=400, detail="文件不是可解码的文本（疑似二进制）")
    text, encoding = decoded
    return {
        "path": target.relative_to(PROJECT_ROOT).as_posix(),
        "name": target.name,
        "content": text,
        "encoding": encoding,
        "size": size,
    }


async def _write_editable(target: Path, content: str, encoding: str) -> str:
    """校验、备份并写回白名单内小文本文件（纯逻辑，供端点与测试直接调用）。"""
    if encoding not in ("utf-8", "gbk"):
        raise HTTPException(status_code=400, detail="仅支持 utf-8 / gbk 编码")
    if not target.is_file():
        raise HTTPException(status_code=400, detail="Path is not a file")
    if not _is_editable(target):
        raise HTTPException(status_code=400, detail="文件类型不支持在线编辑")
    if target.stat().st_size > _MAX_EDIT_SIZE:
        raise HTTPException(
            status_code=400,
            detail=f"文件过大（>{_MAX_EDIT_SIZE // 1024}KB），不支持在线编辑",
        )
    rel = target.relative_to(PROJECT_ROOT).as_posix()
    if rel == _SETTINGS_REL_PATH:
        raise HTTPException(
            status_code=400,
            detail="settings.json 请通过配置设置页（修改单字段）或导入功能修改，禁止文件级直写",
        )
    try:
        encoded = content.encode(encoding)
    except UnicodeEncodeError:
        raise HTTPException(status_code=400, detail="内容包含所选编码无法表示的字符，请检查编码") from None
    # 保存前备份原文件（.bak 覆盖式），防误改不可恢复；备份失败不阻塞保存
    with contextlib.suppress(OSError):
        target.with_suffix(target.suffix + ".bak").write_bytes(target.read_bytes())
    target.write_bytes(encoded)
    logger.info(f"WebUI 文件管理在线编辑保存: {target} ({len(encoded)} bytes, {encoding})")
    return rel


@router.get("/read")
async def read_file(path: str, _=Depends(verify_admin)):
    """读取白名单内的小文本文件供在线编辑，返回内容与嗅探出的编码。"""
    return await _read_editable(_safe_path(path))


@router.put("/write")
async def write_file(payload: dict[str, Any] = Body(...), _=Depends(verify_admin)):
    """写回白名单内的小文本文件：保存前自动备份 .bak，拒绝修改 settings.json。"""
    path = payload.get("path", "")
    content = payload.get("content")
    encoding = payload.get("encoding") or "utf-8"
    if not isinstance(content, str):
        raise HTTPException(status_code=400, detail="content 必须为字符串")
    rel = await _write_editable(_safe_path(path), content, encoding)
    return {"message": "已保存", "path": rel}


# ── 配置备份：导出 / 导入 ─────────────────────────────────────────

@router.get("/config/export")
async def export_config(_=Depends(verify_admin)):
    """导出完整运行时配置（config/settings.json 原文，含全部可写字段）。"""
    if not SETTINGS_JSON_PATH.exists():
        return {}
    try:
        return json.loads(SETTINGS_JSON_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        raise HTTPException(status_code=500, detail="settings.json 解析失败") from None


def _validate_import_content(content: dict[str, Any]) -> dict[str, Any]:
    """校验导入配置：字段必须在可写白名单内，且类型可严格转换。

    返回类型转换后的清洗字典；不合法时抛 HTTPException（400）。
    抽为独立纯函数便于单元测试（与 config.py _mask_sensitive 同模式）。
    """
    illegal = [key for key in content if key not in WRITABLE_FIELDS]
    if illegal:
        raise HTTPException(
            status_code=400,
            detail=f"以下字段不可写或不存在: {illegal}",
        )
    cleaned: dict[str, Any] = {}
    for key, value in content.items():
        try:
            cleaned[key] = _convert_value_type(key, value, strict=True)
        except (ValueError, TypeError):
            raise HTTPException(
                status_code=400, detail=f"字段 {key} 的值类型不正确（应为数字）"
            ) from None
    return cleaned


@router.post("/config/import")
async def import_config(
    content: dict[str, Any] = Body(..., description="要导入的完整配置键值对"),
    _=Depends(verify_admin),
):
    """导入配置：校验字段白名单 → 类型转换 → 写盘 → 热重载（失败自动回滚）。

    与 webui/api/config.py update_config 保持同一写盘/回滚语义：
    磁盘与内存必须一致，任何一步失败都回滚到导入前状态。
    """
    cleaned = _validate_import_content(content)

    backup = None
    if SETTINGS_JSON_PATH.exists():
        try:
            backup = SETTINGS_JSON_PATH.read_text(encoding="utf-8")
        except Exception:
            backup = None

    try:
        await asyncio.to_thread(write_json_settings, cleaned)
    except Exception as e:
        logger.error(f"配置导入写盘失败: {e}")
        raise HTTPException(status_code=500, detail="配置保存失败") from None
    try:
        issues = await asyncio.to_thread(reload_settings)
    except Exception as e:
        logger.error(f"配置导入热重载失败: {e}，回滚 settings.json")
        await asyncio.to_thread(restore_settings_backup, backup)
        raise HTTPException(status_code=400, detail="配置校验失败，已回滚，请检查导入内容") from None
    if any(issue.level == "error" for issue in issues):
        messages = [i.message for i in issues if i.level == "error"]
        logger.error(f"配置导入触发错误校验，回滚 settings.json: {'; '.join(messages)}")
        await asyncio.to_thread(restore_settings_backup, backup)
        raise HTTPException(
            status_code=400,
            detail=f"配置校验失败，已回滚: {'; '.join(messages) or '配置值不合法'}",
        )
    logger.success(f"WebUI 配置导入成功，共 {len(cleaned)} 项字段")
    return {"message": "配置已导入并热重载", "fields": len(cleaned)}
