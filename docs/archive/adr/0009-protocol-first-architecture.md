# ADR-0009: 协议前置模式（Protocol-First Architecture）

- **Date**: 2026-06-22
- **Status**: Accepted
- **Deciders**: Jstart Team

## Context

Jstart 最初绑定于 NoneBot 2 + OneBot V11 协议，所有消息处理流程直接依赖 NoneBot 的 `Bot` 和 `MessageEvent` 类型。引入微信适配器后，面临两个问题：

1. **测试困难**：核心业务逻辑（命令、管线步骤）依赖 NoneBot 类型，测试时必须模拟整个 NoneBot 运行时。
2. **协议耦合**：新增协议适配器（微信）时无法复用已有的 OneBot 绑定代码，适配器实现者需要理解 NoneBot 细节。

## Decision

采用**协议前置模式**——将核心业务逻辑与协议适配器通过抽象接口解耦。

### 抽象层（`base/` 目录）

定义协议无关的抽象接口：

| 文件 | 职责 |
|------|------|
| `base/events.py` | `MessageEvent`、`NoticeEvent` 数据类（与协议无关） |
| `base/bot_protocol.py` | `BotProtocol` 协议接口（`send_message`、`send_forward`、`send_poke` 等） |
| `base/message.py` | `IncomingMessage`、`OutgoingMessage`（`text`、`image`、`at` 等段类型） |
| `base/interfaces.py` | 核心业务服务接口（`LLMService`、`MemoryService`、`OCRService` 等） |

### 双通路设计

```
                     ┌─ 传统模式 ─────────────────┐
   NoneBot 事件 ───→  event_bindings.py           │
                     │  └→ MessageContext(event, bot)  │
                     │     └→ 12 步管线（依赖 NoneBot） │
                     └────────────────────────────┘

                     ┌─ 协议前置模式 ──────────────┐
   SDK 事件 ───────→  adapter/event.py             │
                     │  └→ base MessageEvent            │
                     │     └→ MessageContext.from_base() │
                     │        └→ 12 步管线（协议无关）    │
                     └────────────────────────────┘
```

- **传统模式**：`MessageContext(event, bot)`，直接使用 NoneBot `Bot` API
- **协议前置模式**：`MessageContext.from_base(event, bot_adapter)`，使用 `BotProtocol` 接口

### 适配器目录结构约定

```
adapters/{protocol}/
├── __init__.py   ← 统一导出
├── bot.py        ← BotProtocol 实现
├── event.py      ← SDK 事件 → base MessageEvent
├── message.py    ← 消息段双向转换
└── heartbeat.py  ← (可选) 保活
```

### 已落地情况

- **微信适配器**（`adapters/wechat/`）：完整实现协议前置模式
- **OneBot 适配器**（`adapters/onebot_v11/`）：`bot.py` 已实现 `BotProtocol` 接口（`send_message`、`send_forward`、`send_poke` 等），但消息入口仍通过传统 NoneBot 装饰器接收（`handlers/message.py`）。目前处于**双轨运行**状态——消息接收走传统模式，消息发送走 `BotProtocol`

## Consequences

### 正向影响

1. **核心管线协议无关**：`MessageContext` 及其 12 步处理管线对消息来源完全透明，新增协议适配器无需修改管线代码。
2. **可测试性提升**：`commands/actions_base.py`、`pipeline/steps/*` 等业务模块为纯函数，可脱离 NoneBot 直接测试。
3. **适配器职责清晰**：适配器只需做协议转换（SDK ↔ base 抽象），无业务逻辑。
4. **渐进迁移**：传统模式和协议前置模式并存，OneBot 适配器可逐步迁移。

### 负向影响

1. **过渡期复杂度**：`MessageContextData` 需同时承载两种模式的字段（`event`/`bot` 与 `base_event`/`bot_adapter`），部分条件分支判断通路来源。
2. **抽象开销**：`BotProtocol` 接口需覆盖所有协议的行为交集，微信（纯文本）和 OneBot（富文本）的能力差异通过返回 `False` 或空结果处理。
3. **上下文丢失**：`BotProtocol` 仅定义消息发送接口，传统模式中通过 `bot.call_api` 实现的 OneBot 特有 API（如群管操作）在协议前置模式下不可用。

### 对于新增适配器的要求

实现 `BotProtocol` 接口的新适配器应注意：

- `send_message()` 的 `OutgoingMessage` 可能包含 `text`、`image`、`at` 等多种段类型，适配器应按目标平台能力尽量支持
- `send_forward()` 的可选支持：可通过返回 `False` 表示不支持，Jstart 会降级为逐条发送
- 适配器应处理自身异常，不应抛给调用方

## Related

- [微信适配器文档](../dev-guide.md#-协议前置模式与微信桥接)
- `base/bot_protocol.py` — BotProtocol 协议接口
- `base/events.py` — 协议无关事件定义
- `base/message.py` — 消息抽象层
- `adapters/wechat/` — 协议前置模式参考实现
- `pipeline/message_context.py` — `from_base()` 工厂方法
