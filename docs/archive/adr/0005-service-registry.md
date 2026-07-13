# ADR-0005: ServiceRegistry 服务定位器模式

- **Date**: 2024-10-01
- **Last reviewed**: 2026-07-14
- **Status**: Accepted
- **Deciders**: Jstart Team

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
