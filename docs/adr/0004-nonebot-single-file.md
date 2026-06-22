# ADR-0004: NoneBot 绑定限定于单文件

- **Date**: 2024-09-15
- **Status**: Accepted
- **Deciders**: Jstart Team

## Context

NoneBot 2 是插件化框架，典型使用方式是多文件注册。

## Decision

所有 NoneBot 绑定集中在 `core/event_bindings.py`。

- **测试便利**：handler 和 command 是纯函数，无 NoneBot 依赖即可测试
- **移植性**：若更换框架，只需替换一个绑定文件

## Consequences

- `event_bindings.py` 相对集中，通过 `__import__` 动态导入 handler 模块
- Handler 和 Command 模块保持为零 NoneBot 依赖的纯函数，可在无 NoneBot 环境的测试中直接 import 调用
- 协议适配层（adapters/）与业务逻辑完全解耦，新的协议适配无需修改业务代码
