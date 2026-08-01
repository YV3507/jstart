# webui/api/config.py
"""
系统配置管理 API — 后端驱动渲染配置页面。

职责：
  提供运行时配置的读取和写入端点：
  - GET /：返回全部配置字段的 sections 结构（含可见性/类型/默认值/标签）
    前端据此动态渲染配置页面，新增配置项无需改前端代码
  - PUT /：批量保存可读写字段（read_write 类型）
  - PUT /apikeys：单独保存敏感字段（write_only 类型，响应脱敏）

visibility 四级可见性系统详见 config/constants.py 中的 FIELD_VISIBILITY 定义。

关联文档：
  - 配置加载架构：config/config_loader.py（Settings 元类）
  - 字段可见性定义：config/constants.py（FIELD_VISIBILITY）
  - ConfigView 基类：base/config_view_base.py
  - 前端配置页面：webui-frontend/src/pages/Settings/
"""

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException

from config.config_loader import (
    FIELD_VISIBILITY,
    READ_WRITE_FIELDS,
    WRITE_ONLY_FIELDS,
    Settings,
    _convert_value_type,
    config,
    reload_settings,
    write_json_settings,
)
from config.constants import CONFIG_SECTIONS, RESTART_REQUIRED_FIELDS, get_field_label
from utils.infra.logger import logger

from .auth import verify_admin

router = APIRouter()


def _mask_sensitive(value: Any) -> Any:
    if not isinstance(value, str) or not value:
        return value
    return value[:4] + "****" + value[-4:] if len(value) > 8 else "****"


@router.get("/")
async def get_config(_=Depends(verify_admin)):
    """返回所有配置字段及其元数据，包含 sections 结构供前端自动渲染"""
    import config as default_config
    items = {}
    errors = []

    all_fields = Settings.model_fields.keys()
    for field_name in sorted(all_fields):
        if field_name == "model_config":
            continue
        try:
            visibility = FIELD_VISIBILITY.get(field_name, "read_write")

            try:
                default_val = getattr(default_config, field_name.upper(), None)
            except AttributeError:
                default_val = None

            field_type = None
            display_val = None

            if visibility in ("read_write", "read_only"):
                try:
                    current_val = getattr(config, field_name)
                except AttributeError:
                    logger.warning(f"字段 {field_name} 在配置中不存在，跳过")
                    continue
                field_type = type(current_val).__name__
                display_val = current_val
            elif visibility == "write_only":
                try:
                    current_val = getattr(config, field_name)
                except AttributeError:
                    logger.warning(f"字段 {field_name} 在配置中不存在，跳过")
                    continue
                field_type = type(current_val).__name__
                display_val = None
                # write_only 字段的默认值同样可能含敏感信息，一并脱敏
                default_val = None
            elif visibility == "hidden":
                field_type = "str"
                display_val = None

            items[field_name] = {
                "value": display_val,
                "default": default_val,
                "type": field_type,
                "visibility": visibility,
                "label": get_field_label(field_name),
                "needs_restart": field_name in RESTART_REQUIRED_FIELDS,
            }
        except Exception as e:
            logger.warning(f"获取配置字段 {field_name} 失败: {e}")
            errors.append(f"{field_name}: {e!s}")
            continue
    if errors:
        logger.error(f"配置页面部分字段获取失败: {errors}")
    return {
        "sections": CONFIG_SECTIONS,
        "items": items,
    }


@router.put("/")
async def update_config(
    updates: dict[str, Any] = Body(..., description="要更新的配置键值对"),
    _=Depends(verify_admin)
):
    illegal = [key for key in updates if key not in READ_WRITE_FIELDS]
    if illegal:
        raise HTTPException(status_code=400, detail=f"以下字段不可编辑或仅可通过 /apikeys 接口修改: {illegal}")

    cleaned = {}
    for key, value in (updates or {}).items():
        cleaned[key] = _convert_value_type(key, value)

    try:
        write_json_settings(cleaned, field_whitelist=READ_WRITE_FIELDS)
    except Exception as e:
        logger.error(f"写入 settings.json 失败: {e}")
        raise HTTPException(status_code=500, detail="配置保存失败")
    try:
        issues = reload_settings()
    except Exception as e:
        logger.error(f"热重载失败: {e}")
        raise HTTPException(status_code=500, detail="配置已保存但热重载失败，请检查日志")
    return {
        "message": "配置已更新并热重载",
        "warnings": [issue.message for issue in issues]
    }


@router.put("/apikeys")
async def update_apikeys(
    updates: dict[str, Any] = Body(..., description="要更新的 API Key 键值对"),
    _=Depends(verify_admin)
):
    illegal = [key for key in updates if key not in WRITE_ONLY_FIELDS]
    if illegal:
        raise HTTPException(status_code=400, detail=f"以下字段不是 API Key 或不可修改: {illegal}")

    cleaned = {}
    for key, value in updates.items():
        cleaned[key] = _convert_value_type(key, value)

    try:
        write_json_settings(cleaned, field_whitelist=WRITE_ONLY_FIELDS)
    except Exception as e:
        logger.error(f"写入 API Key 到 settings.json 失败: {e}")
        raise HTTPException(status_code=500, detail="API Key 保存失败")
    try:
        issues = reload_settings()
    except Exception as e:
        logger.error(f"热重载失败: {e}")
        raise HTTPException(status_code=500, detail="API Key 已保存但热重载失败，请检查日志")
    return {
        "message": "API Key 已更新并热重载",
        "updated_fields": list(cleaned.keys()),
        "warnings": [issue.message for issue in issues]
    }
