# TODO

> **维护说明**：已完成事项已从本文档移除（历史见 git 提交历史与 `docs/archive/`）。
> 顺位约定：新事项置顶为「一」，既有事项依次后延，编号随之重排。

## 一、Agent 化：基础 LLM 回复退场，回复成为工具（P0–P3）

> **决策背景**（2026-11-15 讨论）：计划完全放弃「基础 LLM 回复」、转向 agent：由 agent 自主决定是否回复、何时回复（含思考中/思考后对后续群消息的回应），并把「回复」本身作为工具；同时给回复动作加入拟人随机延迟——检索/思考/工具执行不延迟，只有回复动作慢下来，且**回复工具完成（含延迟）后才进入下一步**。
>
> **架构三层**：①准入层保留（权限/限流/审计/路由/去重）；②会话层新增常驻 `AgentSession`（inbox + 空闲窗口 + 唤醒 + 同会话串行）；③Agent Loop 内提供 `send_reply` / `wait` 等工具。回复成功后才提交 agent 历史与记忆。

### 1.1 P0 — 回复工具化（不改会话生命周期）

- [x] `BaseTool` 增可选 `timeout_seconds`；`AgentService.execute_tool()` 优先使用，避免拟人延迟被 `agent_tool_timeout=30s` 误杀
- [x] 新增 `core/tools/send_reply.py`：参数 `text` / `images?` / `quote_msg_id?`；拟人延迟为**配置强制**的物理规则（不由模型选择）→ `MessageSender` 发送 → 返回 `message_id`
- [x] 新增 `utils/text/human_pacing.py`：`compute_delay(text, *, chars_per_sec, min_delay, max_delay, jitter, platform)` 纯函数（可注入 sleep/随机源，测试置 0）
- [x] 配置新增（`config/fields/agent.py` + `ToolConfig._FIELD_NAMES` + `get_tools()` enable_map）：`ENABLE_SEND_REPLY_TOOL`、`HUMAN_PACING_ENABLED`、`HUMAN_PACING_CHARS_PER_SEC=10`、`HUMAN_PACING_MIN=0.6`、`HUMAN_PACING_MAX=6.0`、`HUMAN_PACING_JITTER=0.15`、`TYPING_INDICATOR_ENABLED`
- [x] `pipeline/steps/reply_generation.py`：agent 模式本轮已调用 reply 工具则跳过 `send_reply`；未调用时按兼容开关兜底发送
- [x] `commit_agent_history` 触发点改为「reply 工具成功」
- [x] **发言唯一入口**：reply 工具的 `description` 与系统提示明确写死「只有调用 `send_reply` 才会真正发言；最终 content 不会被自动发送」，静默是合法结果
- [x] reply 工具返回结构化的三态结果：`sent`（含 `message_id`/实际延迟）/ `audit_blocked`（已发送替代文案，默认取 `OUTPUT_AUDIT_FAIL_MESSAGE`，当前默认值 `(filtered)`；配置为空则静默）/ `send_failed`（含 `retryable`、实际延迟、`msg_id` 剩余有效期、被动回复配额剩余等，供模型决定重试/缩短/沉默）；发送结果用「工具返回值 + 进程内发送回执通道（参考图片 ContextVar 通道）」双写，供 session 层决定是否提交历史
- [x] 输出审核迁入 reply 工具（发送前触发，走事件系统 `fail_closed`）；审核不通过不得发送原文
- **验收**：agent 可以合法「不回复」；一次工具只发一条；延迟可配置且测试稳定；指令类回复不受 pacing 影响

### 1.2 P1 — 会话级 AgentSession（inbox / 空闲窗口 / wait）

- [x] `core/agent_session.py`：`AgentSession`（per conversation）——inbox（asyncio.Queue）、上下文/记忆快照、空闲窗口、单飞 loop、超时回收
- [ ] 入站入口改造：`handlers/{qqbot_bridge,wechat_bridge,message}.py` 准入通过后投递 `InboundEvent`（platform/kind/text/msg_id/attachments）
- [x] loop 边界 drain：LLM 调用前、工具执行后注入新事件；`wait(timeout)` 工具表示「暂不发言、继续听」
- [x] `wait(seconds)` 工具：仅「让 AI 等」，不做其他事；单次等待上限走配置 `AGENT_WAIT_MAX_SECONDS`，无入站消息时到点返回继续
- [x] 会话快照：持久化会话消息/inbox/未完成发送状态；重启后恢复，并向模型注入说明（上次活跃时间、当前时间、期间可能错过消息）
- [x] 配置项：`AGENT_DEBOUNCE_MS`、`AGENT_SESSION_IDLE_SECONDS`、`AGENT_SESSION_MAX_ROUNDS`（便于灰度期微调）
- [x] 并发：同会话严格串行、跨会话并发上限；取消/超时可中断延迟与发送
- [x] **事件层直接复用 ADR-0019 事件系统**（见 2.3 事件总线）：P1 开工前需先落地「事件总线最小内核」；若 2.3 未完成，则把该内核拆为 1.2 的前置交付
- [x] `pipeline/runner.py` 用 `agent_session` 步骤替换 generate+send（开关控制，可灰度）
- **验收**：思考期间到达的新消息可在同一轮被感知；不发言时零消息发出；空闲超时回收无泄漏

### 1.3 P2 — 决策闸门与事件聚合

- [x] cheap gate：规则（@/关键词/被回复/话题延续）+ 可选小模型打分，决定是否进入 agent 决策
- [x] 群消息 debounce 聚合（默认 300–800ms），连续多条合并为一个事件
- [x] 发言预算：每窗口最大发言数、最小间隔、自消息过滤；去重（`event_id` / `msg_id+seq`）
- [x] 平台约束适配：官方被动回复 `msg_id` 5 分钟/5 次、过期降级（沉默或主动消息）
- **验收**：成本可控（群流量峰值不触发全量 agent）；不刷屏、不重复回复


> **实现状态（2026-11-16）**：P0–P2 已完成（已提交并部署）；P3 的「默认全量 agent」已完成——`ENABLE_AGENT_ONLY` 默认开启且 `AGENT_ONLY_ADMIN_PRIVATE` 默认关闭，私聊与群聊均走回复工具化，direct 路径保留为故障兜底（打开 `AGENT_ONLY_ADMIN_PRIVATE` 即回滚为仅管理员私聊）。偏差：入站事件在 `run_message_pipeline`（准入通过后）统一投递与广播，未分散到三个桥接文件（等价、避免重复）；会话快照已按 #16 作为「文件化短期记忆」实现保留期清理，与长期记忆库的自动合并仍留待后续迭代。

### 1.4 P3 — 收口

- [x] 默认全量 agent；移除 direct reply 主路径（保留故障兜底开关）
  - 已完成：默认全量（私聊 + 群聊）；`AGENT_ONLY_ADMIN_PRIVATE=True` 可回滚为仅管理员私聊；direct 路径代码保留作故障兜底。
- [x] 观测：session 决策日志（事件/是否发言/延迟/token 成本）与指标面板
  - 已完成（2026-11-16）：`logs/agent.log` JSONL 逐轮记录 LLM/工具/reply/finish、`usage` token 与延迟；WebUI「运行观测」页（`/observe`）与 `GET /api/agent/stats` 聚合会话/回复/沉默/兜底/异常、P50/P95 延迟、token、工具使用、会话排行与时间趋势；`GET /api/status/protocols` + 协议监测页展示三协议在线状态。
- [ ] 文档与运维：架构/开发指南/运维手册、灰度与回滚说明
  - 架构/开发指南已更新全量与回滚开关；运维手册（本地 runbook）补充回滚步骤。

### 1.5 待决策（实施前需定，建议逐条记录结论）

| # | 决策点 | 候选 | 现行倾向 |
|---|---|---|---|
| 1 | 覆盖范围 | ~~先私聊 / 先少量群 / 全量~~ | **已定（2026-11-16 更新）**：默认**全量**（私聊 + 群聊）；`AGENT_ONLY_ADMIN_PRIVATE=True` 时回滚为仅管理员私聊灰度 |
| 2 | 静默语义 | ~~不发言 = 完全沉默 / 兜底一句~~ | **已定**：默认仅 `send_reply` 调用才发言；模型漏调工具但产出了最终文本时，由 `AGENT_ONLY_FALLBACK_SEND` 兜底直发（仍经审核/配额/拟人延迟），关闭则严格沉默 |
| 3 | 兼容期 | ~~agent 未调 reply 时是否自动发 final content~~ | **已定**：不做 API 级自动发送，只在 agent-only 路径用兜底开关处理漏调工具（见 2） |
| 4 | 会话生命周期 | ~~空闲窗口时长 / 最大轮次 / 是否落盘快照~~ | **已定**：均为配置项；重启用快照恢复 |
| 5 | 决策闸门 | 纯规则 / 小模型 / 混合 | 混合，先规则 |
| 6 | 发言预算 | 每窗口次数、最小间隔 | 待真实流量定 |
| 7 | 拟人延迟 | ~~速度/上限/按通道覆盖、是否 typing、是否豁免指令~~ | **已定**：按现状默认值（实测可接受） |
| 8 | 长回复形态 | 单条文本 / 文字卡片（已有）/ 分段 | 沿用现有卡片降级 |
| 9 | 记忆 | session 内缓存策略、沉默时是否写记忆 | 发言成功才写 |
| 10 | 并发 | 跨会话上限、队列溢出策略 | 单飞 + 有界队列 |
| 11 | 故障与审核语义 | ~~LLM 超时/限流/发送失败/审核拦截/重启~~ | **已定**：见 1.6 已定项 |
| 12 | 灰度粒度 | ~~全局 / 平台 / 群 / 用户~~ | **已定**：全局开关默认全量；`AGENT_ONLY_ADMIN_PRIVATE=True` 可回滚为仅管理员私聊 |
| 13 | 观测口径 | token/延迟采样率、决策日志保留 | P0 全量，后续采样 |
| 14 | reply 返回值与拦截替代文案 | ~~三态 JSON / 文案~~ | **已定**：三态返回；替代文案保持 `(filtered)` 不改 |
| 15 | 单次 run 发言次数 | ~~1 次 / 允许审核重写 / 不限~~ | **已定**：默认 1 次，审核重写计同一次尝试 |
| 16 | 会话快照 | ~~路径/格式/TTL/是否存明文~~ | **已定**：`data/agent_sessions/` 明文、每轮边界写、按 idle 窗口过期（默认 30min，上限 1 天）；本质是**文件化短期记忆**，并入记忆系统 |
| 17 | 重启恢复 inbox | ~~重放 / 丢弃~~ | **已定**：重放未消费消息，按 `msg_id+seq` 去重，上限 50 条 |
| 18 | 重启说明文案 | ~~模板 / 不注入~~ | **已定**：模板生成（上次活跃/当前时间/可能漏消息） |
| 19 | inbox 事件准入 | ~~重过 / 不重过~~ | **已定**：每条逐条重过权限/白名单（变更即时生效） |
| 20 | 跨会话发言 | ~~允许 / 禁止~~ | **已定**：仅当前会话（安全边界） |
| 21 | typing 指示 | ~~实现 / 暂缓~~ | **已定**：暂缓到 P2，默认关 |
| 22 | direct reply 路径 | ~~保留 / 删除~~ | **已定（按建议默认）**：保留代码作故障兜底、默认不启用，P3 再评估物理删除 |
| 23 | 成本预算 | ~~加 / 不加~~ | **已定**：P2 加每会话每日 token 上限，默认关 |
| 24 | 审核连续失败 | ~~熔断 / 只告警~~ | **已定**：区分两类——审核服务 API 网络/限流错误连续 N 次（默认 3）→ 熔断回 fail-open 并告警；连续「真正不过审」不熔断、按拦截处理 |
| 25 | 事件总线最小内核 | ~~前置 / 等 2.3~~ | **已定**：前置为 1.2 子项；接口按**可扩展**设计（ADR-0019 P3 可能大改事件总线，消费者只依赖稳定接口 + 适配层） |

> 说明：1.5 表已全部定稿（★ 项经 2026-11-15 确认；#22 按建议默认：保留代码、默认不启用）。

### 1.6 故障与审核语义（已定稿）

**reply 工具返回（JSON 字符串，同时供模型与 session 层读取）**

- 成功：`{"ok": true, "status": "sent", "message_id": "...", "delayed_ms": 1234}`
- 审核拦截：`{"ok": false, "status": "audit_blocked", "fallback_sent": true, "fallback_text": "(filtered)", "reason": "..."}`；替代文案同样消耗被动回复配额，且不写 assistant 记忆；模型应理解为「未按原意发出」
- 发送失败：`{"ok": false, "status": "send_failed", "retryable": true/false, "error": "...", "delayed_ms": ..., "quota": {"remaining": n, "msg_id_expires_in": s}}`；`msg_id` 在拟人延迟中过期时额外给 `hint`（缩短延迟/放弃/主动消息）
- 等待：`{"ok": true, "status": "waited", "waited_ms": ...}`

**审核语义（当前实现对照）**

- 现状：`audit_output` 在管线里返回 bool；拦截时由 runner 用 `finish_func(cfg.output_audit_fail_message)` 发送替代文案（默认 `(filtered)`，为空则静默）；审核服务异常时 **fail-open**（放行原文）。
- 迁移后（已定）：审核跟随 reply 工具，事件系统上 `fail_closed`——拦截 → 发替代文案（**保持 `(filtered)`，它是有意设计的梗/简写**）并返回 `audit_blocked`；服务异常 → **不发送** + 告警（可配置回退 fail-open）。同一轮允许重写 1 次，两次拦截只发一次替代文案。

**故障矩阵（草案）**

| 场景 | 用户可见 | 记忆/历史 | 处理 |
|---|---|---|---|
| LLM 调用失败/超时（发言前） | 静默 | 仅保留用户消息，不写 assistant | 告警 |
| reply 工具发送失败（确定未发出） | 静默或模型重试 | 未发送不提交 assistant | 返回结构化错误；session 记录重试次数 |
| 发送结果未知（超时/连接中断） | 可能静默 | 标记 `ambiguous`，不自动重试 | 告警；由模型/会话决定是否再发（防重复） |
| 审核拦截 | 收到替代文案（或静默） | 不写 assistant | 返回 `audit_blocked`；同一轮允许模型重写（重写再审核，次数受限） |
| 审核服务异常 | 建议静默 | 不写 assistant | fail-closed + 告警（可配置回退） |
| 拟人延迟耗尽 `msg_id` 配额/有效期 | 静默或改主动消息 | 未成发送不作数 | 返回 `send_failed` + hint |
| 服务重启 | 按快照恢复/可能漏消息 | 快照恢复上下文，未完成发送标记 lost | 注入重启前后时间说明 |

**已定**：①审核服务异常 fail-closed；②替代文案保持 `(filtered)`（有意设计，不改）；③拦截后允许同一轮重写 1 次、两次拦截只发一次替代文案；④投递未知不自动重试，允许模型再发一次并限次；⑤重启快照中未完成发送直接丢弃 + 注入重启说明；⑥主动消息降级默认关闭（P2 实现，需检查用户主动消息开关）；⑦审核失败**分类处理**：`transport_error`（网络/超时/限流等 API 故障）连续 N 次（默认 3）→ 熔断回 fail-open 并告警；`blocked`（内容真实不过审）不熔断、按拦截语义处理；⑧会话快照明文、按 idle 过期、属文件化短期记忆；⑨事件总线最小内核前置且接口可扩展；⑩P0 灰度=管理员私聊。

---

## 二、上下文范式与插件树（ADR-0019）— P0–P5 分期实施

> **决策依据**：[ADR-0019: 上下文范式与插件树](archive/adr/0019-context-paradigm-and-plugin-tree.md)
> （理论来源：论文 *A Programming Paradigm for Spatiotemporal Composability*，arXiv 2608.25512；
> 参考实现为本机 DSH 底座的 Cordis。）
>
> **目标**：在**保证热重载能力**的前提下最大化插件系统自由度 —— 现有 **53** 个可配置开关
> （`config/fields/*.py`，口径＝名字含 `ENABLE` 的布尔字段，已核实 53/53 全部接线、0 死配置；
> 详见 ADR-0019 §Context 的计数口径）全部组件化；组件的加载、运行、调用、卸载、换件顺序
> 按 ADR-0019 §D6 专门设计。

### 2.1 P0 — Context / Service / Effect 内核（不动 53 开关）

- [ ] `core/context/`：`Context`（`get/provide/on/effect/tool/isolate`，**不做 `__getattr__` 魔法**）
- [ ] `ServiceRegistry` 升级：单源约束（重复注册 → 抛错并使该组件 FAILED）、provider 身份 epoch、依赖解析只认 ACTIVE
- [ ] `effect scope`：包装器在 body 前登记、严格 LIFO、部分失败回滚已收集项、dispose 后建 effect 抛 `InactiveEffect`
- [ ] `_SERVICE_TABLE`（`core/init_modules.py`）升级为 fiber（6 态状态机 + 编排队列串行化 transition）
- **验收**：现有测试全绿；新增 LIFO/回滚/冲突/失效四类单测；基准确认"无组件时额外开销 ≈ 0"

### 2.2 P1 — 声明式组件树与 51 字段投影

- [ ] 树 schema（`id`/`name`/`config`/`disabled`/`group`/`inject`）+ 补丁层 + 四条更新路径（config 活更新 / 结构性重导入 / disabled 只 dispose / 无 diff no-op）
- [ ] 由 53 个字段**生成**树并**双向一致性校验**（不一致即报错）；WebUI 配置页与 `config/presets/*` 映射到树
- [ ] 开关三分类落地：存在性（21，含工具 10）→ `disabled`；组件内配置（22）→ 条目 `config`；工具 → 每工具一条目
- **验收**：树是现有开关状态的忠实投影；禁用某组件后其依赖者自动去激活且无报错；改一个配置类开关只重启该组件

### 2.3 P2 — 事件总线取代固定钩子（含"细粒度控制对话"）

- [ ] 复用 `core/dispatcher.py`（已有 `priority`/`block`），补齐 `waterfall`（可否决）、`prepend`、派发快照、**监听器随 fiber 自动释放**
- [ ] 把现有 5 钩子（`core/plugins/base.py`）与细粒度钩子清单统一为**事件名**；接入**直答路径与整条管线**（现状只在 Agent 路径生效）
- [ ] 失败策略：默认 fail-open；审核/权限/审批类事件声明 `fail_closed`；可否决类事件必须审计
- **验收**：同一组件用同一套 API 订阅两侧事件；否决一次工具调用并被审计；卸载后监听器零残留

### 2.4 P3 — HMR（模块级热重载）

- [ ] 变更分类 → accepted 集合（`sys.modules` 子图 + `__file__` 归属）→ **先全部 import 成功** → 逐个 dispose+重建（继承旧 config/旧 entry）→ 失败整体回滚
- [ ] 配置 watcher：debounce + 单飞（dirty/running），失败只告警不阻断
- [ ] `register_cache_cleaner()` 降级为逃生舱（一个版本周期后删除）
- [ ] 观测事件：`plugin/status`、`service/changed`、`loader/entry-init`、`hmr/reload`、`hmr/config-update-failed`
- **验收**：改一个组件源码 → 只该组件重载、其他 fiber 身份不变；导入/apply 失败 → 旧代码继续服务且失败可见；重载期在途对话不中断

### 2.5 P4 — 53 个组件分批迁移并删除 `ENABLE_*`

| 批次 | 组件 | 说明 |
|---|---|---|
| 4.1 | 工具 10 个（含兼容别名） | `ctx.tool()` 注册即 effect：工具动态进出工具表从此免费 |
| 4.2 | 管线/安全 7 个 | 审核/安全扫描/自动黑名单/消息聚集/引用与转发解析 → 事件 + 条目 |
| 4.3 | 记忆 12 个 | 12 个开关收敛为**一个 memory 组的 config**（开关 ≠ 组件） |
| 4.4 | LLM/缓存 7 个 | 含 `ENABLE_CACHE_MONITOR/HIT_WARNING`、effort 相关的查询改写/AI 检索 |
| 4.5 | 交互/限流/适配器 5+ | 戳一戳、表情收集/学习、限流、微信桥接（`disabled: !!expr` 平台表达式） |

- **验收（每批）**：该批开关全部由树驱动；批内组件可单独禁/启用且不破坏他人；WebUI 与树一致；删除对应字段与预设条目

### 2.6 P5 — 会话级隔离与"约定启用"

- [ ] `isolate` realm 升级为一等公民；或按"仅消费不提供"的组件多实例（论文限制：有 provision 的组件同时只能有一个 fiber）
- [ ] 激活入口：前缀命令（特权组件限管理员）→ 对话协商（`request_plugin` 工具 + 确定性确认流程）→ WebUI 会话设置
- [ ] 激活变更**只在对话的下一轮边界提交**（复用 `pipeline/manager.py` 的 per-conversation 锁）
- **验收**：两会话激活互不干扰；TTL 过期自动失效；前缀缓存影响符合声明

### 2.7 迁移期纪律（防双轨失控）

- [ ] 双轨一致性校验随 CI 跑；发现不一致即阻断
- [ ] 双轨任期上限：P4 结束即删除全部 `ENABLE_*` 与预设中的对应项
- [ ] 界外位置清单（LLM/HTTP/已发送消息/SQLite 追加）写入文档，明确"热重载不回滚 + 补偿策略"（ADR-0019 §D8）

### 2.8 随本 ADR 一并清理的存量项

- [x] ~~移除 `MessageContext.check_rate_limit` 与 `_is_rate_limited`~~（2026-11-14 已移除；`wait_rate_limit` 成为唯一限流入口，4 个测试文件的原断言改写为「等待配额」语义）
- [x] ~~`_strip_internal_fields` 未剥离 `_plugin_meta`~~（2026-09-15 已修）
- [x] ~~`ENABLE_MEME_DECISION` 死配置~~（2026-09-15 已删）

---

## 三、Numen Proxy — Minecraft AI 代理入口（未实施）

为 Minecraft Numen Mod 提供 OpenAI 兼容的 LLM 代理端点，Jstart 作为中间层完成**认证 → 限流 → 记忆注入 → 上游透传**。
完整设计方案（配置字段 / TokenBucket 限流 / Session 级记忆去重 / SSE 流式透传 / 文件清单与实施步骤）已归档至
[docs/archive/numen-proxy-design.md](archive/numen-proxy-design.md)，排期实施时从归档提取。

---

## 四、NapCat WebUI 借鉴 — P4 待办与决策记录

> **结论先行**：不迁移 HeroUI / Redux / Tailwind，仅借鉴"可独立抽取的组件 + 工程化模式"，
> 全部与现有 Ant Design + 后端驱动配置（`/api/config/` sections/items）体系兼容。

### 4.1 P4 — 其他可借鉴（按需，暂不排期）

| 要素 | 参考 | 说明 |
|------|------|------|
| 镜像源选择器 | [mirror_selector_modal.tsx](https://github.com/NapNeko/NapCatQQ/blob/main/packages/napcat-webui-frontend/src/components/mirror_selector_modal.tsx) | APK 分发 / 依赖下载 / LLM provider 切换场景 |
| 富文本聊天输入 | [chat_input/](https://github.com/NapNeko/NapCatQQ/tree/main/packages/napcat-webui-frontend/src/components/chat_input)（Quill + 9 种插入组件 + 自定义 blot） | 仅当需要聊天消息管理界面时再考虑 |

### 4.2 明确不借鉴（决策记录）

| 特性 | 排除原因 |
|------|----------|
| HeroUI 整套组件库 | 与 AntD 体系重复，迁移成本 > 收益 |
| Redux Toolkit | 仅设置页做事务化钩子即可，不引入全局状态管理 |
| QQ 扫码登录全流程 | NapCat 扫腾讯 QQ 码（机器人账号体系），本项目是"扫桌面端 WebUI 二维码"，仅参考其轮询状态机 / 二维码过期刷新 |
| typebox / zod 双轨校验 | 本项目后端 pydantic 已承担运行时校验 |
| @dnd-kit 拖拽排序 | 无强需求场景（表情包排序当前用普通列表即可） |

---

## 五、data/tool-results/ 生命周期 ✅ 已实施（2026-11-14）

> **原问题**（2026-08 审查）：`agent_compaction._micro_compact` 把过期工具结果落盘到
> `data/tool-results/{conversation_id}/call_*.json`，但**既无回读入口也无清理机制**——
> 磁盘随对话量线性增长，且工具结果明文长期滞留。

**已落地（方案 1 + 方案 3 合并）**：

- 落盘/回读/清理收敛到单一模块 [`utils/text/tool_result_store.py`](../utils/text/tool_result_store.py)：
  `write_result` / `read_result`（越界路径与非法后缀一律 ValueError）/ `prune` / 节流的 `maybe_prune`。
- 新增内置工具 `read_tool_result`（[`core/tools/read_tool_result.py`](../core/tools/read_tool_result.py)），
  按占位符里的路径读回全文，默认截断 20000 字符，路径必须落在 `data/tool-results/` 内。
- 清理策略：TTL + 总量双限（`DEFAULT_RETENTION_DAYS=7`、`DEFAULT_MAX_TOTAL_BYTES=200MB`），
  每次落盘后触发、`PRUNE_MIN_INTERVAL_SECONDS=3600` 节流，先删过期再按最旧优先删到达标。
- `AgentCompactionMixin._write_tool_result_file` 改为委托 store，预览末尾提示模型可调用 `read_tool_result`。

**遗留（需人工在仓库外执行）**：
- 生产目录中残留的测试垃圾 `data/tool-results/conv_test/`、`data/tool-results/test_cid/`
  （会话沙箱不允许删除 `data/` 下内容，下次在普通终端执行 `rm -rf` 即可，7 天后也会被 prune 自动清掉）。
- 旧版 JSON 缓存遗留 `data/oni_wiki_cache.json`（markdown 数据库重构已移除该机制，文件无读者，可删）。
- [x] ~~`utils/text/content_compressor.py` 的 `PipelineCompressor`~~
  （2026-11-14 已整套删除：生产零调用、自带第二套无人管理的 `.txt` 落盘；
  工具输出压缩统一由 [`utils/text/rtk_filter.py`](../utils/text/rtk_filter.py) 的 `rtk_filter` 承担）
