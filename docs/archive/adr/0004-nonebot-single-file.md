# ADR-0004: NoneBot 绑定限定于单文件

- **Date**: 2026-03-15
- **Last reviewed**: 2026-07-14
- **Status**: Accepted
- **Deciders**: Jstart Team

> **修订（2026-09-15，[ADR-0019](0019-context-paradigm-and-plugin-tree.md)）**：本 ADR 的结论（绑定集中在 `core/event_bindings.py`、业务零框架依赖）**保留**，但绑定操作的定位方式被修订：matcher/装饰器注册与 `RuntimeProtocol` 的生命周期钩子（`on_startup`/`on_shutdown`）**都是对框架环境的写操作**，须经 `ctx.effect` 登记以支持回退；固定生命周期钩子并入事件总线（`service/changed`、`hmr/reload` 等）。


## Context

NoneBot 2 是插件化框架，典型使用方式是多文件注册。

## Decision

所有 NoneBot **绑定操作（装饰器/matcher 创建）**集中在 `core/event_bindings.py`。

- **测试便利**：handler 和 command 是纯函数，无 NoneBot 依赖即可测试
- **移植性**：若更换框架，只需替换一个绑定文件

## Consequences

- `event_bindings.py` 相对集中，通过 `__import__` 动态导入 handler 模块
- Handler 和 Command 模块保持为零 NoneBot 依赖的纯函数，可在无 NoneBot 环境的测试中直接 import 调用
- 协议适配层（adapters/）与业务逻辑完全解耦，新的协议适配无需修改业务代码
- 框架运行时封装到 `core/runtime.py`（`NoneBotRuntime`），`core/application.py` 不直接依赖 NoneBot，委托给 runtime 管理初始化/事件循环/生命周期钩子
- 协议适配器通过 `adapters.ProtocolAdapter` 接口 + `set_adapter()/get_adapter()` 工厂注入，核心入口不再硬编码 OneBot 类型
- WebUI 通过 `webui/__init__.py` 注入运行时上下文（ASGI app、bot provider），不再直接调用 `get_driver()/get_bot()`
- 微信桥接生命周期解耦：`setup_wechat_bridge()` 返回启动协程列表，由 Application 注册到 runtime，不直接操作 driver

### 例外

以下位置因框架机制限制无法完全协议无关，是公认的例外：

1. **消息入口**（`handlers/message.py`）：使用 NoneBot `on_message` 装饰器接管所有非命令消息。转换后的 `MessageContext` 管线完全协议无关。注：此处的 OneBot 适配器获取已通过 `adapters.get_adapter()` 解耦，不再硬编码 `OneBotBotAdapter`。
2. **适配器层**（`adapters/onebot_v11/` 下的 `message.py`、`event.py`、`bot.py`）：天然需要 OneBot SDK 类型做协议双向转换，这是粘合代码的本质职责，不含业务逻辑。
3. **工具层**（`utils/infra/decorators.py`）：命令处理器的装饰器需接收 NoneBot 事件类型以提供类型安全保障。若后续找到协议无关的替代方案可重构，当前作为已知例外接受。
4. **运行时封装**（`core/runtime.py`）和 **命令异常信号**（`commands/napcat_admin.py`）：`NoneBotRuntime` 实现了 `base/runtime.py` 的 `RuntimeProtocol`，将 nonebot 依赖隔离在实现内部；`FinishedException` 是 NoneBot 命令结束的必要信号。这是框架集成层的本质职责，不含业务逻辑。

上述各处仅承担各自薄层职责，核心业务层（管线、服务、命令、handler、工具模块的业务逻辑）保持零 NoneBot 依赖。详见 ADR-0009。

## Updates

| Date | Change |
|------|--------|
| 2024-09-15 | 初始采纳 |
| 2026-07-28 | 修订 Decision 声明（绑定操作限定于单文件），补充例外第 4 项；运行时封装已提取 RuntimeProtocol 接口；工具注册数 8→9 |
| 2026-08-10 | RuntimeProtocol 补齐 `on_shutdown` 钩子（与 on_startup 对称，init 前暂存 / init 时注册到 driver.on_shutdown） |
