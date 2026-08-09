# webui/api/expression.py
"""
商标签映射管理 API

提供对 utils/meme_utils 中三张映射表（emoji / mface / face）的运行时
查看、添加、修改、删除操作，所有变更自动持久化到 data/memes/ 下的 JSON 文件，
进程重启后保留。
"""

import asyncio

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from utils.infra.logger import logger
from utils.text.meme_utils import (
    delete_emoji_mapping,
    delete_face_mapping,
    delete_mface_mapping,
    get_emoji_map,
    get_face_id_map,
    get_face_preview_url,
    get_mface_map,
    set_emoji_mapping,
    set_face_mapping,
    set_mface_mapping,
)

from .auth import verify_admin

router = APIRouter()


class MfaceParams(BaseModel):
    emoji_package_id: str
    emoji_id: str
    key: str = ""
    summary: str = ""


class FaceParams(BaseModel):
    id: int


class EmojiParams(BaseModel):
    emoji: str


# =============================================================================
# Unicode Emoji 映射管理
# =============================================================================


@router.get("/emoji/list")
async def list_emoji_mappings(_=Depends(verify_admin)) -> dict:
    """返回所有 emoji 映射（标签 → Unicode emoji）。"""
    return {"mappings": get_emoji_map(), "total": len(get_emoji_map())}


@router.put("/emoji/{tag}")
async def update_emoji_mapping(tag: str, params: EmojiParams, _=Depends(verify_admin)) -> dict:
    """添加或更新一条 emoji 映射。tag 为表情标签名，emoji 为 Unicode 字符。"""
    await asyncio.to_thread(set_emoji_mapping, tag, params.emoji)
    logger.info(f"WebUI 更新 emoji 映射: {tag} -> {params.emoji}")
    return {"message": f"Emoji mapping for '{tag}' updated", "tag": tag}


@router.delete("/emoji/{tag}")
async def remove_emoji_mapping(tag: str, _=Depends(verify_admin)) -> dict:
    """删除一条 emoji 映射。"""
    if await asyncio.to_thread(delete_emoji_mapping, tag):
        logger.info(f"WebUI 删除 emoji 映射: {tag}")
        return {"message": f"Emoji mapping for '{tag}' deleted", "tag": tag}
    raise HTTPException(status_code=404, detail=f"Emoji mapping '{tag}' not found")


# =============================================================================
# 商城表情（mface）映射管理
# =============================================================================


@router.get("/mface/list")
async def list_mface_mappings(_=Depends(verify_admin)) -> dict:
    """返回所有 mface 映射（标签 → {emoji_package_id, emoji_id, key, summary}）。"""
    return {"mappings": get_mface_map(), "total": len(get_mface_map())}


@router.put("/mface/{tag}")
async def update_mface_mapping(tag: str, params: MfaceParams, _=Depends(verify_admin)) -> dict:
    """添加或更新一条 mface 映射。"""
    await asyncio.to_thread(set_mface_mapping, tag, params.model_dump())
    logger.info(f"WebUI 更新 mface 映射: {tag}")
    return {"message": f"Mface mapping for '{tag}' updated", "tag": tag}


@router.delete("/mface/{tag}")
async def remove_mface_mapping(tag: str, _=Depends(verify_admin)) -> dict:
    """删除一条 mface 映射。"""
    if await asyncio.to_thread(delete_mface_mapping, tag):
        logger.info(f"WebUI 删除 mface 映射: {tag}")
        return {"message": f"Mface mapping for '{tag}' deleted", "tag": tag}
    raise HTTPException(status_code=404, detail=f"Mface mapping '{tag}' not found")


# =============================================================================
# 小黄豆表情（face）映射管理
# =============================================================================


@router.get("/face/list")
async def list_face_mappings(_=Depends(verify_admin)) -> dict:
    """返回所有 face 映射（标签 → {id, preview_url}）。preview_url 为 QQ 表情 CDN 图片。"""
    raw = get_face_id_map()
    mappings = {
        tag: {"id": face_id, "preview_url": get_face_preview_url(face_id)}
        for tag, face_id in raw.items()
    }
    return {"mappings": mappings, "total": len(mappings)}


@router.put("/face/{tag}")
async def update_face_mapping(tag: str, params: FaceParams, _=Depends(verify_admin)) -> dict:
    """添加或更新一条 face 映射。"""
    await asyncio.to_thread(set_face_mapping, tag, params.id)
    logger.info(f"WebUI 更新 face 映射: {tag} -> id={params.id}")
    return {"message": f"Face mapping for '{tag}' updated", "tag": tag, "id": params.id}


@router.delete("/face/{tag}")
async def remove_face_mapping(tag: str, _=Depends(verify_admin)) -> dict:
    """删除一条 face 映射。"""
    if await asyncio.to_thread(delete_face_mapping, tag):
        logger.info(f"WebUI 删除 face 映射: {tag}")
        return {"message": f"Face mapping for '{tag}' deleted", "tag": tag}
    raise HTTPException(status_code=404, detail=f"Face mapping '{tag}' not found")
