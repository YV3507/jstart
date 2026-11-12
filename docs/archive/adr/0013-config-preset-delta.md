# ADR-0013: 配置预设 Delta 架构

- **Date**: 2026-06-22
- **Last reviewed**: 2026-07-14
- **Status**: Accepted
- **Deciders**: Jstart Team

> **修订（2026-09-15，[ADR-0019](0019-context-paradigm-and-plugin-tree.md)）**：**作用对象扩展**：预设的 Delta 语义不变，但施加对象从「配置字段」扩展为**组件树**（条目的 `config` 与 `disabled`）；51 个 `ENABLE_*` 字段在迁移期是树的投影，迁移完成后预设直接作用于树。

## Context

Jstart 提供了 5 个配置预设（minimal、balanced、full、performance、debug），用于不同部署场景的快速配置。早期实现中每个预设文件都定义了一份完整的 `suggested_overrides` 字典，导致：

1. **大量重复**：所有预设都重复了 `ENABLE_LONG_TERM_MEMORY`、`ENABLE_WEB_SEARCH` 等开关。
2. **不一致**：新增一个配置项时需要在所有预设文件中同步修改，遗漏导致预设间的行为差异不可见。
3. **基底变更困难**：调整某功能在 minimal 中的默认值，需要逐个检查其他预设是否需要覆盖。

## Decision

采用 **Delta（差异）架构**：

```python
# config/presets/__init__.py 中自动合并
_BASE_PRESET = minimal.PRESET          # minimal 作为基底
balanced = _merge_preset(balanced_def)  # balanced = 基底 + 差异
full     = _merge_preset(full_def)      # full     = 基底 + 差异
```

### 规则

1. **minimal 是唯一完整预设**：包含所有配置项的完整值。
2. **其他预设仅存差异**：只定义与 minimal 不同的项。
3. **运行时自动合并**：`__init__.py` 在构建 `CONFIG_PRESETS` 字典时，将 minimal 基底作为默认值，逐项应用各预设的差异覆盖。

### 示例

```python
# config/presets/balanced.py
PRESET = {
    "description": "均衡模式 — ...",
    "suggested_overrides": {
        "ENABLE_INPUT_AUDIT": True,        # minimal 中为 False
        "ENABLE_ADAPTIVE_ROUTING": True,   # minimal 中为 False
        "ENABLE_LONG_TERM_MEMORY": True,   # minimal 中为 False
        "RAG_MULTI_RECALL_TOPK_LIST": [5, 8, 15],
        # 没有出现的项（如 ENABLE_AGENT）继承 minimal 的值
    },
}
```

### 新增预设的步骤

1. 创建 `config/presets/new_preset.py`，只写与 minimal 的差异
2. 在 `config/presets/__init__.py` 中 import 并加入 `CONFIG_PRESETS`

## Consequences

### 正向影响

1. **消除重复**：每个预设平均节省 60%+ 的配置声明。
2. **修改安全**：修改 minimal 基底后，预设自动继承变化（除非显式覆盖）。
3. **新增低成本**：新增预设只需关注与 minimal 的差异项，无需通读所有配置。
4. **差异可视化**：阅读预设文件时，看到的每行都是"故意不同"的决策，而非模板化声明。

### 负向影响

1. **间接依赖**：理解一个预设的最终效果需要知道 minimal 的基线值，不能只看单个文件。
2. **合并复杂度**：`_merge_preset()` 仅做浅合并，嵌套结构（暂不存在）需要额外处理。
3. **覆盖语义**：无法在预设中"取消" minimal 中的一个值（设置为 None 或空列表），因为空值会被合并逻辑覆盖。

## Related

- `config/presets/__init__.py` — Delta 合并实现 + 预设自动应用
- `config/presets/minimal.py` — 唯一完整基底
- `config/presets/balanced.py`、`full.py` — 差异预设（2026-08-12 起 `performance.py`、`debug.py` 已随预设精简移除）

## Updates

| Date | Change |
|------|--------|
| 2026-06-22 | 初始采纳 |
| 2026-08-12 | 预设精简为三类（minimal/balanced/full），移除 performance/debug；预设由"仅供参考"改为启动时自动应用（`config/__init__.py` 末尾，作为最低优先级默认值层，默认 full）；优先级链更新为 环境变量 > .env > settings.json > 预设 > 字段默认值 |
