# webui/api/peers.py
"""
最近消息来源（peer）管理 API。

「来源」是机器人实际收到过消息的用户/群，用于 WebUI 白名单/管理员列表的
选择器：手工输入 ``qqbot:u:<openid>`` 这类 ID 不现实，从最近活跃来源里选
更符合使用习惯。

数据来自 ``core/peer_activity``（入站入口在权限过滤之前记录），而不是记忆库
会话列表——未通过白名单的消息不会进记忆，而那正是最需要添加的场景。

端点：
  - GET  /                 列出最近来源（支持 platform/kind/搜索/limit）
  - POST /import-memory    从记忆库会话 ID 兜底导入
  - PATCH /{peer_id}       设置本地别名
  - DELETE /{peer_id}      删除单条记录
  - POST /clear            清空
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from base.identity import normalize_group_id, normalize_user_id, raw_id
from base.service_registry import Services
from config.config_loader import config
from core.peer_activity import get_peer_activity
from utils.infra.logger import logger

from .auth import verify_admin

router = APIRouter()

# 用户类列表字段（按 normalize 后比较）
_USER_LIST_FIELDS = ("admin_ids", "allowed_friend_ids", "blacklist_user_ids")
# 群类列表字段
_GROUP_LIST_FIELDS = ("allowed_group_ids",)


def _split_raw_list(value: Any) -> set[str]:
    """把「逗号分隔字符串 / 可迭代」统一成去空白后的集合。"""
    if value is None:
        return set()
    if isinstance(value, str):
        parts = value.replace("\n", ",").split(",")
        return {p.strip() for p in parts if p.strip()}
    return {str(v).strip() for v in value if str(v).strip()}


def _configured_lists() -> dict[str, Any]:
    """读取当前配置的 ID 列表（全部 normalize 后用于比较）。"""
    users = {
        field: {normalize_user_id(value) for value in _split_raw_list(getattr(config, field, None))}
        for field in _USER_LIST_FIELDS
    }
    groups = {
        field: {normalize_group_id(value) for value in _split_raw_list(getattr(config, field, None))}
        for field in _GROUP_LIST_FIELDS
    }
    # 微信用原始 wxid 字符串（不带 wechat:u: 前缀）
    wechat = {"wechat_allow_users": _split_raw_list(getattr(config, "wechat_allow_users", None))}
    return {"users": users, "groups": groups, "wechat": wechat}


def _configured_in(peer_id: str, kind: str, lists: dict[str, Any]) -> list[str]:
    """返回该来源已存在于哪些配置列表。"""
    result: list[str] = []
    if kind == "group":
        normalized = normalize_group_id(peer_id)
        for field, values in lists["groups"].items():
            if normalized in values:
                result.append(field)
        return result
    normalized = normalize_user_id(peer_id)
    for field, values in lists["users"].items():
        if normalized in values:
            result.append(field)
    if peer_id.startswith("wechat:"):
        for field, values in lists["wechat"].items():
            if raw_id(peer_id) in values:
                result.append(field)
    return result


@router.get("/")
async def list_peers(
    platform: str | None = Query(None, description="按平台过滤：qq / qqbot / wechat"),
    kind: str | None = Query(None, description="按类型过滤：user / group"),
    q: str | None = Query(None, description="按 ID 或名称模糊搜索"),
    limit: int = Query(200, ge=1, le=500),
    _=Depends(verify_admin),
):
    """列出机器人最近接收到的消息来源。"""
    registry = get_peer_activity()
    lists = _configured_lists()
    items = [
        rec.public(configured_in=_configured_in(rec.id, rec.kind, lists))
        for rec in registry.entries(platform=platform, kind=kind, query=q, limit=limit)
    ]
    return {"items": items, "stats": registry.stats()}


@router.post("/import-memory")
async def import_from_memory(_=Depends(verify_admin)):
    """从记忆库现有会话 ID 导入来源（名称未知，作为历史兜底）。"""
    service = Services.memory()
    if service is None or not hasattr(service, "get_conversation_ids"):
        raise HTTPException(status_code=503, detail="Memory service not available")
    try:
        conversation_ids = await service.get_conversation_ids()
    except Exception as exc:
        logger.warning(f"导入记忆会话到来源列表失败: {type(exc).__name__}: {exc}")
        raise HTTPException(status_code=500, detail="读取记忆会话失败") from None
    registry = get_peer_activity()
    added = registry.import_from_conversations(conversation_ids)
    logger.info(f"来源选择器: 从记忆库导入 {added} 条来源，当前共 {len(registry)} 条")
    return {"added": added, "total": len(registry)}


@router.post("/{peer_id}/alias")
async def rename_alias(
    peer_id: str,
    payload: dict[str, Any] = Body(...),
    _=Depends(verify_admin),
):
    """设置来源的本地别名（仅影响 WebUI 展示）。"""
    alias = str(payload.get("alias") or "")[:32]
    if not get_peer_activity().set_alias(peer_id, alias):
        raise HTTPException(status_code=404, detail="来源不存在")
    logger.info(f"来源选择器: 设置别名 {peer_id} -> {alias or '(空)'}")
    return {"id": peer_id, "alias": alias}


@router.delete("/{peer_id}")
async def delete_peer(peer_id: str, _=Depends(verify_admin)):
    """删除单条来源记录（不修改配置列表）。"""
    if not get_peer_activity().remove(peer_id):
        raise HTTPException(status_code=404, detail="来源不存在")
    logger.info(f"来源选择器: 删除来源 {peer_id}")
    return {"removed": 1}


@router.post("/clear")
async def clear_peers(_=Depends(verify_admin)):
    """清空来源记录（不修改配置列表）。"""
    removed = get_peer_activity().clear()
    logger.info(f"来源选择器: 清空来源记录，删除 {removed} 条")
    return {"removed": removed}
