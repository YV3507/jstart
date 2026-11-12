# ADR-0007: 12 步消息管线

- **Date**: 2026-04-15
- **Last reviewed**: 2026-06-24
- **Status**: Accepted（编排部分已由 ADR-0019 取代）
- **Deciders**: Jstart Team

> **修订（2026-09-15，[ADR-0019](0019-context-paradigm-and-plugin-tree.md)）**：**步骤编排部分被取代**：12 步的语义与职责划分**保留**，但「按固定顺序硬编码调用」改为**组件树 + 事件总线**驱动——步骤各自成为树中的条目，插入/移除由依赖与事件决定，不再由单一函数写死顺序。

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

- **2025-06**：新增 `is_context_safe()`（多轮渐进式攻击检测）。该函数**并非 `MessageContext` 的方法**，而是由 `handlers/message.py` 在步骤 8 处以 `asyncio.create_task` 创建，与 `route()` 并行执行。`route()` 返回后 await 其结果——因此它在概念上属于**管线级联并行任务**而非独立步骤。详见 `pipeline/security.py`。

> **设计澄清**：管线"12 步"的计数仅包括 `MessageContext` 的线性编排方法。`is_context_safe()` 是 handler 层为优化延迟引入的并行任务，不属于步骤计数。这一区分在引入新的并行任务时（如 Mermaid 渲染卸载）可复用相同的模式：handler 层 `create_task` → 管线步骤异步等待结果。
