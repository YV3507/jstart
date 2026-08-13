"""
Jstart 全局默认配置文件
所有运行参数均在此定义，可通过同级 `.env` 文件或 WebUI 进行覆盖。

模块结构（配置分组按业务域组织，与 WebUI CONFIG_SECTIONS 对齐）：
  config/fields/*.py（12 个业务域模块）
      配置默认值常量 + 底部 FIELD_META 元数据（见 config/field_meta.py）。
      字段的分组与清单以各模块 FIELD_META 的 section 项为唯一来源，
      并经 config/config_sections.py 的 CONFIG_SECTIONS 呈现于 WebUI，
      不再在此处手工维护字段列表。
  config/presets/            — 配置预设（最低优先级默认值层）
  config/field_meta.py       — FIELD_META 聚合器与派生视图
  config/field_registry.py   — 可见性/可写字段/标签派生层
  config/config_sections.py  — WebUI 分节与卡片元数据
  config/config_loader.py    — Settings 元类与加载/校验/热重载
"""

from config.fields.access import *
from config.fields.agent import *
from config.fields.core import *
from config.fields.interaction import *
from config.fields.llm import *
from config.fields.memory import *
from config.fields.message import *
from config.fields.ratelimit import *
from config.fields.security import *
from config.fields.vision import *
from config.fields.webui import *
from config.fields.wechat import *
from config.presets import CONFIG_PRESETS  # noqa: F401 — 配置预设，供 WebUI 和测试使用

# =============================================================================
# CONFIG_PRESET 预设应用（最低优先级默认值层）
# -----------------------------------------------------------------------------
# 优先级链：系统环境变量 > .env > settings.json > CONFIG_PRESET 预设 > 字段默认值
# 预设仅覆盖 config/fields/*.py 中的默认值常量（位于最低优先级），
# 不会覆盖 .env / settings.json / 系统环境变量中已显式设置的值。
#
# 默认预设为 full（满配置运行）：专门的性能优化（RTK 过滤、缓存预热、水位管理、
# 自动压缩等）使 full 功能集在 2C2G 服务器即约 65% 内存（文件记忆后端，未开 ChromaDB）。
# 更低配可设 CONFIG_PRESET=balanced（阉割联网搜索/图像描述/知识库/重排序），
# 仅验证核心对话可设 CONFIG_PRESET=minimal。
# =============================================================================

import os as _os

_CURRENT_PRESET = _os.environ.get("CONFIG_PRESET", "full").strip().lower()
_ACTIVE_PRESET = CONFIG_PRESETS.get(_CURRENT_PRESET)
if _ACTIVE_PRESET is not None:
    for _key, _value in _ACTIVE_PRESET.get("suggested_overrides", {}).items():
        if _key in globals():
            globals()[_key] = _value

# =============================================================================
# 聚合字段元数据（FIELD_META）
# -----------------------------------------------------------------------------
# 汇总各 config/fields/*.py 模块的 FIELD_META（见 config/field_meta.py），
# 覆盖上面 star-import 带入的各模块同名属性，使 config.FIELD_META 为全量
# 元数据；constants / config_sections 均由此派生。
# 元类会跳过该名称，不会映射为配置字段。
# =============================================================================
from config import field_meta as _field_meta

FIELD_META = _field_meta.FIELD_META  # noqa: F811 — 覆盖 star-import 带入的属性

