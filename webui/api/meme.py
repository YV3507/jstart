# webui/api/meme.py
"""
表情包管理 API — 表情包 CRUD + 上传 + 图片预览。

职责：
  提供表情包的 WebUI 管理端点，包括：
  - 分页查询列表
  - 上传新表情包（文件 + 标签）
  - 编辑/删除表情包
  - 图片预览（直接返回文件流）

依赖 MemeService（通过 ServiceRegistry 获取），
不可用时返回 503。

关联文档：
  - 表情包服务实现：core/services/meme.py
  - 标签解析工具：utils/text/meme_utils.py
  - 前端页面：webui-frontend/src/pages/MemeManage/
"""

import asyncio
import hashlib
from pathlib import Path

from fastapi import (
    APIRouter,
    Body,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
)
from fastapi.responses import FileResponse
from pydantic import BaseModel

from base.config_view_base import get_config_view
from base.service_registry import Services
from core.config_view import WebUIConfig
from utils.infra.logger import logger

from .auth import verify_admin


def _get_cfg() -> WebUIConfig:
    return get_config_view(WebUIConfig)

router = APIRouter()

# 上传限制：单文件大小与允许的真实图片类型（按 magic bytes 校验，不信任客户端声明的 Content-Type）
_MAX_UPLOAD_SIZE = 5 * 1024 * 1024  # 5 MB
_IMAGE_EXT_MAP = (
    (b"\xff\xd8\xff", ".jpg"),
    (b"\x89PNG\r\n\x1a\n", ".png"),
    (b"GIF87a", ".gif"),
    (b"GIF89a", ".gif"),
    (b"BM", ".bmp"),
)


def _detect_image_ext(content: bytes) -> str | None:
    """根据文件头（magic bytes）检测图片真实类型，非图片返回 None。"""
    if content.startswith(b"RIFF") and content[8:12] == b"WEBP":
        return ".webp"
    for magic, ext in _IMAGE_EXT_MAP:
        if content.startswith(magic):
            return ext
    return None


class MemeInfo(BaseModel):
    id: int
    file_path: str
    tags: list[str]
    usage_count: int


def get_meme_service():
    """获取表情包服务，若不可用则抛出 HTTP 异常"""
    service = Services.meme()
    if service is None:
        raise HTTPException(status_code=503, detail="Meme service not available")
    return service


@router.get("/list")
async def list_memes(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    tag: str | None = None,
    _=Depends(verify_admin)
):
    """分页获取表情包列表"""
    meme_service = get_meme_service()
    memes, total = await meme_service.list_memes(page, page_size, tag)
    return {
        "items": [
            {
                "id": m["id"],
                "file_path": m["file_path"],
                "tags": m["tags"],
                "usage_count": m.get("usage_count", 0)
            }
            for m in memes
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.post("/upload")
async def upload_meme(
    file: UploadFile = File(...),
    tags: str = Form(""),
    _=Depends(verify_admin)
):
    """上传表情包图片并设置标签（逗号分隔）"""
    meme_service = get_meme_service()

    storage_path = _get_cfg().meme_storage_path
    if not storage_path:
        raise HTTPException(status_code=500, detail="Meme storage path not configured")

    # 保存并计算哈希：直接从内存 bytes 算 sha256（免去一次落盘），
    # 磁盘写入放入线程池，避免大文件上传阻塞事件循环
    content = await file.read()

    # 大小限制：防止超大文件耗尽内存与磁盘
    if len(content) > _MAX_UPLOAD_SIZE:
        raise HTTPException(
            status_code=400,
            detail=f"文件过大，最大支持 {_MAX_UPLOAD_SIZE // (1024 * 1024)}MB",
        )

    # 真实类型校验：按 magic bytes 检测，文件名/Content-Type 可伪造，不可作为依据
    detected_ext = _detect_image_ext(content) if content else None
    if not detected_ext:
        raise HTTPException(status_code=400, detail="仅支持图片文件（jpg/png/gif/webp/bmp）")
    content_type = file.content_type or ""
    if content_type and not content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="Only image files allowed")

    storage_path_str = storage_path or ""

    file_hash = hashlib.sha256(content).hexdigest()
    if not file_hash:
        raise HTTPException(status_code=500, detail="Failed to compute hash")
    # 检查重复
    exists = await meme_service.check_hash_exists(file_hash)
    if exists:
        raise HTTPException(status_code=400, detail="Image already exists in meme library")

    # 扩展名以真实检测结果为准，杜绝 .html/.svg 等危险扩展名落盘
    new_path = Path(storage_path_str) / f"{file_hash}{detected_ext}"
    try:
        await asyncio.to_thread(new_path.write_bytes, content)

        tag_list = [t.strip().lower() for t in tags.split(",") if t.strip()]
        meme_id = await meme_service.add_meme(
            file_hash=file_hash,
            file_path=str(new_path),
            source="webui",
            tags=tag_list
        )
    except Exception:
        # DB 写入异常：清理已落盘文件，避免孤立文件累积在存储目录
        await asyncio.to_thread(new_path.unlink, missing_ok=True)
        raise
    if meme_id == -1:
        await asyncio.to_thread(new_path.unlink, missing_ok=True)
        raise HTTPException(status_code=500, detail="Database insert failed")
    return {"id": meme_id, "tags": tag_list}


@router.put("/{meme_id}/tags")
async def update_meme_tags(
    meme_id: int,
    tags: list[str] = Body(..., embed=True),
    _=Depends(verify_admin)
):
    """修改表情包标签"""
    meme_service = get_meme_service()

    # 检查表情包是否存在
    info = await meme_service.get_meme_info(meme_id)
    if not info:
        raise HTTPException(status_code=404, detail="Meme not found")

    try:
        # 标签标准化：去空格、转小写、去重
        normalized_tags = list(dict.fromkeys([t.strip().lower() for t in tags if t.strip()]))
        await meme_service.update_tags(meme_id, normalized_tags)
        logger.info(f"WebUI 更新表情包 {meme_id} 标签为 {normalized_tags}")
        return {"message": "Tags updated"}
    except Exception as e:
        logger.error(f"更新标签失败: {e}")
        raise HTTPException(status_code=500, detail=f"Database error: {e!s}") from None


@router.delete("/{meme_id}")
async def delete_meme(meme_id: int, _=Depends(verify_admin)):
    """删除表情包"""
    meme_service = get_meme_service()
    info = await meme_service.get_meme_info(meme_id)
    if not info:
        raise HTTPException(status_code=404, detail="Meme not found")
    success = await meme_service.delete_meme(meme_id, delete_file=True)
    if not success:
        raise HTTPException(status_code=500, detail="Delete failed")
    return {"message": "Meme deleted"}


@router.get("/image")
async def get_meme_image(path: str, _=Depends(verify_admin)):
    """根据文件路径返回图片（用于前端预览）"""
    storage_path = _get_cfg().meme_storage_path
    if not storage_path:
        raise HTTPException(status_code=500, detail="Meme storage not configured")
    base = Path(storage_path).resolve()
    req_path = Path(path).resolve()
    if not req_path.is_relative_to(base):
        raise HTTPException(status_code=400, detail="Invalid path")
    if not req_path.exists():
        raise HTTPException(status_code=404, detail="Image not found")
    return FileResponse(req_path)
