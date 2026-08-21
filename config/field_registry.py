# config/field_registry.py
"""
配置字段注册表（派生层）。

本模块是"字段元数据"的第二派生层（第一层为 config.field_meta），
由 ADR-0018 重构前的 constants.py 正名而来：它已不再包含任何配置
默认值常量（默认值统一在 config/fields/*.py 内就地定义），只负责
从 field_meta 与字段模块派生 WebUI/加载器消费的视图：

  FIELD_VISIBILITY  = 可见性非默认(read_write)的字段，其分类取值：
      read_write  = 可读可写 — 普通配置项
      write_only  = 不可读可写 — API Key 类，读取时返回 null
      read_only   = 可读不可写 — 需重启/仅文件配置，不可通过 WebUI 修改
      hidden      = 不可读不可写 — 安全/内部字段，完全不暴露

  READ_WRITE_FIELDS / WRITE_ONLY_FIELDS / READ_ONLY_FIELDS / HIDDEN_FIELDS
      — 由 FIELD_VISIBILITY 推导；不在其中的字段视为隐式 read_write。
  WRITABLE_FIELDS   — READ_WRITE ∪ WRITE_ONLY（settings.json 白名单）。
  DEFAULT_FIELD_NAMES — 配置字段全集（UPPER_CASE 常量名），由字段模块
      模块命名空间收集，是 _SettingsMeta 与隐式 read_write 补全的
      唯一真实来源（不依赖 Settings，故本模块无循环依赖）。

依赖方向（无环）：fields/*.py → field_meta → 本模块 → config_loader。
"""

import importlib

from config.field_meta import (
    FIELD_LABELS,
    FIELD_MODULES,
    FIELD_VISIBILITY,
)
from config.field_meta import (
    # 以下两项为本模块的**重导出**（config_loader / webui 经本模块消费），
    # 冗余别名写法满足 F401（明确声明"此处即再导出点"）
    NUMERIC_LIST_FIELDS as NUMERIC_LIST_FIELDS,
)
from config.field_meta import (
    RESTART_REQUIRED_FIELDS as RESTART_REQUIRED_FIELDS,
)

# =============================================================================
# 配置字段全集（从字段模块命名空间收集）
# =============================================================================

# 元类特例：唯一两个非 UPPER_CASE 的配置常量名（OneBot 令牌，沿用历史命名）
_LOWERCASE_FIELD_CONSTANTS = frozenset({"onebot_access_token", "onebot_secret"})


def _collect_default_field_names() -> set[str]:
    """遍历所有字段模块，收集配置字段常量名（UPPER_CASE + OneBot 特例）。

    排除：下划线开头（模块内辅助名）、FIELD_META。
    跨模块导入的常量（如 webui.py 引入 access.ADMIN_IDS）经 set 去重。
    """
    names: set[str] = set()
    for mod_name in FIELD_MODULES:
        mod = importlib.import_module(f"config.fields.{mod_name}")
        for name in mod.__dict__:
            if name.startswith("_") or name == "FIELD_META":
                continue
            if name.isupper() or name in _LOWERCASE_FIELD_CONSTANTS:
                names.add(name)
    return names


# 字段全集（UPPER_CASE 常量名）。与 FIELD_META 汇总共用同一模块列表，
# 因此字段名集合在热重载时不变（仅值变化），可安全缓存。
DEFAULT_FIELD_NAMES: frozenset[str] = frozenset(_collect_default_field_names())

# =============================================================================
# 从 FIELD_VISIBILITY 推导的四类集合
# =============================================================================

READ_WRITE_FIELDS: set[str] = set()
WRITE_ONLY_FIELDS: set[str] = set()
READ_ONLY_FIELDS: set[str] = set()
HIDDEN_FIELDS: set[str] = set()


def _derive_all_from_visibility() -> None:
    """从 FIELD_VISIBILITY 派生四个分类集合，原地更新以保持跨模块引用有效。

    不在 FIELD_VISIBILITY 中的字段视为隐式 read_write。
    """
    global READ_WRITE_FIELDS, WRITE_ONLY_FIELDS, READ_ONLY_FIELDS, HIDDEN_FIELDS
    READ_WRITE_FIELDS.clear()
    WRITE_ONLY_FIELDS.clear()
    READ_ONLY_FIELDS.clear()
    HIDDEN_FIELDS.clear()
    for k, v in FIELD_VISIBILITY.items():
        if v == "read_write":
            READ_WRITE_FIELDS.add(k)
        elif v == "write_only":
            WRITE_ONLY_FIELDS.add(k)
        elif v == "read_only":
            READ_ONLY_FIELDS.add(k)
        elif v == "hidden":
            HIDDEN_FIELDS.add(k)
    # 从字段全集补全隐式 read_write 字段（不依赖 Settings，避免循环依赖）
    for const_name in DEFAULT_FIELD_NAMES:
        field_name = const_name.lower()
        if field_name not in FIELD_VISIBILITY:
            READ_WRITE_FIELDS.add(field_name)


# =============================================================================
# 初始同步（幂等，由 config_loader._create_settings 自动触发）
# =============================================================================

# 所有可写字段（settings.json 白名单）：READ_WRITE ∪ WRITE_ONLY
WRITABLE_FIELDS: set[str] = set()


def sync_webui_editable_fields() -> None:
    """派生并刷新所有可见性相关集合，原地更新以保证跨模块引用有效。

    幂等：可在任意时刻重复调用。config.config_loader._create_settings()
    首次创建 Settings 前自动调用，因此业务代码无需（也不应）显式调用。
    """
    global WRITABLE_FIELDS
    _derive_all_from_visibility()
    WRITABLE_FIELDS.clear()
    WRITABLE_FIELDS.update(READ_WRITE_FIELDS | WRITE_ONLY_FIELDS)


# =============================================================================
# 字段显示标签（由 field_meta 派生 + 自动生成）
#   FIELD_LABELS  — 中文标签覆盖表（来自 FIELD_META 的 label 项）
#   get_field_label — 优先取覆盖表，未覆盖则按字段名自动生成
# =============================================================================


def _snake_to_label(name: str) -> str:
    """将 snake_case 字段名转换为可读的中文/英文混合标签。

    通用缩写（llm/api/ocr/url/rag 等）保留大写，其余单词首字母大写。
    """
    parts = name.replace("_", " ").split()
    acronyms = {"llm", "api", "ocr", "pii", "url", "ids", "rag", "gpu", "ip", "qq", "ui", "spa"}
    result = []
    for p in parts:
        upper = p.upper()
        if upper in acronyms or p.lower() in acronyms:
            result.append(upper)
        else:
            result.append(p.capitalize())
    return " ".join(result)


def get_field_label(field_name: str) -> str:
    """获取配置字段的显示标签：优先取覆盖表，未覆盖则自动生成。"""
    overrides = FIELD_LABELS.get(field_name)
    if overrides:
        return overrides
    return _snake_to_label(field_name)
