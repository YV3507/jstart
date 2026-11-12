# ADR-0006: ConfigView 模式

- **Date**: 2026-04-15
- **Last reviewed**: 2026-06-24
- **Status**: Accepted
- **Deciders**: Jstart Team

> **修订（2026-09-15，[ADR-0019](0019-context-paradigm-and-plugin-tree.md)）**：**适用面收窄（仅开关部分）**：组件存在性与组件内配置**不再经 ConfigView 读取**——53 个 `ENABLE_*` 开关收敛为组件树条目的 `disabled` / `config`；对约 240+ 个非开关字段，ConfigView 的「按域分组 + `from_global()` 惰性读取 + 热重载透明」三条结论**继续成立**，`Configurable` 混入用法不变。


## Context

120+ 配置项（截至 2026-06 已扩展至约 240+ 字段），需要热重载支持。

## Decision

按业务域分组的多个 ConfigView（`_FIELD_NAMES` 风格） + 统一 `from_global()` 惰性读取。

- **按域分组**：高内聚，每个业务模块只声明自己需要的字段
- **惰性计算**：首次访问时从 Settings 单例读取
- **热重载透明**：配置更新 → Settings 更新 → ConfigView 自动获取最新值
- **类型安全**：Pydantic 校验 + `_FIELD_NAMES` 声明式字段清单
- **零样板代码**：无需手写 `@dataclass` 装饰器，纯 Python 类 + `_FIELD_NAMES` 列表即可

## Consequences

- 仅 `EntryConfig` 在启动时一次性读取（`HOST`、`PORT`、`LOG_LEVEL` 等需重启生效），其余均通过 `_get_cfg()` 动态读取
- 5 个核心服务类通过 `Configurable` 混入类获得统一 `_get_cfg()` 并支持测试注入
- 新增 ConfigView 时仅需声明字段列表，无需编写任何映射代码
