# ADR-0016: LLM 交互架构

- **Date**: 2026-07-14
- **Last reviewed**: 2026-07-28（§一工具计数更新）
- **Status**: Accepted
- **Deciders**: Jstart Team

> **修订（2026-09-15，[ADR-0019](0019-context-paradigm-and-plugin-tree.md)）**：**钩子面与缓存约束更新**：5 个固定钩子改为**事件总线**（`llm/before`、`llm/after`、`tool/before`、`tool/after`、`output/before` 等，支持 `priority`/`prepend`/可否决的 `waterfall`）；新增硬约束：任何触碰 **messages 前缀或工具表**的变更（配置活更新、插件贡献工具）**只在会话边界生效**，以免击穿前缀缓存。

## Context

Jstart 的核心能力围绕大语言模型（LLM）构建，但 LLM 相关的架构决策长期分散在多个 ADR 和文档中：

| 决策 | 当前记录位置 |
|------|-------------|
| MockLLMService 降级策略 | ADR-0010（应用生命周期） |
| Effort 级别路由决策树 | architecture.md §A.2 |
| Agent 模式 vs 普通对话模式 | architecture.md §2.3 / reply_generation.py |
| LLM 调用重试与熔断 | ADR-0011（韧性工程） |
| 自适应路由分类器 | architecture.md §2.3 / routing.py |
| Agent 并发安全提交 | ADR-0012（Agent 并发安全） |
| 工具输出 RTK 裁剪 | ADR-0014（RTK 实时冗余裁剪） |

缺少一条统一的 ADR 记录 LLM 交互的**整体架构**——各类交互模式如何选择、如何组合、失败时如何降级。

## Decision

### 一、双模式回复生成

`generate_reply()` 支持两种回复生成模式。模式选择由 handler 层在调用 `generate_reply()` 前决定，**不由路由复杂度**决定：

```python
# handlers/message.py — 模式选择逻辑
use_agent = cfg.enable_agent and cfg.enable_agent_routing
```

- `enable_agent`：全局 Agent 能力开关
- `enable_agent_routing`：允许路由后使用 Agent 模式的开关（子开关）
- **复杂度对 use_agent 无影响**——即使 complexity=0（简单聊天），若配置允许，也会走 Agent 模式

#### 普通对话模式（use_agent=False）

- **行为**：直接调用 `LLMService.call(messages, model)`，无工具调用能力
- **模型选择**：由 effort 级别驱动——
  - `effort="high"`：使用 `deepseek_reasoner_model`（推理模型，适用于复杂问题）
  - `effort="low"/"medium"`：使用 `llm_model`（默认对话模型）
- **记忆注入**：根据 effort 级别通过 `retrieve_memories()` 决定检索深度（详见 ADR-0001/0003）
- **并发安全**：回复直接写入全局短期上下文，不涉及 Agent 历史
- **错误处理**：
  - `RateLimitExceeded` → 向上抛给 handler 层，触发管线回滚 + 限流提示
  - `OpenAIError` → 在 `_direct_reply()` 内部捕获，返回 fallback 文本"AI服务暂时不可用"，**不回滚管线**
  - 其他异常 → 向上抛给 handler 异常处理分支

#### Agent 模式（use_agent=True）

- **行为**：启用 `AgentService.run()` → `_run_loop()`，循环调用工具直到 LLM 生成最终回复
- **工具注册**：`_tool_registry` 中注册了 **8 个内置工具**（通过 `ToolRegistry` 管理），另有 `AdjustEffortTool` 在 `_run_loop()` 中动态注入。工具启用按 `ToolConfig` 的 `enable_*` 配置逐工具过滤（注：`GetGroupMsgHistoryTool` 和 `GetFriendMsgHistoryTool` 无独立配置开关，默认始终启用）
- **模型选择**：每个 effort 级别**可独立配置模型**（通过 `effort_utils.get_effort_config()` 读取 `effort_low_model` / `effort_medium_model` / `effort_high_model`），而非统一使用主对话模型
- **中间状态保护**（详见 ADR-0012）：
  1. Agent 循环仅操作本地历史副本，不写入全局上下文
  2. `send_reply()` 成功后由 handler 调用 `commit_agent_history()`（per-conversation 锁保护）
  3. 发送失败 → 历史不提交，全局上下文无脏数据
- **水位检测**：yellow 水位回收旧工具调用对，red 水位执行上下文压缩
- **RTK 裁剪**（详见 ADR-0014）：`BaseTool.output_filter()` 在工具结果送入 LLM 前自动执行
- **错误处理**：`RateLimitExceeded` 和 `OpenAIError` 均在 `_run_loop()` 内部捕获并返回 fallback 文本，不向上抛

### 二、Hijack 路径（占位文本绕过 LLM）

路由前设置了一条**零 LLM 开销的快速路径**（heuristic injection detection）：

```
用户消息中不包含有意义文本（仅图片、表情、引用）
  → 仅在本地用正则检测注入模式（_heuristic_injection_check()）
  → 若检测到注入 → 拦截并触发自动黑名单计数器
  → 若安全：
       ├─ 标记 complexity=0, effort="low"
       └─ 串行执行 is_context_safe() 安全扫描（如配置启用）
            └─ 扫描不通过 → 拦截
```

设计权衡：
- **正面**：大量纯图片/表情消息不消耗 LLM 路由调用的 token
- **反面**：基于正则的启发式检测无法覆盖所有注入模式，可能漏检
- **额外延迟**：占位文本路径下 `is_context_safe()` 是串行的（非并行），因为路由已跳过

### 三、自适应路由分类器

路由步骤（`pipeline/steps/routing.py`）调用 LLM 专用的轻量分类 prompt 对用户消息做三元组判定：

| 输出 | 类型 | 含义 |
|------|------|------|
| `complexity` | int (0-3) | 0=简单聊天，1=中等问题，2=复杂问题，3=注入攻击 |
| `effort` | str | 由 complexity 初始映射：{0: "low", 1: "medium", 2: "high"} |
| `is_injection` | bool | 是否检测到提示注入攻击 |

路由决策树（仅决定 effort 和注入拦截，**不决定是否使用 Agent**）：

```
复杂度 0 (简单聊天)      → effort=low
复杂度 1 (中等问题)      → effort=medium
复杂度 2 (复杂问题)      → effort=high
复杂度 3 (注入检测)      → 直接拒绝，触发自动黑名单计数器
```

> use_agent 由 handler 层配置开关独立决定（见 §一），路由结果仅提供 effort 和注入检测信息。

路由异常时的默认回退：`return 0, "low", False`（视为简单安全消息）。

### 四、服务降级策略

LLM 服务在启动时和运行时有不同的降级策略：

#### 启动时降级（Application.run()）

参见 ADR-0010。LLM 是唯一被标记为"核心"的服务——初始化失败时注册 `MockLLMService` 替身而非阻断启动：

```python
class MockLLMService:
    async def call(self, ...) -> str:
        return "AI服务暂时不可用，请稍后再试"

    async def call_with_tools(self, ...):
        # 返回无工具调用的 mock 消息
        ...

    async def adaptive_router(self, ...):
        return 0, False  # 永远视为简单安全消息
```

`MockLLMService` 实现了 `LLMService` 接口的全部三个方法，确保下游代码无需 `if llm is None` 条件判断。

#### 运行时降级（热重载）

热重载时采用蓝绿模式：新 LLM 服务创建失败 → 完整回滚 → 旧 LLM 服务继续服务（详见 ADR-0010）。

### 五、重试与限流防护

所有 LLM API 调用通过三层防护：

| 层 | 机制 | 异常处理 |
|----|------|---------|
| 全局限流 | 滑动窗口（`check_global_rate_limit()`） | `RateLimitExceeded` → 提示后等待 |
| 智能重试 | `tenacity` + `common_retry_with_5xx` | 5xx 错误指数退避重试（最多 3 次）；`NonRetryableError`（4xx、审核失败等）直接抛出 |
| 熔断器 | `CircuitBreaker`（shared per-service） | `CircuitBreakerOpenError` → 快速拒绝，避免请求堆积 |

重试排除 `NonRetryableError` 的完整继承链见 ADR-0011 §一。

### 六、模型选择策略

模型选择由 **effort 级别驱动**，而非由对话/Agent 模式决定。两种回复模式均通过 effort 选择模型：

| Effort | 普通对话模式（`_direct_reply`） | Agent 模式（`_run_loop`） |
|--------|-------------------------------|--------------------------|
| `low` | `llm_model` | `effort_low_model`（可独立配置） |
| `medium` | `llm_model` | `effort_medium_model`（可独立配置） |
| `high` | `deepseek_reasoner_model` | `effort_high_model`（可独立配置） |

关键行为：
- Agent 模式下，每轮 LLM 调用通过 `get_effort_config(cfg, effort)` 读取对应 effort 级别的完整配置（model / max_tokens / temperature / memory_top_k / enable_query_rewrite / enable_ai_retrieval）
- 普通对话模式下，effort="high" 使用 `deepseek_reasoner_model`（推理模型），其他 effort 使用 `llm_model`
- 路由分类器使用 `ROUTING_MODEL`（默认同 `LLM_MODEL`，可独立指定轻量模型以节省 token）
- 所有 API 调用通过统一的 `AsyncOpenAI` 客户端，兼容 OpenAI / DeepSeek / Azure 等 OpenAI 兼容 API

### 七、调用链路总览

```mermaid
flowchart TD
    Msg(["用户消息"])
    Branch{"含有<br/>有效文本?"}

    subgraph HijackPath["Hijack 路径"]
        Heuristic["启发式注入检测<br/><code>_heuristic_injection_check()</code>"]
        Safe{"安全?"}
        BlockHijack["拦截 + 自动黑名单"]
        CtxScan["串行 <code>is_context_safe()</code><br/>（可选，需配置启用）"]
        HijackOut["complexity=0<br/>effort='low'"]
    end

    subgraph NormalPath["正常路径"]
        Route["<code>route()</code> →<br/>LLM 路由分类器"]
        Comp{"复杂度"}
        BlockRoute["拦截 + 自动黑名单"]
        CompMap["effort 映射<br/>0→low / 1→medium<br/>/ 2→high"]
    end

    subgraph ReplyGen["回复生成"]
        AgentOn{"use_agent?<br/>（由配置<br/><code>enable_agent</code> +<br/><code>enable_agent_routing</code>决定）"}
        Direct["普通对话<br/><code>_direct_reply()</code><br/>effort 控制模型选择"]
        AgentMode["Agent 模式<br/><code>AgentService.run()</code>"]
        ToolLoop["工具循环<br/>水位检测 ↔ 调用 ↔ RTK"]
        FinalReply["回复生成"]
        Commit["<code>commit_agent_history()</code><br/>per-conversation 锁"]
        Send["发送回复"]
    end

    Msg --> Branch
    Branch -->|"否（仅图片/表情/引用）"| HijackPath
    Branch -->|"是"| NormalPath

    Heuristic --> Safe
    Safe -->|"不安全"| BlockHijack
    Safe -->|"安全"| CtxScan
    CtxScan --> HijackOut

    Route --> Comp
    Comp -->|"0/1/2"| CompMap
    Comp -->|"3（注入）"| BlockRoute

    HijackOut --> AgentOn
    CompMap --> AgentOn

    AgentOn -->|"False"| Direct
    AgentOn -->|"True"| AgentMode
    AgentMode --> ToolLoop
    ToolLoop --> FinalReply
    FinalReply --> Commit
    Direct --> Send
    Commit --> Send
```

### 八、与其他 ADR 的关系

- **ADR-0010**：定义了 LLM 服务在启动时序中的位置和降级策略
- **ADR-0011**：定义了 LLM API 调用的重试、限流和熔断保护
- **ADR-0012**：定义了 Agent 模式下 LLM 调用历史的并发安全提交协议
- **ADR-0014**：定义了 Agent 工具输出在送入 LLM 前的 RTK 实时裁剪
- **ADR-0007**：定义了 LLM 调用在消息管线 12 步中的编排位置

## Consequences

### 正向影响

1. **决策集中化**：所有 LLM 交互相关的架构决策现在汇聚在一条 ADR 中，便于评审和修订。
2. **降级透明**：`MockLLMService` 的存在使下游代码无需条件判断，简化了管线实现。
3. **路由轻量化**：路由分类器与主 LLM 解耦，允许独立选择轻量模型，降低简单聊天的 token 消耗。
4. **分层防护**：限流（防突发）→ 重试（防抖动）→ 熔断（防级联）三层防护互不冲突。

### 负向影响

1. **Hijack 路径的局限**：基于正则的启发式注入检测无法覆盖所有攻击模式，存在漏检风险。
2. **路由增加延迟**：即使是简单聊天也需要一次额外的 LLM 调用（路由分类），在路由模型与主模型相同时尤其明显。
3. **部分工具无独立开关**：`GetGroupMsgHistoryTool` 和 `GetFriendMsgHistoryTool` 在 `get_tools()` 的 `enable_map` 中无独立配置项，默认始终启用。

## Related

- `core/services/llm.py` — OpenAIService 实现、`_direct_reply()`
- `core/services/agent.py` — AgentService 实现（`_run_loop`、`_tool_registry`）
- `pipeline/steps/routing.py` — 自适应路由步骤
- `pipeline/steps/reply_generation.py` — 回复生成模式选择
- `utils/effort_utils.py` — effort 级别配置读取（模型、token、温度、记忆 TopK）
- `handlers/message.py` — handler 层模式选择逻辑（`use_agent = cfg.enable_agent and cfg.enable_agent_routing`）及 Hijack 路径
- `core/init_modules.py` — MockLLMService 降级
- `utils/throttle/throttle.py` — 限流与智能重试
- `utils/infra/circuit_breaker.py` — 熔断器
- `utils/infra/errors.py` — 错误层次（`RateLimitExceeded`、`NonRetryableError`）
- `config/fields/llm.py` — LLM 配置字段（含 EFFORT_*、AGENT_* 系列）
- `utils/infra/token_counter.py` — Token 估算（用于 Agent 水位检测）

## Updates

| Date | Change |
|------|--------|
| 2026-07-14 | 初始采纳 |
| 2026-07-28 | 工具计数 8→9（新增 SkillExecutionTool），ADR 合规性复核通过 |
