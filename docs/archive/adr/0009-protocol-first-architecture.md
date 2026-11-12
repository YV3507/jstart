# ADR-0009: 协议前置模式（Protocol-First Architecture）

- **Date**: 2026-06-22
- **Last reviewed**: 2026-07-14
- **Status**: Accepted
- **Deciders**: Jstart Team

> **修订（2026-09-15，[ADR-0019](0019-context-paradigm-and-plugin-tree.md)）**：本 ADR 的「协议前置、业务与适配器经抽象接口解耦」结论**保留**，但**适配器的注册方式**被修订：适配器将成为声明 `inject`/`provide` 的组件，经 `ctx.provide()` + effect 注册，`set_adapter()` 一类全局注入方式随之调整；新增适配器的要求（`0009:106-112`）需补「注册必须可回退」一条。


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

### 统一通路设计

```
                     ┌─ 协议前置入口 ──────────────┐
   NoneBot 事件 ───→  handlers/message.py          │
   (装饰器)          │  └→ _adapter = get_adapter()      │
                     │     ├→ _adapter.convert_message_event() │
                     │     ├→ _adapter.create_bot_adapter()  │
                     │     └→ MessageContext.from_base() │
                     │        └→ 12 步管线（协议无关）    │
                     └────────────────────────────┘

                     ┌─ 协议前置入口 ──────────────┐
   命令/通知事件 ──→  core/event_bindings.py       │
   (装饰器)          │  └→ message_event_from_onebot()  │
                     │     └→ OneBotBotAdapter(bot)     │
                     │        └→ handler(base_event, adapter, send_func, finish_func) │
                     └────────────────────────────┘

                     ┌─ 协议前置入口 ──────────────┐
   SDK 事件 ───────→  adapter/event.py             │
                     │  └→ base.MessageEvent            │
                     │     └→ MessageContext.from_base() │
                     │        └→ 12 步管线（协议无关）    │
                     └────────────────────────────┘
```

**所有事件入口统一使用 `MessageContext.from_base(event, bot_adapter)` + `BotProtocol` 接口。**
消息入口 handler 通过 `adapters.get_adapter()` 获取当前协议适配器，调用 `convert_message_event()` 和 `create_bot_adapter()` 完成协议无关化转换。
NoneBot 装饰器仅保留在入口层做事件接收，handler 内部立即桥接为协议前置模式。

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

- **微信适配器**（`adapters/wechat/`）：完整实现协议前置模式，消息接收和发送均走 `BotProtocol`
- **OneBot 适配器**（`adapters/onebot_v11/`）：完整实现协议前置模式
  - 消息发送：统一使用 `_ProtocolSendStrategy`（`pipeline/message_sender.py`），`_LegacySendStrategy` 已移除
  - 命令/通知处理器：通过 `core/event_bindings.py` 注册，handler 签名统一为 `(base_event, adapter, send_func, finish_func)`，业务逻辑不依赖 NoneBot
  - 消息入口：`handlers/message.py` 使用 `on_message` 装饰器接收事件，但 handler 内**立即**将 NoneBot 事件转换为 `base.MessageEvent` + `BotProtocol`，核心管线完全协议无关
  - 引用/转发消息解析：`pipeline/parser.py` 仍依赖 OneBot 特有 API（`bot.get_msg`/`get_forward_msg`）——这是平台能力差异的有意取舍

> **OneBot 适配器的 NoneBot 耦合已压缩到最小**：① 入口层装饰器（不可避免） ② 引用/转发解析（平台特有 API）。核心管线（12 步）、消息发送、权限检查均已协议无关。

### 已知的协议特化命令例外

`commands/napcat_admin.py` 提供了三个依赖 NapCat 私有 API 的管理命令（`/贴表情`、`/签到`、`/在线状态`），使用 `is_api_error()` 在标准 OneBot / 微信桥接下降级为友好提示。

这打破了"commands/ 下所有命令都完全协议无关"的理想化假设。当前处理方式（通过 `is_api_error()` 降级 + 清晰的文件级 docstring 声明）被视作可接受的架构折中——平台特有能力暴露为命令时，允许有限的特化代码，但需满足：
1. handler 签名仍为 `(base_event, adapter, send_func, finish_func)` 标准格式
2. 使用 `is_api_error()` 检测并在不支持时给出友好提示而非静默失败
3. 在文件 docstring 中明确声明协议特殊性

## Consequences

### 正向影响

1. **核心管线协议无关**：`MessageContext` 及其 12 步处理管线对消息来源完全透明，新增协议适配器无需修改管线代码。
2. **可测试性提升**：`commands/actions_base.py`、`pipeline/steps/*`、`handlers/poke.py`、`handlers/collector.py` 等业务模块为纯函数，可脱离 NoneBot 直接测试。
3. **适配器职责清晰**：适配器只需做协议转换（SDK ↔ base 抽象），无业务逻辑。
4. **迁移完成**：传统模式通路已移除，`MessageContext` 仅保留 `from_base()` 工厂方法，`MessageSender` 统一使用 `_ProtocolSendStrategy`。

### 负向影响

1. **抽象开销**：`BotProtocol` 接口需覆盖所有协议的行为交集，微信（纯文本）和 OneBot（富文本）的能力差异通过返回 `False` 或空结果处理。
2. **上下文丢失**：`BotProtocol` 仅定义消息发送和有限查询接口，OneBot 特有 API（如 `get_msg`/`get_forward_msg` 用于引用解析，平台特有群管操作）在协议前置模式下需通过 `original_bot` 回退或 `call_api` 泛化调用。

### 对于新增适配器的要求

实现 `BotProtocol` 接口的新适配器应注意：

- `send_message()` 的 `OutgoingMessage` 可能包含 `text`、`image`、`at` 等多种段类型，适配器应按目标平台能力尽量支持
- `send_forward()` 的可选支持：可通过返回 `False` 表示不支持，Jstart 会降级为逐条发送
- 适配器应处理自身异常，不应抛给调用方

## Related

- [微信适配器文档](../../dev-guide.md#五添加新协议适配器)
- `base/bot_protocol.py` — BotProtocol 协议接口
- `base/events.py` — 协议无关事件定义
- `base/message.py` — 消息抽象层
- `adapters/wechat/` — 协议前置模式参考实现
- `pipeline/message_context.py` — `from_base()` 工厂方法

## Updates

| Date | Change |
|------|--------|
| 2026-06-22 | 初始采纳 |
| 2026-07-14 | 精简负向影响：过渡期复杂度条目已消除，移除该条目 |
| 2026-07-28 | 更新消息入口流程图：使用通用 `get_adapter().convert_message_event()` 替代硬编码 `message_event_from_onebot()` |
