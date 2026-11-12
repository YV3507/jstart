# ADR-0005: ServiceRegistry 服务定位器模式

- **Date**: 2026-04-01
- **Last reviewed**: 2026-07-14
- **Status**: Accepted
- **Deciders**: Jstart Team

> **修订（2026-09-15，[ADR-0019](0019-context-paradigm-and-plugin-tree.md)）**：本 ADR 的「服务定位器」结论**保留**，但注入语义被加强：组件必须**声明依赖**（`inject`）、同一键**只能有一个 provider**（单源约束）、依赖解析以 **provider 身份**参与重算（provider 换人或跨越 ACTIVE 边界 → 依赖者自动 unload/reload）、`isolate` 由测试辅助升级为一等 realm 语义。`Services.xxx()` 降级为 `ctx.get(...)` 的兼容糖，最终由上下文访问取代。

## Context

多个服务之间存在复杂依赖关系。

## Decision

使用 `ServiceRegistry`（服务定位器模式）而非构造函数 DI 注入。

- **惰性加载**：`MessageContext` 在需要时才获取服务，避免初始化循环依赖
- **可替换性**：启动时通过 `registry.register` 切换实现
- **测试性**：可 `registry.register(Services.XXX, mock_service)` 轻松 Mock

## Consequences

- 存在全局可变状态，但通过 `typed_get_or_none`（返回 None 而非报错）降低耦合
- 支持热重载：`/重载服务` 时清空注册表、关闭旧服务、重新初始化
- 类型化访问器（`Services.llm()`、`Services.require_llm()`）提供 IDE 自动补全和静态类型安全
