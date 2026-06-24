# ADR-0006: ConfigView 模式

- **Date**: 2025-01-15
- **Last reviewed**: 2026-06-24
- **Status**: Accepted
- **Deciders**: Jstart Team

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
