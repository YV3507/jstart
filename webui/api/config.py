# webui/api/config.py
"""
系统配置管理 API — 后端驱动渲染配置页面。

职责：
  提供运行时配置的读取和写入端点：
  - GET /：返回全部配置字段的 sections 结构（含可见性/类型/默认值/标签）
    前端据此动态渲染配置页面，新增配置项无需改前端代码
  - PUT /：批量保存可读写字段（read_write 类型）
  - PUT /apikeys：单独保存敏感字段（write_only 类型，响应脱敏）

visibility 四级可见性系统详见 config/field_registry.py 中的 FIELD_VISIBILITY 定义。

关联文档：
  - 配置加载架构：config/config_loader.py（Settings 元类）
  - 字段可见性定义：config/field_registry.py（FIELD_VISIBILITY）
  - ConfigView 基类：base/config_view_base.py
  - 前端配置页面：webui-frontend/src/pages/Settings/
"""

import asyncio
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException

from config.config_loader import (
    FIELD_VISIBILITY,
    READ_WRITE_FIELDS,
    SETTINGS_JSON_PATH,
    WRITE_ONLY_FIELDS,
    Settings,
    _convert_value_type,
    config,
    reload_settings,
    restore_settings_backup,
    write_json_settings,
)
from config.config_sections import CONFIG_SECTIONS
from config.field_meta import FIELD_META
from config.field_registry import RESTART_REQUIRED_FIELDS, get_field_label
from utils.infra.logger import logger

from .auth import verify_admin

router = APIRouter()


def _mask_sensitive(value: Any) -> Any:
    if not isinstance(value, str) or not value:
        return value
    return value[:4] + "****" + value[-4:] if len(value) > 8 else "****"


def _has_error_on_updated_fields(issues, updated: dict[str, Any]) -> bool:
    """热重载返回的 error 级校验是否命中本次更新的字段。

    issues 中的 field 为配置常量名（如 LLM_API_KEY），updated 的键为小写字段名，
    统一转大写后比较，避免无关字段的历史错误（如 ADMIN_IDS 未配置）误伤本次保存。
    """
    updated_upper = {k.upper() for k in updated}
    return any(
        issue.level == "error" and issue.field in updated_upper
        for issue in issues
    )


def _error_summary(issues, updated: dict[str, Any]) -> str:
    """汇总命中本次更新字段的 error 级校验文案（供回滚提示使用）。"""
    updated_upper = {k.upper() for k in updated}
    messages = [
        issue.message for issue in issues
        if issue.level == "error" and issue.field in updated_upper
    ]
    return "; ".join(messages) or "配置值不合法"


def _restart_needed_after_reload(updates: dict[str, Any]) -> list[str]:
    """对比修改前后值，返回实际发生变化且需重启进程才生效的字段。

    调用时机：必须在 reload_settings() 之后（config 代理此时指向新 Settings）。
    """
    return [
        key for key in updates
        if key in RESTART_REQUIRED_FIELDS
        and getattr(config, key, None) != _convert_value_type(key, updates[key])
    ]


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
                # hidden 字段（如 webui_secret_key）的默认值可能为实际生效密钥，必须脱敏
                default_val = None

            items[field_name] = {
                "value": display_val,
                "default": default_val,
                "type": field_type,
                "visibility": visibility,
                "label": get_field_label(field_name),
                "needs_restart": field_name in RESTART_REQUIRED_FIELDS,
                # 来源选择器类型（user/group/wechat_raw_user）；无则为 None，
                # 前端据此在列表字段上渲染「从最近消息添加」入口。
                "picker": FIELD_META.get(field_name, {}).get("picker"),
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

    # 严格类型转换：int/float 字段值不合法时直接拒绝，避免坏值落盘导致下次启动崩溃
    cleaned = {}
    for key, value in (updates or {}).items():
        try:
            cleaned[key] = _convert_value_type(key, value, strict=True)
        except (ValueError, TypeError):
            raise HTTPException(status_code=400, detail=f"字段 {key} 的值类型不正确（应为数字）") from None

    # 写盘前备份：热重载失败时回滚 settings.json，保证磁盘与内存状态一致
    backup = None
    if SETTINGS_JSON_PATH.exists():
        try:
            backup = SETTINGS_JSON_PATH.read_text(encoding="utf-8")
        except Exception:
            backup = None

    try:
        # 同步文件写入 + 全量热重载移入线程池，避免阻塞事件循环
        await asyncio.to_thread(
            write_json_settings, cleaned, field_whitelist=READ_WRITE_FIELDS
        )
    except Exception as e:
        logger.error(f"写入 settings.json 失败: {e}")
        raise HTTPException(status_code=500, detail="配置保存失败") from None
    try:
        issues = await asyncio.to_thread(reload_settings)
    except Exception as e:
        logger.error(f"热重载失败: {e}，回滚 settings.json")
        # 恢复文件 + 同步重载内存（异常分支下 _current_settings 仍为旧值，重载安全）
        await asyncio.to_thread(restore_settings_backup, backup)
        raise HTTPException(status_code=400, detail="配置校验失败，已回滚本次修改，请检查输入值") from None
    # 本次更新的字段触发 error 级校验（如清空 LLM_API_KEY）：同样回滚，
    # 避免非法配置持久化后运行期服务静默失效、磁盘与内存状态不一致
    if _has_error_on_updated_fields(issues, cleaned):
        err_summary = _error_summary(issues, cleaned)
        logger.error(f"本次修改触发配置错误校验，回滚 settings.json: {err_summary}")
        # 恢复文件 + 重新热重载内存：仅还原磁盘会让运行配置停留在非法值
        await asyncio.to_thread(restore_settings_backup, backup)
        raise HTTPException(
            status_code=400,
            detail=f"配置校验失败，已回滚本次修改: {err_summary}",
        )
    restart_needed = _restart_needed_after_reload(cleaned)
    warnings = [issue.message for issue in issues]
    if restart_needed:
        warnings.append(f"以下字段需要重启进程才能生效: {', '.join(restart_needed)}")
    return {
        "message": "配置已更新并热重载",
        "warnings": warnings,
        "restart_needed": restart_needed,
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
        try:
            cleaned[key] = _convert_value_type(key, value, strict=True)
        except (ValueError, TypeError):
            raise HTTPException(status_code=400, detail=f"字段 {key} 的值类型不正确") from None

    backup = None
    if SETTINGS_JSON_PATH.exists():
        try:
            backup = SETTINGS_JSON_PATH.read_text(encoding="utf-8")
        except Exception:
            backup = None

    try:
        # 同步文件写入 + 全量热重载移入线程池，避免阻塞事件循环
        await asyncio.to_thread(
            write_json_settings, cleaned, field_whitelist=WRITE_ONLY_FIELDS
        )
    except Exception as e:
        logger.error(f"写入 API Key 到 settings.json 失败: {e}")
        raise HTTPException(status_code=500, detail="API Key 保存失败") from None
    try:
        issues = await asyncio.to_thread(reload_settings)
    except Exception as e:
        logger.error(f"热重载失败: {e}，回滚 settings.json")
        # 恢复文件 + 同步重载内存（异常分支下 _current_settings 仍为旧值，重载安全）
        await asyncio.to_thread(restore_settings_backup, backup)
        raise HTTPException(status_code=400, detail="配置校验失败，已回滚本次修改，请检查输入值") from None
    # 本次更新的字段触发 error 级校验（如清空 LLM_API_KEY）：同样回滚，
    # 避免非法配置持久化后运行期服务静默失效、磁盘与内存状态不一致
    if _has_error_on_updated_fields(issues, cleaned):
        err_summary = _error_summary(issues, cleaned)
        logger.error(f"本次修改触发配置错误校验，回滚 settings.json: {err_summary}")
        # 恢复文件 + 重新热重载内存：仅还原磁盘会让运行配置停留在非法值
        await asyncio.to_thread(restore_settings_backup, backup)
        raise HTTPException(
            status_code=400,
            detail=f"配置校验失败，已回滚本次修改: {err_summary}",
        )
    restart_needed = _restart_needed_after_reload(cleaned)
    warnings = [issue.message for issue in issues]
    if restart_needed:
        warnings.append(f"以下字段需要重启进程才能生效: {', '.join(restart_needed)}")
    return {
        "message": "API Key 已更新并热重载",
        "updated_fields": list(cleaned.keys()),
        "warnings": warnings,
        "restart_needed": restart_needed,
    }
