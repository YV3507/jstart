# config/presets/__init__.py
"""
配置预设集 — 场景化推荐配置模板（Delta 架构）

每个预设文件导出 PRESET dict，只包含**相对于最小化预设的差异项**。
__init__.py 在构建 CONFIG_PRESETS 时自动将最小化预设的 overrides 作为基底，
与各预设的差异项合并，生成完整的 suggested_overrides。

这样设计的好处：
  - 消除预设间的重复覆盖
  - 新增预设只需关注与 minimal 的差异
  - 修改 minimal 基底后，其他预设自动继承变化

用法：
  from config.presets import CONFIG_PRESETS
  preset = CONFIG_PRESETS["balanced"]
  # preset["suggested_overrides"] 已包含 minimal 基底 + balanced 差异

在 .env 中设置 CONFIG_PRESET=balanced 可在启动时输出预设信息。
"""

from . import minimal as _minimal
from . import balanced as _balanced
from . import full as _full
from . import performance as _performance
from . import debug as _debug

# 最小化预设作为基底
_BASE_PRESET = _minimal.PRESET
_BASE_OVERRIDES = _BASE_PRESET.get("suggested_overrides", {})


def _merge_preset(preset: dict) -> dict:
    """合并最小化基底 + 预设差异，生成完整的 suggested_overrides。"""
    merged_overrides = dict(_BASE_OVERRIDES)
    merged_overrides.update(preset.get("suggested_overrides", {}))
    result = dict(preset)
    result["suggested_overrides"] = merged_overrides
    return result


CONFIG_PRESETS = {
    "minimal": _BASE_PRESET,
    "balanced": _merge_preset(_balanced.PRESET),
    "full": _merge_preset(_full.PRESET),
    "performance": _merge_preset(_performance.PRESET),
    "debug": _merge_preset(_debug.PRESET),
}


__all__ = ["CONFIG_PRESETS"]
