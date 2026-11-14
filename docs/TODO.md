# TODO

> **维护说明**：已完成事项已从本文档移除（历史见 git 提交历史与 `docs/archive/`）。
> 顺位约定：新事项置顶为「一」，既有事项依次后延，编号随之重排。

## 一、上下文范式与插件树（ADR-0019）— P0–P5 分期实施

> **决策依据**：[ADR-0019: 上下文范式与插件树](archive/adr/0019-context-paradigm-and-plugin-tree.md)
> （理论来源：论文 *A Programming Paradigm for Spatiotemporal Composability*，arXiv 2608.25512；
> 参考实现为本机 DSH 底座的 Cordis。）
>
> **目标**：在**保证热重载能力**的前提下最大化插件系统自由度 —— 现有 **53** 个可配置开关
> （`config/fields/*.py`，口径＝名字含 `ENABLE` 的布尔字段，已核实 53/53 全部接线、0 死配置；
> 详见 ADR-0019 §Context 的计数口径）全部组件化；组件的加载、运行、调用、卸载、换件顺序
> 按 ADR-0019 §D6 专门设计。

### 1.1 P0 — Context / Service / Effect 内核（不动 53 开关）

- [ ] `core/context/`：`Context`（`get/provide/on/effect/tool/isolate`，**不做 `__getattr__` 魔法**）
- [ ] `ServiceRegistry` 升级：单源约束（重复注册 → 抛错并使该组件 FAILED）、provider 身份 epoch、依赖解析只认 ACTIVE
- [ ] `effect scope`：包装器在 body 前登记、严格 LIFO、部分失败回滚已收集项、dispose 后建 effect 抛 `InactiveEffect`
- [ ] `_SERVICE_TABLE`（`core/init_modules.py`）升级为 fiber（6 态状态机 + 编排队列串行化 transition）
- **验收**：现有测试全绿；新增 LIFO/回滚/冲突/失效四类单测；基准确认"无组件时额外开销 ≈ 0"

### 1.2 P1 — 声明式组件树与 51 字段投影

- [ ] 树 schema（`id`/`name`/`config`/`disabled`/`group`/`inject`）+ 补丁层 + 四条更新路径（config 活更新 / 结构性重导入 / disabled 只 dispose / 无 diff no-op）
- [ ] 由 53 个字段**生成**树并**双向一致性校验**（不一致即报错）；WebUI 配置页与 `config/presets/*` 映射到树
- [ ] 开关三分类落地：存在性（21，含工具 10）→ `disabled`；组件内配置（22）→ 条目 `config`；工具 → 每工具一条目
- **验收**：树是现有开关状态的忠实投影；禁用某组件后其依赖者自动去激活且无报错；改一个配置类开关只重启该组件

### 1.3 P2 — 事件总线取代固定钩子（含"细粒度控制对话"）

- [ ] 复用 `core/dispatcher.py`（已有 `priority`/`block`），补齐 `waterfall`（可否决）、`prepend`、派发快照、**监听器随 fiber 自动释放**
- [ ] 把现有 5 钩子（`core/plugins/base.py`）与细粒度钩子清单统一为**事件名**；接入**直答路径与整条管线**（现状只在 Agent 路径生效）
- [ ] 失败策略：默认 fail-open；审核/权限/审批类事件声明 `fail_closed`；可否决类事件必须审计
- **验收**：同一组件用同一套 API 订阅两侧事件；否决一次工具调用并被审计；卸载后监听器零残留

### 1.4 P3 — HMR（模块级热重载）

- [ ] 变更分类 → accepted 集合（`sys.modules` 子图 + `__file__` 归属）→ **先全部 import 成功** → 逐个 dispose+重建（继承旧 config/旧 entry）→ 失败整体回滚
- [ ] 配置 watcher：debounce + 单飞（dirty/running），失败只告警不阻断
- [ ] `register_cache_cleaner()` 降级为逃生舱（一个版本周期后删除）
- [ ] 观测事件：`plugin/status`、`service/changed`、`loader/entry-init`、`hmr/reload`、`hmr/config-update-failed`
- **验收**：改一个组件源码 → 只该组件重载、其他 fiber 身份不变；导入/apply 失败 → 旧代码继续服务且失败可见；重载期在途对话不中断

### 1.5 P4 — 53 个组件分批迁移并删除 `ENABLE_*`

| 批次 | 组件 | 说明 |
|---|---|---|
| 4.1 | 工具 10 个（含兼容别名） | `ctx.tool()` 注册即 effect：工具动态进出工具表从此免费 |
| 4.2 | 管线/安全 7 个 | 审核/安全扫描/自动黑名单/消息聚集/引用与转发解析 → 事件 + 条目 |
| 4.3 | 记忆 12 个 | 12 个开关收敛为**一个 memory 组的 config**（开关 ≠ 组件） |
| 4.4 | LLM/缓存 7 个 | 含 `ENABLE_CACHE_MONITOR/HIT_WARNING`、effort 相关的查询改写/AI 检索 |
| 4.5 | 交互/限流/适配器 5+ | 戳一戳、表情收集/学习、限流、微信桥接（`disabled: !!expr` 平台表达式） |

- **验收（每批）**：该批开关全部由树驱动；批内组件可单独禁/启用且不破坏他人；WebUI 与树一致；删除对应字段与预设条目

### 1.6 P5 — 会话级隔离与"约定启用"

- [ ] `isolate` realm 升级为一等公民；或按"仅消费不提供"的组件多实例（论文限制：有 provision 的组件同时只能有一个 fiber）
- [ ] 激活入口：前缀命令（特权组件限管理员）→ 对话协商（`request_plugin` 工具 + 确定性确认流程）→ WebUI 会话设置
- [ ] 激活变更**只在对话的下一轮边界提交**（复用 `pipeline/manager.py` 的 per-conversation 锁）
- **验收**：两会话激活互不干扰；TTL 过期自动失效；前缀缓存影响符合声明

### 1.7 迁移期纪律（防双轨失控）

- [ ] 双轨一致性校验随 CI 跑；发现不一致即阻断
- [ ] 双轨任期上限：P4 结束即删除全部 `ENABLE_*` 与预设中的对应项
- [ ] 界外位置清单（LLM/HTTP/已发送消息/SQLite 追加）写入文档，明确"热重载不回滚 + 补偿策略"（ADR-0019 §D8）

### 1.8 随本 ADR 一并清理的存量项

- [ ] 移除 `MessageContext.check_rate_limit`（`pipeline/message_context.py:407`）与 `_is_rate_limited`（`utils/throttle` 之外仅它写入）：被 `wait_rate_limit` 取代，但被 6 个测试文件约 10 处调用，需单独一次改动并同步改写断言（硬拒绝 → 阻塞等待语义）
- [x] ~~`_strip_internal_fields` 未剥离 `_plugin_meta`~~（2026-09-15 已修）
- [x] ~~`ENABLE_MEME_DECISION` 死配置~~（2026-09-15 已删）

---

## 二、Numen Proxy — Minecraft AI 代理入口（未实施）

为 Minecraft Numen Mod 提供 OpenAI 兼容的 LLM 代理端点，Jstart 作为中间层完成**认证 → 限流 → 记忆注入 → 上游透传**。
完整设计方案（配置字段 / TokenBucket 限流 / Session 级记忆去重 / SSE 流式透传 / 文件清单与实施步骤）已归档至
[docs/archive/numen-proxy-design.md](archive/numen-proxy-design.md)，排期实施时从归档提取。

---

## 三、NapCat WebUI 借鉴 — P4 待办与决策记录

> **结论先行**：不迁移 HeroUI / Redux / Tailwind，仅借鉴"可独立抽取的组件 + 工程化模式"，
> 全部与现有 Ant Design + 后端驱动配置（`/api/config/` sections/items）体系兼容。

### 3.1 P4 — 其他可借鉴（按需，暂不排期）

| 要素 | 参考 | 说明 |
|------|------|------|
| 镜像源选择器 | [mirror_selector_modal.tsx](https://github.com/NapNeko/NapCatQQ/blob/main/packages/napcat-webui-frontend/src/components/mirror_selector_modal.tsx) | APK 分发 / 依赖下载 / LLM provider 切换场景 |
| 富文本聊天输入 | [chat_input/](https://github.com/NapNeko/NapCatQQ/tree/main/packages/napcat-webui-frontend/src/components/chat_input)（Quill + 9 种插入组件 + 自定义 blot） | 仅当需要聊天消息管理界面时再考虑 |

### 3.2 明确不借鉴（决策记录）

| 特性 | 排除原因 |
|------|----------|
| HeroUI 整套组件库 | 与 AntD 体系重复，迁移成本 > 收益 |
| Redux Toolkit | 仅设置页做事务化钩子即可，不引入全局状态管理 |
| QQ 扫码登录全流程 | NapCat 扫腾讯 QQ 码（机器人账号体系），本项目是"扫桌面端 WebUI 二维码"，仅参考其轮询状态机 / 二维码过期刷新 |
| typebox / zod 双轨校验 | 本项目后端 pydantic 已承担运行时校验 |
| @dnd-kit 拖拽排序 | 无强需求场景（表情包排序当前用普通列表即可） |

---

## 四、data/tool-results/ 生命周期 ✅ 已实施（2026-11-14）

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
- 观察项：[`utils/text/content_compressor.py`](../utils/text/content_compressor.py) 的 `PipelineCompressor`
  另有一套 `.txt` 落盘（`compress_with_marker` → `data/tool-results/content_*.txt`），目前**生产零调用**（仅测试使用），
  未纳入 store 的 TTL；若将来接入 Agent 路径，应改用 `write_result` 而不是另写一份。
