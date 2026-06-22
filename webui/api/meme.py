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

import shutil
from pathlib import Path
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Query, Body
from pydantic import BaseModel
from fastapi.responses import FileResponse

from core.config_view import WebUIConfig
from base.service_registry import Services
from utils.infra.logger import logger
from utils.text.meme_utils import calculate_file_hash
from .auth import verify_admin


def _get_cfg() -> WebUIConfig:
    return WebUIConfig.from_global()

router = APIRouter()


class MemeInfo(BaseModel):
    id: int
    file_path: str
    tags: List[str]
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
    tag: Optional[str] = None,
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

    # 验证文件类型
    content_type = file.content_type or ""
    if not content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="Only image files allowed")

    storage_path = _get_cfg().meme_storage_path
    if not storage_path:
        raise HTTPException(status_code=500, detail="Meme storage path not configured")

    # 保存临时文件计算哈希
    content = await file.read()
    safe_name = Path(file.filename or "upload").name
    storage_path_str = storage_path or ""
    temp_path = Path(storage_path_str) / f"temp_upload_{safe_name}"
    temp_path.write_bytes(content)

    try:
        file_hash = calculate_file_hash(temp_path)
        if not file_hash:
            raise HTTPException(status_code=500, detail="Failed to compute hash")
        # 检查重复
        exists = await meme_service.check_hash_exists(file_hash)
        if exists:
            raise HTTPException(status_code=400, detail="Image already exists in meme library")

        ext = Path(file.filename or ".jpg").suffix or ".jpg"
        assert storage_path_str is not None
        new_path = Path(storage_path_str) / f"{file_hash}{ext}"
        shutil.move(str(temp_path), str(new_path))

        tag_list = [t.strip().lower() for t in tags.split(",") if t.strip()]
        meme_id = await meme_service.add_meme(
            file_hash=file_hash,
            file_path=str(new_path),
            source="webui",
            tags=tag_list
        )
        if meme_id == -1:
            raise HTTPException(status_code=500, detail="Database insert failed")
        return {"id": meme_id, "tags": tag_list}
    finally:
        if temp_path.exists():
            temp_path.unlink()


@router.put("/{meme_id}/tags")
async def update_meme_tags(
    meme_id: int,
    tags: List[str] = Body(..., embed=True),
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
        raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")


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
    base = Path(_get_cfg().meme_storage_path).resolve()
    req_path = Path(path).resolve()
    if not req_path.is_relative_to(base):
        raise HTTPException(status_code=400, detail="Invalid path")
    if not req_path.exists():
        raise HTTPException(status_code=404, detail="Image not found")
    return FileResponse(req_path)