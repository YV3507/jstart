# ADR-0007: 12 步消息管线

- **Date**: 2025-02-01
- **Last reviewed**: 2026-06-24
- **Status**: Accepted
- **Deciders**: Jstart Team

## Context

消息处理涉及多个步骤（权限、OCR、审核、路由、回复等），需要通过清晰的编排模式管理。

## Decision

12 个独立步骤通过 `MessageContext` 编排。

- **单一职责**：每步只做一件事，便于测试和替换
- **可编排**：可在中间插入新步骤
- **错误隔离**：各步骤捕获自身异常，不阻断整个管线
- **透明可见**：`final_text`、`captions` 等中间结果可审计

## Consequences

- 每个步骤是可独立测试的纯编排单元
- 管线支持事务性回滚，保证资源不会泄漏（详见 architecture.md §2.3.1）
- 新增处理步骤只需在 MessageContext 中增加方法并按序调用，无需改动其他步骤

## Evolution

- **2025-06**：新增 `is_context_safe()`（多轮渐进式攻击检测）作为步骤 8 的并行子任务，非独立顺序步骤。在 `handlers/message.py` 中通过 `asyncio.create_task` 与 `route()` 同步启动，`route()` 返回后 await 结果。详见 `pipeline/security.py`。
