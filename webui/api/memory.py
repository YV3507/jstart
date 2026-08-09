# webui/api/memory.py
"""
长期记忆管理 API — 会话列表 + 记忆时间线 + 搜索/编辑。

职责：
  提供长期记忆的可视化管理端点，支持：
  - 列出所有会话
  - 按会话查看记忆时间线（分页、降序）
  - 全文搜索记忆内容
  - 编辑/删除单条记忆

依赖 MemoryService 且要求其实现 MemoryAdminService 接口。
当前文件后端支持全部功能，ChromaDB 后端受限。

关联文档：
  - 记忆服务门面：core/services/memory.py
  - 文件后端管理 Mixin：memory/file_admin.py
  - 前端页面：webui-frontend/src/pages/MemoryManage/
"""

from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from base.interfaces import MemoryAdminService
from base.service_registry import Services
from utils.infra.logger import logger

from .auth import verify_admin

router = APIRouter()


def get_memory_service():
    service = Services.memory()
    if service is None:
        raise HTTPException(status_code=503, detail="Memory service not available")
    if not isinstance(service, MemoryAdminService):
        raise HTTPException(501, detail="Memory service does not support admin operations")
    return service


@router.get("/conversations")
async def list_conversations(_=Depends(verify_admin)):
    service = get_memory_service()
    logger.debug(f"记忆服务类型: {type(service).__module__}.{type(service).__qualname__}")
    return await service.get_conversation_ids()


@router.get("/timeline")
async def memory_timeline(
    conversation_id: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    _=Depends(verify_admin)
):
    service = get_memory_service()
    result = await service.list_memories(
        conversation_id=conversation_id,
        page=1,
        page_size=limit,
        sort_order="desc"
    )
    items = []
    for item in result.get("items", []):
        meta = item.get("metadata", {})
        ts = meta.get("timestamp", 0)
        try:
            date_str = (
                datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
                if ts else ""
            )
        except (TypeError, ValueError, OSError, OverflowError):
            # 脏数据（非数字/越界时间戳）不阻断整页，降级为空日期
            date_str = ""
        items.append({
            "id": item["id"],
            "content": item["content"][:100] + "..." if len(item["content"]) > 100 else item["content"],
            "role": meta.get("role", ""),
            "source_type": meta.get("type", ""),
            "timestamp": ts,
            "date": date_str,
        })
    return {"items": items, "total": result.get("total", 0)}


@router.get("/")
async def list_memories(
    conversation_id: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    keyword: str | None = Query(None),
    role: str | None = Query(None),
    _=Depends(verify_admin)
):
    service = get_memory_service()
    logger.debug(f"记忆服务类型: {type(service).__module__}.{type(service).__qualname__}")
    return await service.list_memories(
        conversation_id=conversation_id,
        page=page,
        page_size=page_size,
        keyword=keyword,
        role=role
    )


@router.delete("/{memory_id}")
async def delete_memory(memory_id: str, _=Depends(verify_admin)):
    service = get_memory_service()
    success = await service.delete_memory(memory_id)
    if not success:
        raise HTTPException(500, detail="Delete failed")
    return {"message": "Memory deleted"}


@router.put("/{memory_id}")
async def update_memory(
    memory_id: str,
    content: str = Body(..., embed=True),
    _=Depends(verify_admin)
):
    service = get_memory_service()
    success = await service.update_memory(memory_id, content)
    if not success:
        raise HTTPException(500, detail="Update failed")
    return {"message": "Memory updated"}
