# ADR-0018: 配置字段元数据内聚（FIELD_META co-location）

- **Date**: 2026-08-12
- **Last reviewed**: 2026-08-12
- **Status**: Accepted
- **Deciders**: Jstart Team

> **修订（2026-09-15，[ADR-0019](0019-context-paradigm-and-plugin-tree.md)）**：**范围修订**：`FIELD_META` 机制**保留**（字段的可见性/标签/分区归属仍就地声明），并复用于「组件树条目配置」的元数据；51 个 `ENABLE_*` 字段迁移为新树的**投影**，迁移完成后字段本身删除、元数据键名随之调整。

## Context

配置字段的元数据（可见性分类、中文标签、重启需求、数字列表、WebUI 分区归属）分散在多个文件中：

- 字段默认值定义在 `config/fields/*.py`；
- 可见性分类硬编码在 `config/constants.py` 的 `FIELD_VISIBILITY` 字典；
- 中文标签覆盖表硬编码在 `config/field_labels.py` 的 `_FIELD_LABEL_OVERRIDES`；
- WebUI 分区归属硬编码在 `config/config_sections.py` 各卡片的 `fields` 列表；
- 重启需求硬编码在 `config/constants.py` 的 `RESTART_REQUIRED_FIELDS` 集合。

新增一个配置项需要同时修改 4 个文件，且需人工记忆字段的可见性/标签/分区归属，容易出现：

1. **遗漏**：新增字段未登记可见性 → WebUI 错误暴露 API Key 类敏感字段。
2. **不一致**：同一字段的多处元数据相互矛盾（如 label 与 visibility 分属不同文件）。
3. **高认知成本**：新增配置项要理解 4 处分散的元数据位置。

## Decision

采用 **元数据内聚（co-location）** 架构：

1. **就地声明**：每个 `config/fields/*.py` 模块底部定义 `FIELD_META` 字典（键为字段小写名，值为元数据），字段的可见性/标签/重启需求/数字列表/分区归属与默认值定义在同一文件：

```python
FIELD_META = {
    "llm_api_key": {"visibility": "write_only", "label": "LLM API 密钥",
                    "section": "llm/connection"},
    "host": {"visibility": "read_only", "restart_required": True,
             "section": "basic/service"},
}
```

2. **聚合器**：新增 `config/field_meta.py`，导入时汇总 12 个模块的 `FIELD_META`（按模块字母序合并，保证确定性），派生视图：

   - `FIELD_VISIBILITY`（可见性非默认字段）
   - `RESTART_REQUIRED_FIELDS` / `NUMERIC_LIST_FIELDS`
   - `FIELD_LABELS`（中文标签覆盖表）
   - `FIELD_SECTIONS`（字段 → 卡片路径，支持一对多）

3. **派生层**：`config/constants.py`、`config/config_sections.py` 改为薄派生层，删除全部硬编码元数据表；`field_labels.py` 于 2026-08-12 合并入 `constants.py` 后删除。

4. **对外契约不变**：`config.constants`、`config.config_sections` 对外导出的符号与语义（`FIELD_VISIBILITY` 分类、`RESTART_REQUIRED_FIELDS` 集合、`get_field_label` 结果、`CONFIG_SECTIONS` 结构）保持与重构前等价，`webui/api/config.py` 等外部消费方无需改动业务逻辑。

### 元数据键

| 键 | 默认值 | 说明 |
|----|--------|------|
| `visibility` | `"read_write"` | 可见性分类 |
| `label` | 自动生成 | 中文标签覆盖（`_snake_to_label` 兜底） |
| `restart_required` | `False` | 需重启生效 |
| `numeric_list` | `False` | 数字列表字段（Any 注解无法自动派生） |
| `section` | 无 | WebUI 卡片路径，`"section/card"`，支持 `list` 表达一对多归属 |

### 新增配置项步骤

1. 在 `config/fields/xxx.py` 定义 UPPER_CASE 常量；
2. 在该文件 `FIELD_META` 补一条记录（只需登记非默认元数据）；
3. 完成 —— constants / config_sections 派生层自动更新。

## Consequences

### 正向影响

1. **单一真实来源**：字段的所有元数据与默认值同处一文件，消除多文件不同步。
2. **新增成本 O(1)**：新增配置项只改 1 个文件，且元数据随字段可见。
3. **派生一致性**：一致性测试（`tests/config/test_field_meta_consistency.py`）断言派生视图与元数据双向一致、卡片路径有效、字段名存在于 Settings。

### 负向影响

1. **派生层不可直读**：`constants.py` / `config_sections.py` 中的视图内容需通过 `config.field_meta` 间接理解（已通过模块 docstring 说明）。
2. **跨模块卡片字段顺序变化**：卡片内字段顺序由模块字母序聚合决定，与历史手工顺序可能不同（属预期行为，已在 `config_sections.py` docstring 声明）。
3. **`_SettingsMeta` 需跳过元数据名称**：`FIELD_META` 加入 `_SKIP_NAMES`，防止被元类误映射为配置字段。

## Related

- `config/field_meta.py` — 聚合器与派生视图
- `config/fields/*.py`（12 个）— 字段定义 + `FIELD_META` 就地声明
- `config/field_registry.py` — 可见性/标签/类型转换派生层（原 `constants.py`）
- `config/config_sections.py` — WebUI 分节骨架 + 字段归属自动填充
- `tests/config/test_field_meta_consistency.py` — 一致性契约测试
- `config/__init__.py` — star-import 字段 + `FIELD_META` 聚合绑定

## Updates

| Date | Change |
|------|--------|
| 2026-08-12 | 初始采纳：FIELD_META 内聚 + 派生视图；`field_labels.py` 并入 `constants.py` 并删除 |
| 2026-08-13 | 正名：`config/constants.py` 更名为 `config/field_registry.py`（派生层职责如实命名），对外符号与语义不变，由 `field_registry` 重新导出；同时移除命令式 `sync_webui_editable_fields()`（改为 `_create_settings()` 幂等自动派生）、`_SettingsMeta` 改为基于 `DEFAULT_FIELD_NAMES` 显式收集、默认值统一 `default_factory` 单源 |
