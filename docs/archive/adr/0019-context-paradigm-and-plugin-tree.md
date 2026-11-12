# ADR-0019: 上下文范式与插件树（Context Paradigm & Plugin Tree）

- **Date**: 2026-09-15
- **Last reviewed**: 2026-09-15
- **Status**: Accepted
- **Deciders**: Jstart Team
- **Implementation**: 分阶段（P0–P5），当前处于 P0 前夜

## 格式说明

本 ADR 沿用既有 ADR 的文件名/标题/头部四行/章节约定（`## Context` → `## Decision` → `## Consequences`），并额外引入：

- 头部增加 `- **Implementation**:` 字段（记录分期实施状态；既有 ADR 无此字段）；
- 在 `## Consequences` 之后追加 `## 迁移路线`、`## 验证清单`、`## 未决问题` 三节（既有 ADR 中 `0007` 有 `## Evolution` 先例）。

## 与其他 ADR 的关系

| 本 ADR 的处置 | 涉及 ADR |
|---|---|
| **取代（Supersede）** | [ADR-0007](0007-pipeline-steps.md) 的"步骤硬编码编排"部分；[ADR-0010](0010-application-lifecycle.md) 的"cache cleaner 手工登记"部分 |
| **修订（Amend）** | [ADR-0004](0004-nonebot-single-file.md)（绑定与 RuntimeProtocol 钩子 effect 化）、[ADR-0005](0005-service-registry.md)（补单源/依赖声明/isolate）、[ADR-0006](0006-configview.md)（开关面不再经 ConfigView）、[ADR-0009](0009-protocol-first-architecture.md)（适配器改为 provide/effect 注册）、[ADR-0011](0011-resilience-engineering.md)（限流/熔断状态改由 effect 承载）、[ADR-0012](0012-agent-concurrency-safety.md)（补 transition 串行化与静默点换件）、[ADR-0013](0013-config-preset-delta.md)（预设改为对树生效）、[ADR-0014](0014-rtk-filter.md)（RTK 降为该事件的默认实现）、[ADR-0015](0015-test-isolation-strategy.md)（isolate 升级为一等公民）、[ADR-0016](0016-llm-architecture.md)（钩子面改事件总线、前缀缓存约束）、[ADR-0018](0018-config-field-meta-colocation.md)（字段元数据继续有效，但字段本身收敛为树配置） |
| **引用（Reference）** | [ADR-0008](0008-onebot-image-sending.md)、[ADR-0017](0017-webui-shared-shared-layer.md)（本 ADR 不影响其决策，仅需交叉引用） |

## Context

### 现状（可测事实）

| 事实 | 证据 |
|---|---|
| 可配置组件共 **53** 个 `ENABLE_*` / `*_ENABLE*` 开关，**全部已接线，0 个死配置** | `config/fields/*.py`：12 个字段模块中 10 个含 `ENABLE`；**计数口径**＝"名字含 `ENABLE` 且默认值为布尔字面量"（含兼容别名 `ENABLE_ONI_RAG_SEARCH`(agent.py:134) 与后缀形式 `SKILL_ENABLED`(agent.py:206)、`WEBUI_ENABLED`(webui.py:10)、`POKE_RESPONSE_ENABLE`(interaction.py:6)） |
| "组件存在性"与"组件内配置"混在同一命名空间里 | `ENABLE_AGENT`（存在性）与 `EFFORT_LOW_ENABLE_QUERY_REWRITE`（配置）都是 `ENABLE_*` |
| 热重载 = 配置 reload + `clear_all_caches()` + **蓝绿整体替换**服务，**不重新导入模块** | `core/init_modules.py:236` `reload_services_transactional()`；`base/service_registry.py:103` `swap_services()`；`utils/text/mermaid_renderer.py:50` 注释明写"热重载**不会**重新导入本模块（模块级变量不重置），因此必须显式注册清理器" |
| 副作用的回退靠**人工登记**清理器 | `utils/infra/cache_registry.py:36` `register_cache_cleaner()`：**12 个模块、14 处**直接调用（`oni_wiki`、`mermaid_renderer`、`media`、`throttle`(3 处)、`meme_utils`、`circuit_breaker`、`parser`、`manager`、`handlers/message`、`chroma_backend`、`wechat/event`）；另有 `utils/state/bg_tasks.py:109` 经**数据层** `utils/state/cache_cleaners.register` 登记 |
| 服务按名注入，但**无依赖声明、无单源约束、无 provider 身份** | `base/service_registry.py:66` `register()` 无冲突检查；`Services.xxx()` 访问器返回 `Optional[T]` |
| `isolate()` 只是测试用的存/取快照 | `base/service_registry.py:85-96` |
| 插件钩子只有 5 个，且**只在 Agent 路径生效** | `core/plugins/base.py`；`core/services/agent.py:277,285,359,508,513`；直答路径 `pipeline/steps/reply_generation.py:343-401` 与整条管线不触发 |
| 组件开关在"整棵树"级别替换，无法只换一个组件 | 蓝绿 swap 的语义（`core/init_modules.py:244`"原子切换"） |

### 问题

1. **时间可组合性缺失**：组件被禁用/替换时，它造成的环境修改是否被回退，取决于开发者**是否记得**登记 cleaner。漏登记即静默泄漏（`mermaid_renderer.py:50` 的注释就是一次踩坑记录）。
2. **空间可组合性缺失**：关掉一个组件会不会弄坏依赖它的组件，只能靠人工审查；没有依赖声明，运行期也无法自动去激活依赖者（现状是"配置读最新值 + 各处 `if cfg.enable_x`"）。
3. **组合粒度不足**：任何结构性变更都只能整树替换，无法"只重载一个工具/一个审核组件"。
4. **自由度被封在代码里**：新增/替换一个能力必须改核心代码 + 注册 + 重启；用户无法通过配置组合出不同形态的系统。

### 理论依据

采用论文 *A Programming Paradigm for Spatiotemporal Composability*（arXiv 2608.25512）的两个形式对象（本机 DSH 底座的参考实现 Cordis 即该论文的实现）：

- **可回退副作用（revertible effects）**：effect 的类型是 `Γ → Γ × (Γ→Γ)`，应用时**同时产出逆**；上下文维护 accumulator `φ`，把逆以 **LIFO** 复合（`PAGE 9-16`）。局部时间可组合性判据：组件所施加的每一串 effect，其 accumulator 都能把它开始时的上下文恢复回来。
- **反应式 coeffect**：组件声明依赖集合 `d`；上下文变化被分类为 activating / deactivating / neutral，驱动组件的激活与去激活（`PAGE 17-18`）。组件**只在依赖齐备时激活**，因此永远读不到缺失绑定。
- 关键定理给出的硬约束：逆是**单侧左逆**（`PAGE 9`）；组件内必须 LIFO（`PAGE 15` Thm 16）；**顺序无关**由 key 的独立性与"不相交条件"保证，实现者只需检查 `P1∩S2 = P2∩S1 = ⌀`（`PAGE 30` Thm 47）；注册表良构要求**单源**、provider 撤销须被"仍被依赖"挡住并按**绑定**判定（`PAGE 34,37,43`）；换件必须落在静默点（`PAGE 79`）；Cordis 语义下组件**不保留跨重载内存状态**（`PAGE 80`）。

## Decision

采用**上下文范式**：把"可配置的组件"升级为"声明了 coeffect / provision 的组件"，一切环境修改经上下文登记为可回退 effect，组合由**声明式组件树**描述，热重载以**事务性换件**实现。

### D1 唯一上下文（Context）与显式服务访问

- 组件与环境的**一切交互都经 `ctx`**：`ctx.get(KEY)`、`ctx.provide(KEY, …)`、`ctx.on(EVENT, …)`、`ctx.effect(…)`、`ctx.tool(…)`、`ctx.isolate(KEY, label)`。
- **不做 `__getattr__` 魔法**：不提供 `ctx.llm` 形式的隐式解析。理由是 Python 没有编译期 coeffect 记录（`PAGE 73`），隐式解析会让依赖不可见、难以静态检查与测试。`Services.xxx()` 保留为 `ctx.get(Services.XXX)` 的糖，仅用于兼容期。
- 组件不得通过模块全局或闭包绕过 `ctx` 接触到别的组件；绕过即不受回退与依赖语义保护（`PAGE 76` 明确指出闭包/全局是 confinement 的逃逸口）。

### D2 组件 = fiber（coeffect spec + provision + effect 函数）

组件的定义面从"一个类 + 若干钩子"改为三元组：

```python
class MyComponent:
    name = "memory.rerank"                       # 树里的 id 由 loader 指定
    inject = {"memory.store": None}              # coeffect 规格：依赖键 → 可选 check 谓词
    provide = ["memory.rerank"]                  # provision：本组件提供的键（单源）
    Config = RerankConfig                        # 配置 schema（默认值由 schema 产出）

    def apply(self, ctx, config):
        ctx.effect(lambda: self._open(), label="...")   # 一切副作用登记为 effect
        ctx.provide("memory.rerank", RerankService(...))
        ctx.on("tool/after", self._on_tool_after, priority=50)
```

- **单源**：同一 key 只能有一个 provider；重复注册**抛错并使该组件 FAILED**（`PAGE 35`、`PAGE 43`）。需要"多实现"时用 **broker**（一个 provider 内部分派），不用多 provider（`PAGE 33`）。
- **依赖满足才激活**：`inject` 的每个键都必须有 **ACTIVE** 的 provider；缺失时组件停在 `PENDING`（仍在注册表中，但读注入键会报错）。
- **provider 身份参与重算**：依赖解析结果为"哪一个 fiber 提供"；provider 换人或状态跨越 ACTIVE 边界时，依赖者自动 `unload → reload`。

### D3 effect 自动追踪（取代 `register_cache_cleaner` 手工登记）

- `ctx.effect(body) -> disposer`：body 可返回 disposer / 可等待对象 / 生成器（`yield` 多个 disposer，对应论文的 reified iterator）。
- 包装器在 body **执行前**登记（支持卸载重入），卸载时**严格 LIFO**、单个 disposer 异常不阻断其余。
- `ctx.on/ctx.provide/ctx.tool` 等注册**全部经 effect 实现**，组件卸载时自动撤销。
- `register_cache_cleaner()` 保留一个版本周期作为**逃生舱**（用于确实无法 effect 化的全局状态），此后删除。
- **跨重载不保留内存状态**（`PAGE 80`）：需要延续的状态必须放进更长寿命的依赖（服务）。这条是本 ADR 与现状最冲突的行为变更。

### D4 声明式组件树（取代 53 个 `ENABLE_*`）

组合由树描述（形态对齐 DSH 自身的 `cordis.patch.yml`）：

```yaml
- group: tools
  entries:
    - id: tool.web_search
      name: jstart/tool-web-search
      config: { max_results: 5 }
    - id: tool.fetch_url
      disabled: !!js os.environ.get("JS_NO_NET") == "1"
- group: memory
  config: { rerank: { enabled: true } }
  entries: [ memory.store, memory.rerank, memory.summary ]
```

- 条目字段：`id`（树内唯一、调协主键）、`name`（模块路径）、`config`、`disabled`（支持表达式，实时求值）、`group`、`inject`。
- **开关三分类**（决定什么进树、什么是配置；合计 53 个。分类对少数边界项属判断，如 `ENABLE_AGENT_ROUTING`、`ENABLE_AUTO_COLLECT_MEME`）：
  1. **存在性开关（21 个，其中工具类 10 个）** → 条目的 `disabled`：`ENABLE_AGENT`、`ENABLE_PLUGIN_SYSTEM`、`SKILL_ENABLED`、`ENABLE_LONG_TERM_MEMORY`、`ENABLE_MERMAID_RENDER`、`ENABLE_VISION`、`ENABLE_RATELIMIT`、`GLOBAL_RATELIMIT_ENABLE`、`ENABLE_INPUT/OUTPUT_AUDIT`、`ENABLE_CONTEXT_SECURITY_SCAN`、`ENABLE_AUTO_BLACKLIST`、`ENABLE_MESSAGE_AGGREGATION`、`ENABLE_REPLY/FORWARD_CONTEXT`、`POKE_RESPONSE_ENABLE`、`ENABLE_AUTO_COLLECT_MEME`、`ENABLE_AUTO_LEARN_MFACE`、`WEBUI_ENABLED`、`WECHAT_ENABLE`…
  2. **组件内配置开关（22 个）** → 条目 `config` 的字段：`EFFORT_{LOW,MEDIUM,HIGH}_ENABLE_{QUERY_REWRITE,AI_RETRIEVAL}`(6)、`MEMORY_SUMMARY_ENABLE`、`MEMORY_NARRATIVE_SUMMARY_ENABLE`、`MEMORY_ENTITY_EXTRACTION_ENABLE`、`RAG_ENABLE_MULTI_RECALL`、`RAG_ENABLE_RERANK`、`FILE_MEMORY_QUERY_REWRITE_ENABLE`、`FILE_MEMORY_SQLITE_MAINTENANCE_ENABLE`、`ENABLE_AI_RETRIEVAL`、`AI_RETRIEVAL_ENABLE_GAP_DETECTION`、`MEMORY_ITERATIVE_RETRIEVAL_ENABLE`、`ENABLE_CACHE_MONITOR`、`ENABLE_CACHE_HIT_WARNING`、`ENABLE_CACHE_SYSTEM_PROMPT_WARNING`、`ENABLE_DEEPSEEK_MESSAGE`、`ENABLE_AGENT_ROUTING`、`ENABLE_ADAPTIVE_ROUTING`、`ENABLE_KEYWORD_TRIGGER`、`WEBUI_ENABLE_DOCS`…
  3. **工具开关（已含在第 1 类里，10 个）** → 每个工具一个条目，`ctx.tool()` 注册即 effect（卸载自动从工具表移除）；`ENABLE_ONI_RAG_SEARCH` 是 `ENABLE_QUERY_ONI_WIKI` 的兼容别名，合并为一条目。
- **迁移期双轨**：保留字段一个版本周期，由字段**生成**树并双向一致性校验（不一致即报错）；WebUI 与 `config/presets/*` 切到树上后删除字段。

### D5 事件总线取代固定钩子

- 现有 5 钩子（`on_before_llm` 等）与"细粒度对话控制"的需求统一改为**事件名**：`agent/turn_start`、`llm/before`、`llm/after`、`tool/before`、`tool/after`、`tool/after_batch`、`ctx/before_compaction`、`ctx/after_compaction`、`memory/before_retrieve`、`memory/after_store`、`message/received`、`route/after`、`output/before`、`audit/after`、`send/before`、`send/after`、`plugin/status`、`service/changed`、`hmr/reload`…
- 派发语义沿用论文/Cordis 的五种：`emit`（观察）/`parallel`（并发观察）/`serial`（串行）/`bail`（首个非空即返回）/`waterfall`（**不调用 `next` 即否决**，用于工具审批、输出拦截）。
- **顺序规则**：`priority`（小者先）+ `prepend`（插队），平局按"fiber 激活序 → 同 fiber 注册序"；**每次派发取监听器快照**，派发期间增删不影响本次。
- **监听器随 fiber 释放**，不再需要手工反注册；可否决类事件必须审计（谁否决了什么）。
- **失败策略**：默认 fail-open（观察者失败只告警）；安全类事件（审核/权限/审批）声明 `fail_closed`。
- 复用现有 `core/dispatcher.py`（已有 `priority` 与 `block`，见 `core/event_bindings.py:94`），补齐 `waterfall`、`prepend`、per-fiber 释放与快照语义。

### D6 顺序规则（加载 / 运行 / 调用 / 卸载 / 换件）

**总原则：不做依赖拓扑排序。** 因果由"依赖齐备即激活"的复算涌现；合流定理（`PAGE 51-54`）保证同输入下任何调度都收敛到同一静默态。jstart 只需保证确定性的平局裁决与静默点换件。

| 阶段 | 规则 |
|---|---|
| **加载** | `O-Insert`（单源检查 + 父指针检查）→ `PENDING` → 依赖齐备 → `RELOADING`（先 `await` 让出一拍，防过期 epoch 执行组件体）→ 收集 config → 跑组件体（所有注册变 effect）→ `ACTIVE`（此时其 provision 才进入上下文的解析表，`PAGE 37`）。失败：回退已收集的 disposer（"having installed nothing"）、进 `FAILED`、**不向父传播**、且排除在合流比较之外（`PAGE 56`）。 |
| **运行** | 只有 `ACTIVE` 组件的 provision 可见；`PENDING` 组件不得读取依赖；一律"先满足再激活"，不做乐观访问。 |
| **调用** | 见 D5（priority → 激活序 → 注册序；快照；waterfall 可否决）。 |
| **卸载** | 退役是**请求**（只写 `τ=⊤`），动作由规则完成：`¬relied` 守卫（仍有 installed 依赖者的 committed view 指向该绑定 → 推迟，**按绑定而非按 fiber** 判定）→ `L-Leave`（立即从解析表退出，依赖者先被去激活）→ `L-Unload`（组件内 LIFO 跑逆）→ `O-Remove` 前提 `τ=⊤ ∧ θ=INACTIVE ∧ σ=⌀ ∧ 无子 fiber`（`PAGE 34,37,43,47`）。 |
| **换件** | 分类（树文件 / 框架自身 / 已加载模块 / 未加载）→ accepted 集合（依赖图传播，排除第三方）→ **先全部 import 成功** → 逐个 `dispose 旧 → 用旧 config + 旧 entry 重建` → 任一 apply 失败则**整体回滚**（恢复模块缓存 + 用旧代码对象重建）。 |
| **配置变更** | `config` 变 → **活更新**（不重导入，dispose 该组件 effects 后按新 config 重跑）；`name`/`inject`/`group` 变 → 重导入 + restart + 失败回滚；`disabled: true` → 只 dispose，条目保留；树文件字节相等 → no-op。 |
| **并发** | 所有 transition 经**全局编排队列 + per-fiber 锁**串行化；状态写入拆 `edit` 与 `Ψ` 两步；卸载发起后若依赖又变可用，必须重新加载而非停在半死态。 |
| **会话边界** | 会话级激活集合的变更**只在对话的下一轮边界提交**（复用 `pipeline/manager.py` 的 per-conversation 锁），保证 transition 不跨越两次 coeffect 解析（`PAGE 48` Thm 71），也避免中途换服务导致当前回合读到半个世界。 |

### D7 HMR（事务性换件）

- 变更分类与影响面分析：Python 侧用 `module.__file__` 归属 + `sys.modules` 子图求 accepted 集合（对应 Node 的 ESM/CJS 缓存失效）。
- **先 import 全部成功、再换 fiber**；失败时恢复模块缓存并用旧代码重建 → 旧版本继续服务。
- 跨重载**只继承 raw config 与树 entry**，其余状态重建。
- 配置刷新的 watcher 走 debounce + 单飞（dirty/running 循环），失败只告警不阻断后续。
- 提供 `internal/*` 观测事件（status / service / update / reload / entry-init）供 WebUI 插件页与诊断使用。

### D8 边界（界内 / 界外）

判据（`PAGE 70-71`）：位置在界内 ⟺ 系统能**独占修改**它**且能恢复修改前状态**；边界**按位置**而非按媒介划分。

| 位置 | 界内 | 处置 |
|---|---|---|
| 内存缓存、事件订阅、服务注册、组件树 | ✅ | 全部 effect 化，LIFO 回退 |
| 配置文件、组件树文件 | ✅ | 沿用既有"写盘前备份 + 失败回滚" |
| `data/oni_rag/*.md`（工具写回） | ⚠️ 部分 | 文本覆盖可逆；已发出的网络请求不可逆 |
| SQLite / JSONL 记忆（追加） | ❌ | 界外：不承诺回滚，只做补偿；或包装成可逆 KV 写并绑成 key |
| LLM / HTTP / 限流计数 | ❌ | 界外（`PAGE 47`："a message already sent stays sent"） |
| 已发送的 QQ/微信消息 | ❌ | 界外 → **withhold**（会话边界统一提交）或补偿 |

界外位置必须在文档中显式标注"热重载不回滚 + 补偿策略"，否则会出现"重载后残留半个状态"的幽灵 bug。

### D9 会话级隔离与"约定启用"

- `isolate` 从测试辅助升级为一等公民：`ctx.isolate(KEY, label)` 表达"同一键在不同 realm 解析"（论文 Def 24/25）。用于把"每会话一套实现"做成**派生上下文**（无逆、无前置条件）。
- **实例化限制**（`PAGE 33`）：有 provision 的组件同一时刻只能有一个 fiber。因此"每会话激活"只有两条路：**(a)** 组件只消费不提供（推荐，适合策略/观察者型）；**(b)** isolate realm（成本：实例数 × 会话数，必须 TTL + 上限 + 缓存清理）。
- 激活入口三选一或并存：前缀命令（确定性、可审计，特权组件限管理员）、对话协商（新增 `request_plugin` 工具 + 确定性确认流程，与用户"约定"后再生效）、WebUI 会话设置。
- 特权能力（否决工具、改最终输出、主动发消息）**必须**管理员确认并审计。

## 与其他 ADR 的关系（取代 / 修订明细）

| ADR | 处置 | 具体修订 |
|---|---|---|
| 0005 ServiceRegistry | 修订 | 保留"服务定位器"结论；补充：依赖声明（`inject`）、单源约束、provider 身份 epoch、`isolate` realm 语义；`Services.xxx()` 降级为兼容糖 |
| 0007 12 步消息管线 | **取代编排部分** | 步骤不再硬编码顺序，改为组件（条目）+ 事件；步骤顺序由依赖与事件决定；步骤语义保留 |
| 0010 应用生命周期 | **取代 cleaner 登记部分** | `register_cache_cleaner` 由 effect 自动追踪取代（保留一个版本周期的逃生舱）；启动/关闭时序改为树的生命周期 |
| 0012 Agent 并发安全 | 修订 | 增加"transition 串行化（编排队列 + per-fiber 锁）"与"静默点换件"；既有提交协议不变 |
| 0013 配置预设 Delta | 修订 | 预设的作用对象从"字段"扩展为"树（条目的 config/disabled）"；Delta 语义不变 |
| 0014 RTK 裁剪 | 修订 | RTK 降为 `tool/after` 的**默认实现**（可被组件观察/替换），不再硬编码在 `execute_tool` 内 |
| 0015 测试隔离 | 修订 | `ServiceRegistry.isolate()` 升级为一等 isolate realm；测试隔离继续可用并扩展为"每会话 realm" |
| 0016 LLM 交互架构 | 修订 | 钩子面改为事件总线；新增前缀缓存约束：任何触碰 messages 前缀/工具表的变更**只在会话边界生效** |
| 0018 字段元数据内聚 | 修订 | `FIELD_META` 机制继续有效并复用于"树条目配置"的元数据；字段收敛为树配置的迁移期投影 |

## Consequences

**正面**

- 禁用/替换任何组件都**自动回退**其副作用，不再依赖开发者记性（消除"漏登记 cleaner 就静默泄漏"）。
- 依赖声明使"关掉 A 会不会弄坏 B"可由运行时判定：B 自动去激活，且 `≺` 环可在**加载期**报错。
- 结构性变更（换实现、改依赖、增删工具）**无需重启进程**；改配置只重启单个组件。
- 组件进出的粒度 = 树里的一个条目，WebUI/预设/补丁层都能安全操作组合。
- 顺序不确定性问题被理论约束住：同输入下任何调度都收敛到同一静默态。

**负面/代价**

- **跨重载不保留内存状态**：现有"模块级变量存活 + 手工清理"的假设全部反转，需要逐组件排查（本 ADR 最贵的一项）。
- 组件必须放弃"直接 import 别的组件 / 模块级单例 / import 期副作用"三种写法，改造面覆盖 `core/services/*`、`pipeline/*`、`memory/*`、`utils/*`。
- 53 个开关迁移期双轨存在一致性风险。
- 所有 Python 侧保证（单源、confinement、total-on-provision、无可交换性检查）都需自建（论文明确列为语言/宿主责任）。
- 心智成本上升：新增组件要理解 inject/provide/effect/事件四种概念。

**中性**

- 蓝绿整体替换保留为"整棵树的一次 reload episode"，与逐组件重载并存。
- `data/` 目录的界内/界外按位置逐个判定，不搞一刀切。

## 迁移路线

| 阶段 | 内容 | 验收 |
|---|---|---|
| **P0 内核** | Context / ServiceRegistry（单源 + provider 身份）/ effect scope（LIFO）；`_SERVICE_TABLE` 升级为 fiber（**不动 53 开关**） | 现有测试全绿；新增：LIFO 顺序、部分失败回滚、dispose 后建 effect 抛错、同名服务冲突 → FAILED；基准：无组件时额外开销 ≈ 0 |
| **P1 树与投影** | 声明式树 + 补丁层 + 四条更新路径；由 53 字段生成树并双向校验 | 树 = 现有开关状态的忠实投影；`disabled` 一个组件其依赖者自动去激活且无报错；改一个配置类开关只 restarted 该组件 |
| **P2 事件总线** | 5 钩子 + 细粒度钩子清单改为事件名；补 waterfall/prepend/快照/per-fiber 释放；管线与直答路径接入 | 同一组件用同一套 API 订阅两侧事件；否决一次工具调用并被审计；卸载后监听器零残留 |
| **P3 HMR** | 模块图 + accepted 分析 + 事务换件 + 回滚；cleaner 降级为逃生舱 | 改一个组件源码 → 只该组件重载、其他 fiber 身份不变；导入失败 → 旧代码继续服务；重载期在途对话不中断 |
| **P4 组件迁移** | 按三类分组迁移并删除 `ENABLE_*`：工具 11 → 管线/安全 7 → 记忆 12 → LLM/缓存 7 → 交互/限流/适配器 | 每批：开关全部由树驱动；批内组件可单独禁/启用不破坏他人；WebUI 与树一致 |
| **P5 会话级** | isolate realm 或"纯消费者多实例"；`request_plugin` + 确认流程 + TTL | 两会话互不干扰；激活变更只在轮次边界提交；前缀缓存影响符合声明 |

## 验证清单

1. **effect 无残留**：卸载后 `get_effects()` 为空、事件监听器计数归零、服务键已撤销。
2. **依赖驱动**：禁用 provider → 依赖者进入 `PENDING`（不报错）；恢复 provider → 依赖者重新 `ACTIVE`，且期间不读到缺失绑定。
3. **顺序无关**：同一批 orchestration 步的两种调度顺序，收敛到同一静默态（对 `≃` 等价）。
4. **换件事务性**：新代码导入失败/apply 失败 → 旧代码继续服务，且失败可见（事件 + 日志）。
5. **零开销**：无组件时，每轮对话相对现状的额外开销可忽略（基准测试对比）。
6. **前缀缓存**：配置活更新涉及前缀/工具表时，按 D6/D9 在会话边界生效，命中率不出现非预期下跌。

## 未决问题

1. **树的持久化位置**：`data/plugins.tree.yml`（用户可改、不进版本）vs `config/plugins.tree.yml`（随版本）；倾向前者 + 补丁层，待 P1 定稿。
2. **键命名空间方案**：`K×P`（`jstart.memory.rerank`）具体前缀规范与冲突检测时机。
3. **会话级激活的存储**：内存（TTL + 上限）vs 落盘（`persist=True` 的组件）。
4. **插件贡献工具**：默认关闭（前缀缓存代价），是否允许按会话开启需在 P5 用实测命中率决定。
5. **状态延续**：是否需要 DSU 式前向迁移（论文列为 future work），或一律"状态放服务"。
