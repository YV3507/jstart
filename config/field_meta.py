# config/field_meta.py
"""
配置字段元数据聚合器。

各 config/fields/*.py 模块可定义 `FIELD_META` 字典（键为字段小写名，
值为元数据 dict），本模块在导入时汇总所有模块的 `FIELD_META` 并派生
供 constants / config_sections 消费的视图：

  FIELD_META              — 全量汇总（字段名 → 元数据）
  FIELD_VISIBILITY        — 可见性非默认(read_write)的字段
  RESTART_REQUIRED_FIELDS — 需重启生效的字段
  NUMERIC_LIST_FIELDS     — 数字列表字段（Any 注解，需显式声明）
  FIELD_LABELS            — 中文标签覆盖表（未覆盖字段由 _snake_to_label 自动生成）
  FIELD_SECTIONS          — 字段 → WebUI 卡片路径（可多个，section/card）

元数据项及默认值：
  visibility        — 可见性，默认 "read_write"
  label             — 中文标签覆盖，默认按字段名自动生成
  restart_required  — 需重启生效，默认 False
  numeric_list      — 数字列表字段（before-validator Any 类型），默认 False
  picker            — WebUI 来源选择器类型（user/group/wechat_raw_user），默认无
  section           — WebUI 展示位置（section/card），默认不展示

新增配置项时只需在对应 fields 模块中定义常量并补充一条 FIELD_META 记录，
无需再修改 constants / config_sections。
"""

import importlib


def _to_tuple(value: object) -> tuple:
    """把元数据中的 section 值规范化为元组（支持单个字符串或列表）。"""
    if isinstance(value, (list, tuple)):
        return tuple(value)
    return (value,)


# 字段模块汇总顺序（按字母序，保证派生结果确定性）。
# 公开导出：config.field_registry 复用同一列表收集"配置字段全集"。
FIELD_MODULES: tuple[str, ...] = (
    "access", "agent", "core", "interaction", "llm", "memory",
    "message", "qqbot", "ratelimit", "security", "vision", "webui",
    "wechat",
)


def _collect_field_meta() -> dict[str, dict]:
    """汇总所有 fields 模块的 FIELD_META，返回字段小写名 → 元数据。"""
    merged: dict[str, dict] = {}
    for mod_name in FIELD_MODULES:
        mod = importlib.import_module(f"config.fields.{mod_name}")
        for name, meta in getattr(mod, "FIELD_META", {}).items():
            merged[name] = dict(meta)
    return merged


FIELD_META: dict[str, dict] = _collect_field_meta()

# ---------------------------------------------------------------------------
# 派生视图（供 config/field_registry、config/config_sections 使用）
# ---------------------------------------------------------------------------

FIELD_VISIBILITY: dict[str, str] = {
    name: meta["visibility"]
    for name, meta in FIELD_META.items()
    if meta.get("visibility") not in (None, "read_write")
}

RESTART_REQUIRED_FIELDS: set[str] = {
    name for name, meta in FIELD_META.items() if meta.get("restart_required")
}

NUMERIC_LIST_FIELDS: set[str] = {
    name for name, meta in FIELD_META.items() if meta.get("numeric_list")
}

FIELD_LABELS: dict[str, str] = {
    name: meta["label"] for name, meta in FIELD_META.items() if meta.get("label")
}

FIELD_SECTIONS: dict[str, tuple[str, ...]] = {
    name: _to_tuple(meta["section"])
    for name, meta in FIELD_META.items()
    if meta.get("section")
}
