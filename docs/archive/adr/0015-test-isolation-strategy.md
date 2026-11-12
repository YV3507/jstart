# ADR-0015: 测试隔离策略

- **Date**: 2026-06-22
- **Last reviewed**: 2026-07-14
- **Status**: Accepted
- **Deciders**: Jstart Team

> **修订（2026-09-15，[ADR-0019](0019-context-paradigm-and-plugin-tree.md)）**：**能力升级**：`ServiceRegistry.isolate()` 由测试专用辅助升级为一等 **isolate realm**（同一键在不同 realm 解析）；测试隔离继续可用，并扩展支持「每会话 realm」。隔离语义与 provider 单源约束共同生效。

## Context

Jstart 大量使用全局可变状态（`ServiceRegistry`、模块级变量、NoneBot 模块缓存等），导致测试面临三个问题：

1. **测试间污染**：一个测试注册了 mock 服务或在模块级注入了 mock，下一个测试的 import 读到的是被污染的状态。
2. **NoneBot 模块 mock 残留**：部分测试文件在模块级 `from unittest.mock import patch` 后注入 MagicMock 到 `sys.modules`，后续测试文件的 import 路径中缓存的引用指向 MagicMock 而非真实类，导致 `isinstance` 等检查失败。
3. **外部依赖不可用**：CI 环境中无真实 LLM、OCR、OneBot 服务，需要在不 mock 的情况下验证请求格式正确。

## Decision

### 一、ServiceRegistry 测试隔离上下文

`ServiceRegistry.isolate()` 上下文管理器：保存当前注册表快照，退出时自动恢复。

```python
# 使用示例
def test_llm_fallback(self):
    with registry.isolate():
        registry.register(Services.LLM, mock_llm)
        result = await service.call(...)
        assert result == mock_response
    # 退出后 registry 自动恢复为隔离前的状态
```

实现原理：在 `__enter__` 时 `dict.copy()` 保存注册表，`__exit__` 时清空并恢复。

### 二、NoneBot 模块 mock 自动清理

`tests/conftest.py` 中的自动 fixture `_clean_nonebot_mocks`：

1. **三步清理策略**：
   - 从 `sys.modules` 中移除所有 nonebot 相关的 `MagicMock` 条目
   - 自动扫描项目模块（`pipeline.`、`commands.`、`core.` 等前缀），驱逐包含 mock 引用的模块
   - 兜底驱逐已知可能缓存了 mock 引用的模块列表

2. **Aggressive 模式开关**：在 xdist（并行测试）下关闭，因为 worker 进程隔离，不存在跨测试 mock 泄漏。

3. **模块清单**：`_FALLBACK_MODULES` 列出所有在模块级有 `from nonebot.adapters.onebot.v11 import Bot` 的文件，兜底驱逐。

### 三、外部契约测试

`tests/contracts/test_external_contracts.py`：`@unittest.skipUnless` 条件跳过，离线验证 Jstart 发送给外部 API 的请求格式符合官方规范。

| 测试 | 验证内容 |
|------|----------|
| `test_chat_completion_request_structure` | 请求含 `model`、`messages`（各含 `role`+`content`）、可选 `temperature`/`max_tokens` 类型 |
| `test_tool_call_request_structure` | `tools` 数组结构：`type: "function"` + `function: {name, description, parameters}` |
| 更多... | Embedding 请求、OCR 请求等 |

这些测试**不 mock 外部依赖**，只验证 Jstart 构造的字典结构，可在完全离线的 CI 环境运行。

### 四、纯函数化业务逻辑

将业务逻辑从框架绑定中解耦，核心模块可直接 import 和测试：

| 模块 | 说明 |
|------|------|
| `commands/actions_base.py` | 从 `commands/actions.py` 提取的纯函数核心逻辑 |
| `commands/meme_admin.py`、`meme_user.py`、`others_admin.py` | 零 NoneBot 依赖的命令处理器 |
| `handlers/collector.py`、`handlers/poke.py` | 零 NoneBot 依赖的消息/通知处理器 |
| `pipeline/steps/*.py` | 各管线步骤为独立纯函数模块 |
| `utils/throttle/throttle.py` | 限流逻辑，通过配置注入解耦 |

### 五、测试基类

测试统一使用 `unittest.IsolatedAsyncioTestCase`（Python 3.10+ 内置），不维护自定义异步基类：

```python
import unittest

class TestSomething(unittest.IsolatedAsyncioTestCase):
    async def test_async_scenario(self):
        ...
```

异步 Mock 统一通过 `unittest.mock.AsyncMock` / `MagicMock` 构造，无需额外辅助函数。

## Consequences

### 正向影响

1. **测试顺序无关**：任何测试可单独运行或任意排序运行。
2. **CI 友好**：所有测试可离线运行，无需外部服务。
3. **模块解耦**：`commands/`、`handlers/`、`pipeline/steps/` 等核心模块已实现零框架依赖，可直接 `import` 测试。
4. **契约保障**：外部契约测试在修改请求格式时立即失败，防止无意识破坏 API 兼容性。

### 负向影响

1. **清理性能开销**：`_clean_nonebot_cache()` 在每次测试前扫描项目模块，对大型测试套件有毫秒级累积开销。
2. **hardcode 模块清单**：`_FALLBACK_MODULES` 需要随新增模块手动更新，否则新模块可能因 mock 残留而表现异常。
3. **契约测试覆盖有限**：当前仅验证请求格式，未验证响应解析逻辑（需要 mock API 响应）。

## Related

- `tests/conftest.py` — 自动 mock 清理和 NoneBot 缓存清理
- `tests/contracts/test_external_contracts.py` — 外部服务契约测试
- `base/service_registry.py` — `isolate()` 上下文管理器
- `commands/actions_base.py` — 纯函数化示例

## Updates

| Date | Change |
|------|--------|
| 2026-06-22 | 初始采纳 |
