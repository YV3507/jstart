# 架构设计文档

> 本文档是 Jstart 整体架构、核心组件、数据流与关键设计决策的权威说明，面向二次开发与维护。
> 阅读建议：新读者从 [一、概述](#一概述) 开始，按目录顺序阅读；已熟悉系统的开发者可直接跳到感兴趣的小节。
> 扩展类指南见独立文档：[二次开发指南](dev-guide.md)、[插件开发指南](plugin-development.md)、[生产部署与运维](deployment.md)。

## 目录

- [一、概述](#一概述)
- [二、后端架构](#二后端架构)
  - [2.1 分层设计](#21-分层设计)
  - [2.2 服务定位器模式](#22-服务定位器模式)
  - [2.3 消息处理流程](#23-消息处理流程)
  - [2.3.1 Pipeline 事务性回滚](#231-pipeline-事务性回滚)
  - [2.4 配置管理与热重载](#24-配置管理与热重载)
  - [2.5 安全体系](#25-安全体系)
  - [2.6 Agent 工具调用](#26-agent-工具调用)
  - [2.6.1 插件系统（运行时钩子）](#261-插件系统运行时钩子)
  - [2.7 限流与重试](#27-限流与重试)
  - [2.8 字段可见性系统](#28-字段可见性系统)
  - [2.9 日志架构](#29-日志架构)
  - [2.10 熔断器](#210-熔断器)
- [三、前端架构](#三前端架构)
- [四、数据持久化](#四数据持久化)
  - [4.1 长期记忆（门面模式 + 双后端）](#41-长期记忆门面模式--双后端)
  - [4.2 表情包 (SQLite)](#42-表情包-sqlite)
  - [4.3 配置持久化 (JSON)](#43-配置持久化-json)
- [五、部署架构](#五部署架构)
- [六、扩展指南](#六扩展指南)
- [七、全局状态管理](#七全局状态管理)
- [八、架构设计决策（ADR）](#八架构设计决策adr)
- [附 A：启动生命周期与状态机](#附-a启动生命周期与状态机)
- [附 B：并发与异步模型](#附-b并发与异步模型)

---

## 一、概述

Jstart 采用**协议前置（Protocol-First）+ 前后端分离 + 分层服务化**的架构：

- **协议层**（`base/`）：定义协议无关的抽象（`MessageEvent`、`BotProtocol`、`IncomingMessage`、`OutgoingMessage`），使所有业务逻辑与具体通信协议解耦。
- **适配器层**（`adapters/`）：存放各协议的实现（当前内置 `onebot_v11/`、`wechat/` 和 `qqbot/`），负责将平台原生事件/API 转换为协议抽象；平台身份统一为命名空间字符串。
- **后端**：核心业务逻辑（LLM、记忆、审核等）完全依赖协议抽象，通过**服务定位器模式**管理服务实例，通过 `MessageContext` + 处理步骤管道串联完整生命周期。
- **管理面**：基于 FastAPI 的 WebUI 子应用，通过 RESTful API 提供管理界面（可选 SPA 前端）。

这种设计的核心优势：

- **零协议耦合**：添加新平台（Telegram、Discord、Minecraft 等）只需编写新的适配器，无需修改任何业务代码。
- **可测试性**：所有业务逻辑可 mock 几个抽象接口完成测试，无需启动完整的协议栈。
- **渐进式迁移**：现有 NoneBot2 事件处理器可直接在入口处增补一行协议转换代码，逐步过渡。

整体技术栈与部署示意：

```mermaid
graph LR
    subgraph Platform[外部平台]
        A["QQ (NapCat / LLOneBot)"]
        A2["微信"]
        A4["QQ 官方机器人"]
        A3["Telegram / Discord / ... (未来)"]
    end
    subgraph Adapters[适配器层]
        B["adapters/onebot_v11/"]
        B2["adapters/wechat/"]
        B4["adapters/qqbot/"]
        B3["adapters/telegram/ (未来)"]
    end
    subgraph Core[核心引擎]
        C["base/ 协议抽象"]
        D["pipeline/runner.py 管线编排 + MessageContext 步骤容器"]
        D1["pipeline/steps/"]
        DP["core/dispatcher.py 事件注册中心"]
        EB["core/event_bindings.py NoneBot 绑定薄层"]
        E["业务服务层 (core/services/)"]
        T["Agent 工具层 (core/tools/)"]
        F["FastAPI WebUI + 可选 SPA 前端"]
        H["commands/ 命令系统 (纯函数)"]
        I["handlers/ 事件处理器 (纯函数)"]
    end
    subgraph Infra[基础设施]
        J["utils/ (限流/熔断/网络/缓存/媒体)"]
        K["config/ 配置管理 + 预设"]
    end
    subgraph Storage[持久化]
        L["文件记忆 (SQLite FTS5)"]
        M["ChromaDB 向量库"]
    end
    A --> B
    A2 --> B2
    A4 --> B4
    A3 --> B3
    B --> C
    B2 --> C
    B3 --> C
    C --> D
    C --> DP
    DP --> EB
    EB --> H
    EB --> I
    D --> D1
    D1 --> E
    E --> T
    E --> L
    E --> M
    H --> E
    I --> E
    F --> E
    E -- "LLM APIs" --> N[外部 AI 服务]
    J --> D
    J --> E
    K --> E
```

---

## 二、后端架构

### 2.1 分层设计

后端遵循清晰的分层结构，自上而下依次为：

| 层级 | 目录/模块 | 职责 |
|------|-----------|------|
| **协议层** | `base/` (message.py, events.py, bot_protocol.py) | 协议无关的抽象定义：消息模型、事件模型、Bot 接口 |
| **适配器层** | `adapters/` | 将各平台协议转换为协议抽象（当前：OneBot V11、微信、QQ 官方机器人）。通过 `adapters.ProtocolAdapter` 接口 + `register_adapter()/create_adapter()` 工厂注册、`set_adapter()/get_adapter()` 注入，核心入口不硬编码具体适配器（`PROTOCOL_ADAPTER` 配置选择） |
| **表现层** | `handlers/`, `commands/` | **纯函数**，接收协议无关的 `MessageEvent`，解析参数，委托给应用层处理。与 NoneBot 零耦合 |
| **绑定层** | `core/dispatcher.py`, `core/event_bindings.py` | 事件注册中心 + NoneBot 绑定薄层。将纯函数 handler 注册到 NoneBot matcher |
| **运行时层** | `core/runtime.py` | NoneBot2 运行时封装，管理初始化/适配器注册/生命周期钩子/事件循环。`Application` 以组合方式委托，不直接依赖 NoneBot |
| **应用层** | `core/services/`, `pipeline/runner.py`, `pipeline/message_context.py` | 实现业务逻辑，协调服务与工具（runner.py 编排 12 步管线，MessageContext 提供步骤方法） |
| **配置层** | `core/config_view.py`, `base/config_view_base.py`, `base/configurable.py` | ConfigView 依赖注入中枢：21 个导出 ConfigView + 1 个未导出共享基类（定义在 `base/config_views/service_configs.py` 和 `system_configs.py` 中，`_FIELD_NAMES` 风格）+ Configurable 混入类（5 个服务类统一 _get_cfg()） |
| **工具层** | `core/tools/`（每文件一个 agent 可调用工具）、`base/tool_base.py`（框架：`BaseTool`/`ToolRegistry`）、`utils/prompts.py`、`utils/infra/decorators.py` | Agent 工具（工具框架在 base/，纯工具在 core/tools/）+ PromptRegistry 分层提示词 + 纯函数权限检查（`check_admin` / `check_whitelist`）|
| **基础设施层** | `base/`, `utils/` 各模块 | 对外部 API、数据库、向量存储的封装。`base/` 为纯基础设施包，零外部依赖（服务定位器、ConfigView 基类、Protocol 接口、协议抽象） |

### 2.2 服务定位器模式

> **迁移中（[ADR-0019](archive/adr/0019-context-paradigm-and-plugin-tree.md)）**：组件将**声明依赖**
> （coeffect）并由运行时在依赖齐备时激活；同一键**只能有一个 provider**（单源），依赖解析以 provider
> 身份参与重算；`isolate` 升级为一等 realm 语义。`Services.xxx()` 降级为 `ctx.get(...)` 的兼容糖。

所有核心服务（LLM、Memory、OCR、Audit、Meme、ImageCaption、Agent）均通过全局单例 `ServiceRegistry` 管理。

类型化的访问器（`Services.llm()`、`Services.require_llm()` 等）和进阶 API（`typed_get`、`isolate` 上下文管理器）定义详见 [`base/service_registry.py`](../base/service_registry.py)。

这种模式的优势：

- **解耦**：服务消费者与具体实现分离，方便替换（如 Mock 服务）。
- **热重载友好**：`/重载服务` 时清空注册表、关闭旧服务、重新初始化即可。
- **类型安全**：类型化访问器提供 IDE 自动补全和静态类型检查。

### 2.3 消息处理流程

一条群消息的完整处理时序如下：

```mermaid
sequenceDiagram
    participant User as QQ 用户
    participant OneBot as OneBot 实现
    participant NB as NoneBot (Handler)
    participant Adapter as 适配器层
    participant Ctx as MessageContext
    participant Parser as 消息解析器
    participant Rate as 限流模块
    participant Media as 图片处理 (OCR/描述)
    participant Audit as 审核服务
    participant Security as 上下文安全扫描 (LLM)
    participant Memory as 长期记忆 (SQLite FTS5 / 可选 ChromaDB)
    participant LLM as 大语言模型 / 自适应路由
    participant Agent as Agent 服务
    participant Tool as 工具 (搜索/Wiki)
    participant Meme as 表情包服务
    participant Manager as 短期上下文管理 (pipeline/manager.py)

    User->>OneBot: 发送消息 (可能含图片/引用)
    OneBot->>NB: 推送 MessageEvent
    NB->>NB: 消息去重 / 命令过滤
    Note over NB,Adapter: 协议前置转换
    NB->>Adapter: message_event_from_onebot()
    Adapter-->>NB: BaseMessageEvent + BotAdapter
    NB->>Ctx: 创建 MessageContext.from_base()
    Ctx->>Ctx: 调用 initialize()
    Ctx->>Ctx: 通过 BotProtocol.get_self_info() 获取昵称
    Note over Ctx: ⚡ 引用/转发解析启动为后台任务，在 build_final_text 前 await
    Note over NB,Ctx: 消息语义聚集 (P1): 短时间连续消息聚合成一条处理（必须在权限检查之前）
    NB->>Ctx: _message_aggregator.push(text)
    alt 等待更多消息（超时内）
        Ctx-->>NB: 跳过整条管线
        NB-->>OneBot: 不回复
    else 聚集完成
        Ctx->>Ctx: 用聚合文本覆盖 user_text
    end
    NB->>Ctx: check_permission()
    Ctx-->>NB: 权限结果 (群白名单/私聊名单模式)
    alt 无权限
        NB-->>OneBot: 忽略
    end
    NB->>Ctx: wait_rate_limit()
    Ctx->>Rate: 等待限流配额（阻塞直到窗口内有可用配额，不吞消息）
    Rate-->>Ctx: 配额放行
    NB->>Ctx: extract_images()
    Ctx->>Media: 下载消息中的图片
    Media-->>Ctx: 图片二进制数据
    NB->>Ctx: process_images()
    Ctx->>Media: 并发: OCR + 图像描述
    Media-->>Ctx: OCR 文本 & 描述列表
    Ctx->>Ctx: build_final_text (await 引用解析 + 拼接用户文本+OCR+描述)
    NB->>Ctx: audit_input()
    Ctx->>Audit: 输入文本审核
    Audit-->>Ctx: 审核结果
    alt 审核不通过
        Ctx-->>NB: 拒绝回复
        NB-->>OneBot: 发送拒绝消息 (可选)
    end
    NB->>Ctx: ⚡ 并行: route() + is_context_safe()
    par 并行执行 (两步独立 LLM 调用)
        Ctx->>LLM: route() — 自适应路由复杂度 & 注入检测
        LLM-->>Ctx: (complexity, effort, is_injection)
    and
        Ctx->>Security: is_context_safe() — 多轮对话安全扫描
        Security->>LLM: 分析渐进式攻击
        LLM-->>Security: 安全评估结果
        Security-->>Ctx: 是否安全
    end
    alt 检测到注入
        Note over Ctx: 取消安全扫描任务
        Ctx-->>NB: 注入拦截
        Note over Ctx: 可选: 自动黑名单计数 + 阈值判定
        NB-->>OneBot: 发送拦截消息 (可选)
    else 扫描到危险
        Note over Ctx: 可选: 自动黑名单计数 + 阈值判定
        Ctx-->>NB: 清空上下文 / 拦截
        NB-->>OneBot: 发送警告回复 (可选)
    end
    NB->>Ctx: generate_reply(use_agent, effort)
    Note over Ctx: 内部: retrieve_memories(effort) + 组装消息 + LLM 调用
    Note over Ctx,Memory: retrieve_memories 根据 effort 和 enable_ai_retrieval 选择检索策略
    alt effort=low: 简单 FTS5 检索
        Ctx->>Memory: search_adaptive(top_k=2)
    else effort=medium/high + AI 检索启用
        Ctx->>Memory: AIRetrievalGateway — 多维查询生成 + AI 相关性过滤
        Ctx->>Memory: 记忆缺失检测 → 补充检索（gap detection）
    else effort=medium/high + 仅 FTS5
        Ctx->>Memory: search_adaptive (多路召回: time/importance/relevance)
        note over Ctx,Memory: effort=high 时启用迭代检索: 检索→LLM判断→补充 query→再检索
    end
    alt 普通对话模式
        Ctx->>LLM: 组装系统提示+记忆+上下文+用户消息
        LLM-->>Ctx: 模型回复
    else Agent 模式
        Ctx->>Agent: 启动 Agent 循环 (初始消息 = 当前全局 history 快照的本地副本)
        loop 工具调用
            Agent->>LLM: 调用 (带工具列表)
            LLM-->>Agent: 请求调用工具
            Agent->>Tool: 执行工具 (search_memory / web_search / query_oni_wiki / fetch_url)
            Tool-->>Agent: 工具结果
            Agent->>LLM: 继续对话 (含工具结果)
        end
        LLM-->>Agent: 最终回答
        Note over Agent: ⚠ 不写全局 agent_history
        Agent-->>Ctx: 回复文本 + 本地 pending_history
    end
    Note over Ctx: ⚡ Mermaid 渲染: 仅标记 [mermaid:UUID]，后台异步渲染不阻塞
    NB->>Ctx: audit_output()
    Ctx->>Audit: 输出文本审核
    Audit-->>Ctx: 审核结果
    alt 审核不通过
        Ctx-->>NB: 替换为安全回复
    end
    NB->>Ctx: send_reply()
    Ctx->>Ctx: split_meme_segments() 按标签切分回复文本
    loop 每个片段
        alt 文本片段
            Ctx->>Ctx: 保留文本
        else [表情:标签] 片段
            Ctx->>Ctx: resolve_meme_tag() 回退链解析
            alt 1-本地图片
                Ctx->>Meme: get_meme_by_tag_fuzzy()
                Meme-->>Ctx: 图片路径
            else 2-商城表情
                Ctx->>Ctx: _TAG_MFACE_MAP 命中 → mface
            else 3-QQ小黄豆
                Ctx->>Ctx: _TAG_FACE_ID_MAP 命中 → face
            else 4-emoji
                Ctx->>Ctx: _TAG_EMOJI_MAP 命中 → text(emoji)
            else 5-静默
                Ctx->>Ctx: 无匹配 → 跳过
            end
        end
    end
    Ctx-->>NB: 按序交替发送文本/图片消息
    NB->>OneBot: 调用 send_msg / send_forward_msg
    OneBot->>User: 显示回复（文本与表情交替）
    Note over Ctx: ⚡ store_memories 在 send_reply 后异步执行，不阻塞用户
    alt Agent 模式且有 pending_history
        NB->>Manager: commit_agent_history()
        Manager->>Manager: per-conversation 锁 → append 本轮 [user_msg, assistant_reply]
        Manager-->>NB: 完成
    end
```

> **关键约定**
>
> - **机器人昵称**：通过 `BotProtocol.get_self_info()` 获取。空昵称 fallback 为 `"小叽"`；获取失败（网络异常或 API 不支持）fallback 为 `"Bot"`，合并转发消息时使用此名称作为发送者。
> - **并发安全与异步延迟**：Agent 历史采用延迟提交（本地副本 → `commit_agent_history()` 的 per-conversation 锁 append；上下文条目缺失时——空闲过期 / 热重载清缓存 / LRU 清理——惰性重建最小条目并写入本轮历史，不丢弃），管线在引用解析、路由+安全扫描、Mermaid 渲染、记忆存储四处执行异步延迟优化。并发锁协议（全局 `context_lock` → per-conversation 锁的双层顺序、`is_context_safe()`/`get_agent_history()`/`get_compressed_session()` 的锁保护模式、`.get()` 安全访问、reset 原子清理、`_enhance_task` 生命周期、fire-and-forget 异常处理）的完整规范定义在 [`pipeline/message_context.py`](../pipeline/message_context.py) 源码注释中。
> - **数据容器拆分**：重构后 `MessageContext` 的纯数据承载职责已提取到 [`pipeline/message_context_data.py`](../pipeline/message_context_data.py) 的 `MessageContextData` 类。`MessageContext` 组合此类的实例作为 `data` 属性，通过属性委托暴露字段，保持外部 API 兼容。唯一构造方式：`from_base()`（协议前置模式）。
> - **事务性回滚**：`MessageContext` 支持资源跟踪和事务性回滚，详见下方 [2.3.1 Pipeline 事务性回滚](#231-pipeline-事务性回滚)。

### 2.3.1 Pipeline 事务性回滚

`MessageContext` 在三个阶段支持资源跟踪和事务性回滚：

1. **注册**：管线步骤调用 `ctx.track_resource(cleanup)` 注册异步清理回调（如释放临时文件、撤销 API 调用副作用）。
2. **回滚触发**：`handlers/message.py` 在 `RateLimitExceeded`、`OpenAIError`、`Exception` 三个异常分支中，在 `finish` 调用前执行 `await ctx.rollback()`。此外，handler 早期返回路径（权限/限流）中通过 `ctx._cancel_enhance_task()` 显式取消引用/转发解析后台任务。
3. **清理**：先取消 `_enhance_task`（避免后台任务泄漏），再按注册顺序**逆序**执行所有清理任务。

管线步骤中的使用示例见源码 [`pipeline/message_context.py`](../pipeline/message_context.py#L280-L286) 中的 `track_resource()` 方法签名及调用处。

设计保证：

- **幂等性**：多次调用 `rollback()` 安全，第二次调用时清理列表已清空。
- **单任务容错**：单个清理任务失败仅记录日志，不阻断其余任务。
- **无状态残留**：限流已改为阻塞等待（`wait_rate_limit`），不再有需要复位的 `_is_rate_limited` 标志；`rollback()` 只清理已注册资源。

### 2.3.2 Agent-only 模式与回复工具

默认管线在 `generate_reply` 生成文本、`audit_output` 审核、`send_reply` 发送。Agent-only（`ENABLE_AGENT_ONLY`，默认全量；`AGENT_ONLY_ADMIN_PRIVATE` 可回滚为仅管理员私聊）改为：`pipeline/runner.py` 在准入前 8 步之后进入 `_run_agent_only()`，由 [`core/agent_session.py`](../core/agent_session.py) 的会话层（同会话串行锁 + 有界 inbox + 快照）与 [`core/event_bus.py`](../core/event_bus.py) 的事件总线承载；Agent 通过 [`core/tools/send_reply.py`](../core/tools/send_reply.py) 发送文本（`sent` / `audit_blocked` / `send_failed` 三态），图片由 [`generate_image`](../core/tools/generate_image.py) 经 `ReplySink.send_image` 发送；同一轮文本最多一条，可在图片前或图片后发送，均未发送则静默；若模型漏调 `send_reply` 却产出了最终文本，默认由 `AGENT_ONLY_FALLBACK_SEND` 兜底把文本交回 `ReplySink` 发送，关闭后恢复严格沉默。文本审核、被动回复配额与拟人延迟在 [`core/reply_sink.py`](../core/reply_sink.py) 内统一执行；文本发送复用正常回复的 `MessageSender` 编排（Markdown 清理、表情包标签、mermaid 图片占位、长文本文字卡片降级、首段引用），与普通对话回复行为一致。图片发送经 `MessageSender` 的已解析段入口复用全局限流与发送重试，同样遵守被动回复配额和拟人延迟，但不做文本审核或正文标签解析。思考期间新消息由 `AgentSession.drain_pending()` 在 LLM 调用边界注入。P1/P2 另有 `wait` 工具、决策闸门（[`core/agent_gate.py`](../core/agent_gate.py)）与每日 token 预算（[`core/agent_budget.py`](../core/agent_budget.py)），进度见 [TODO](TODO.md)。

### 2.3.3 文字卡片降级

协议不支持合并转发（如官方 QQBot、微信）且长回复超过 `FORWARD_THRESHOLD` 时，发送器把文本与表情包合成为单张 PNG（[`utils/text/text_card.py`](../utils/text/text_card.py)）：表情包按标记位置块级插入、GIF 取首帧、按内容哈希缓存到 `data/text_card_cache/`；渲染失败或 Pillow/字体缺失时回退分段发送。

### 2.3.4 协议能力门控与命令分发

各适配器通过 `capabilities` 声明能力（`CAP_SEND_TEXT/SEND_MEDIA/SEND_POKE/EMOJI_REACTION/GROUP_SIGN/ONLINE_STATUS/...`，定义见 [`base/bot_protocol.py`](../base/bot_protocol.py)）；命令注册时声明 `required_capabilities`，由 [`core/command_dispatch.py`](../core/command_dispatch.py) 在官方 QQBot/微信等非 NoneBot 通道上统一解析与阻断（缺能力返回提示），OneBot 通道仍经 NoneBot 绑定，行为等价。详见 [commands.md](commands.md#六协议能力门控命令分发)。

### 2.3.5 身份命名空间与 Peer 来源

平台身份统一为 `{platform}:{kind}:{raw}` 字符串（[`base/identity.py`](../base/identity.py)）：`qq:u:`（OneBot）、`qqbot:u:` / `qqbot:gu:`（官方单聊/群内成员）、`qqbot:g:`（群）、`wechat:u:`（微信）。配置列表、权限、限流、记忆与 WebUI 均按归一化后的字符串比较，原始数字仅在适配器边界使用。WebUI 的「来源选择器」由 [`core/peer_activity.py`](../core/peer_activity.py) 记录每个入站事件的身份（TTL/上限/去抖落盘 `data/peer_activity.json`），[`webui/api/peers.py`](../webui/api/peers.py) 提供 `GET /api/peers` 与别名/删除/导入接口，前端在 ID 列表字段上一键添加。

### 2.4 配置管理与热重载

> **迁移中（[ADR-0019](archive/adr/0019-context-paradigm-and-plugin-tree.md)）**：53 个 `ENABLE_*` 开关将收敛为
> **声明式组件树**（条目的 `disabled` / `config`），配置预设的作用对象由「字段」扩展为「树」；
> 组件内配置变更走**活更新**（只重启该组件，不重新导入模块），结构性变更才重导入。
> 字段与树的双轨期带**双向一致性校验**。在 P1/P4 落地前，本节字段机制仍然有效。

#### 2.4.1 加载优先级与预设

配置加载优先级：系统环境变量 > `.env` 文件 > `config/settings.json`（WebUI 持久化）> `CONFIG_PRESET` 预设 > `config/fields/*.py` 默认值（注入 .env / JSON 时均不覆盖已有的系统环境变量）。

```text
[config_loader.py]
    │
    ├─ .env                   (高优先级，手动编辑)
    │
    ├─ config/settings.json   (中优先级，WebUI 写入)
    │
    ├─ config/presets/        (预设层：启动时自动应用，默认 full)
    │   ├── minimal.py        (唯一完整基底)
    │   ├── balanced.py
    │   └── full.py
    │
    └─ config/__init__.py     (低优先级，字段默认值，单一真实来源)
```

场景化配置预设存储在 `config/presets/` 目录下，采用 **Delta 架构**：`minimal` 是唯一完整基底，其余预设（`balanced`、`full`）只存相对于 `minimal` 的差异项。`config/presets/__init__.py` 的 `_merge_preset()` 在构建 `CONFIG_PRESETS` 时自动将各预设差异与基底合并，生成完整的 `suggested_overrides`。**预设于启动时自动应用到字段默认值层**（`config/__init__.py` 末尾），未设置 `CONFIG_PRESET` 时默认使用 `full`；切换预设需重启进程，任一字段仍可被 `.env` / `settings.json` / 系统环境变量单独覆盖。详见源码。

> **配置字段定义文件**：各配置项的默认值、说明、分组定义在 `config/fields/` 目录下的 **13 个文件**中（按业务域拆分）：
>
> | 文件 | 内容 |
> |------|------|
> | [`config/fields/core.py`](../config/fields/core.py) | 服务基础（host/port/log_level/command_start）+ 容器路径映射 + OneBot 适配器 |
> | [`config/fields/llm.py`](../config/fields/llm.py) | LLM 连接与模型 + Mermaid 图表渲染 + 系统提示词 + 缓存监控 |
> | [`config/fields/memory.py`](../config/fields/memory.py) | 长期记忆与 RAG + 嵌入模型 + ChromaDB + 文件记忆存储 + 检索与重排序 |
> | [`config/fields/message.py`](../config/fields/message.py) | 消息处理 + 短期上下文 + 短期摘要 + 热迁移评分 |
> | [`config/fields/webui.py`](../config/fields/webui.py) | WebUI 管理（启用/挂载路径/密钥/文档开关） |
> | [`config/fields/access.py`](../config/fields/access.py) | 管理员与白名单 + 关键词触发 |
> | [`config/fields/agent.py`](../config/fields/agent.py) | Agent 配置 + 上下文水位 + 自动压缩 + 插件系统 + 联网搜索 + 工具独立开关 |
> | [`config/fields/interaction.py`](../config/fields/interaction.py) | 互动（戳一戳）+ 表情包 |
> | [`config/fields/ratelimit.py`](../config/fields/ratelimit.py) | 用户级限流 + 全局限流 |
> | [`config/fields/security.py`](../config/fields/security.py) | 内容审核 + 智能路由与注入检测 + 上下文安全扫描 + 自动黑名单 |
> | [`config/fields/vision.py`](../config/fields/vision.py) | OCR 配置 + 图像描述与并发 |
> | [`config/fields/wechat.py`](../config/fields/wechat.py) | 微信桥接 + 心跳保活 + 表情包映射 |
> | [`config/fields/qqbot.py`](../config/fields/qqbot.py) | 官方 QQ Bot：AppID/AppSecret、intent、接收模式（WebSocket/Webhook）、白名单、被动回复与主动消息、富媒体 |
>
> 分组描述以 [`config/__init__.py`](../config/__init__.py) 模块 docstring 为准。
>
> 字段可见性分类（read_write/write_only/read_only/hidden）的统一管理见 [`config/field_registry.py`](../config/field_registry.py)，详见 [2.8 字段可见性系统](#28-字段可见性系统)。

#### 2.4.2 配置校验

**配置校验**（`validate_config`）采用数据驱动注册表 `_VALIDATION_RULES`（[`config/config_loader.py`](../config/config_loader.py)）：18 条规则由 `_ValidationRule` dataclass 描述（field / level / condition / message / suggestion），`_evaluate_rule()` 统一评估；新增配置的校验只需追加一条规则，与元类自动映射的"字段自动"对称。此外含系统级内联检查：`CONFIG_PRESET` 当前预设通知 / 未知预设告警，以及 **硬件感知**（`full` 预设 + 物理内存不足时提示切换 `balanced`/`minimal`）。

#### 2.4.3 ConfigView 依赖注入（核心架构）

为了避免全局 `config` 对象的直接耦合，项目全面采用 **ConfigView 依赖注入** 模式。所有业务模块通过 `_get_cfg()` 辅助函数动态读取配置，保证热重载生效。

> **Pydantic V2-only**：项目依赖 `pydantic>=2.12.0` + `pydantic-settings>=2.13.0`，利用 V2 的 `field_validator`、`model_dump`、`SettingsConfigDict` 等 API。配置加载器不支持 Pydantic V1。

```mermaid
flowchart TD
    subgraph SRC["① 配置定义（SSOT）"]
        A["config/fields/*.py<br/>默认值常量 + FIELD_META 元数据<br/>（唯一真实来源）"]
    end

    subgraph LOAD["② 加载与模型化"]
        B["config/config_loader.py<br/>_SettingsMeta 元类<br/>按 DEFAULT_FIELD_NAMES 显式收集<br/>→ 生成 Pydantic 字段<br/>default_factory 惰性读取（热重载）"]
    end

    subgraph VIEW["③ ConfigView 层"]
        C["base/config_view_base.py<br/>from_global()<br/>按 _FIELD_NAMES 提取字段"]
        D["core/config_view.py<br/>导出 ConfigView 集合"]
    end

    subgraph USE["④ 业务消费层"]
        E1["服务类<br/>Configurable 混入 → _get_cfg()"]
        E2["工具模块<br/>模块级 _get_cfg() 函数"]
    end

    A -->|"field_registry 收集字段名"| B
    B -->|"生成 Settings 模型"| C
    C -->|"_FIELD_NAMES 自动映射"| D
    D -->|"依赖注入"| E1
    D -->|"依赖注入"| E2
    E1 -->|"每次调用读最新值"| F["配置生效"]
    E2 -->|"每次调用读最新值"| F
```

这种设计确保 **config 包（`config/fields/*.py`）是默认值的唯一真实来源（Single Source of Truth）**。新增配置只需在 `config/fields/` 添加一个常量（常量名需符合 `UPPER_CASE` 约定，或属 OneBot 小写令牌名白名单），Pydantic 字段和 ConfigView 自动映射无需任何额外代码。**注意**：每个模块的 ConfigView 只需声明自己需要的字段（接口隔离原则），而非全部字段。

详见三个关键基类的源码实现：

- **`_SettingsMeta` 元类**（`config/config_loader.py`）：字段全集由 `config/field_registry.py` 的 `DEFAULT_FIELD_NAMES` 显式收集（导入时遍历 12 个 fields 模块命名空间），元类按清单生成 Pydantic 字段；默认值经 `default_factory` 闭包按**常量名**惰性读取当前 `config` 模块（刻意不捕获模块引用，每次现取，保证热重载读最新值）。
- **`ConfigViewBase`**（`base/config_view_base.py`）：基类提供 `from_global()` 类方法，通过 `_FIELD_NAMES` 列表自动从全局配置提取对应字段，通过 `__getattr__` 代理到 `_values` 字典。
- **`Configurable` 混入类**（`base/configurable.py`）：提供统一 `_get_cfg()` 方法（测试时支持注入 mock，生产环境自动调用 `from_global()`）。

ConfigView 类清单（22 个，定义在 `base/config_views/service_configs.py` 和 `system_configs.py` 中。所有类使用 `_FIELD_NAMES` 风格声明字段，无需 dataclass 装饰器）：

| 类名 | 使用层 |
|------|--------|
| `LLMServiceConfig` | `core/services/llm.py` |
| `CommonMemoryConfig` | `MemoryServiceConfig`, `FileMemoryConfig`, `ChromaMemoryConfig` 的共享基类 |
| `FileMemoryConfig` | `memory/file_backend.py`（文件记忆后端专属配置，继承 CommonMemoryConfig） |
| `ChromaMemoryConfig` | `memory/chroma_backend.py`（ChromaDB 后端专属配置，继承 CommonMemoryConfig） |
| `MemoryServiceConfig` | `core/services/memory.py`（门面，保持向后兼容） |
| `AgentServiceConfig` | `core/services/agent.py` |
| `OCRServiceConfig` | `core/services/ocr.py` |
| `AuditServiceConfig` | `core/services/audit.py` |
| `ImageCaptionServiceConfig` | `core/services/image_caption.py`, `utils/media/image_caption/*.py` |
| `MessageContextConfig` | `pipeline/message_context.py`（协议无关步骤容器，含消息聚集/AI 检索/迭代检索配置；步骤编排见 `pipeline/runner.py::run_message_pipeline`） |
| `ContextManagerConfig` | `pipeline/manager.py`（短期上下文管理） |
| `ContextConfig` | `pipeline/parser.py`, `message_sender.py` |
| `SecurityScanConfig` | `pipeline/security.py`（多轮对话安全扫描） |
| `ToolConfig` | `core/tools/web_search.py`, `search_memory.py`, `fetch_url.py` |
| `HandlerConfig` | `handlers/`, `commands/` |
| `WebUIConfig` | `webui/` |
| `NetworkConfig` | `utils/throttle/`, `utils/network/`, `utils/media/` |
| `WeChatConfig` | `handlers/wechat_bridge.py` |
| `OneBotConfig` | `adapters/onebot_v11/`（OneBot V11 适配器专属配置） |
| `PluginConfig` | `core/plugins/`（插件系统配置） |
| `SkillConfig` | `core/tools/skill_execution.py` + `core/services/skill_runner.py`（Skills 执行工具开关 + 沙箱执行参数） |
| `EntryConfig` | `bot.py`, `config/logging_config.py`, `scripts/export_file_memory.py`, `scripts/export_chromadb_memory.py` | `log_level`, `log_format`（支持 `text` / `json`） |

关键设计原则：

- 所有 ConfigView 类使用 `_FIELD_NAMES` 风格声明字段，纯 Python 类无需 dataclass 装饰器。
- `from_global()` 通过 `ConfigViewBase` 基类提供，通过 `__getattr__` 代理到 `_values` 字典，使用**延迟导入**（函数内 `import`）避免循环依赖。
- 仅 `EntryConfig` 在启动时一次性读取（`HOST`、`PORT`、`LOG_LEVEL` 等需重启生效），其余均通过 `_get_cfg()` 动态读取。
- 5 个核心服务类（LLM / Memory / Agent / OCR / Audit）通过 `Configurable` 混入类获得统一 `_get_cfg()` 并支持测试注入。
- 新增 ConfigView 时仅需声明字段列表，无需编写任何映射代码。

> **Pydantic 版本升级风险**：项目强制依赖 `pydantic>=2.12.0`（见 [`pyproject.toml`](../pyproject.toml#L12-L13)）。`_SettingsMeta` 元类（[`config/config_loader.py`](../config/config_loader.py#L195-L227)）使用了 Pydantic V2 独有的 `model_fields` 属性和 `default_factory` lambda 热重载捕获机制；`ConfigViewBase`（[`base/config_view_base.py#L81-L90`](../base/config_view_base.py#L81-L90)）通过 `__getattr__` 惰性代理到 `_values` 字典。升级 Pydantic 主版本时需重点审查以上三处对 V2 特有 API 的依赖。
>
> **依赖版本锁定概况**（详见 [`pyproject.toml`](../pyproject.toml#L1-L70)）：全部 23 个主依赖均仅声明 `>=` 下界约束，**无一设置上界**。唯一例外是 `onnxruntime<1.24`（`test`/`chromadb` 可选组）。关键依赖 openai、httpx、fastapi、nonebot2 均无上界。[`uv.lock`](../uv.lock) 存在提供实际锁定能力，但宽松约束意味着 `uv sync --upgrade` 可能一次拉入多个大版本变更。项目未配置 Dependabot 或 Renovate 自动化依赖更新。

#### 2.4.4 热重载机制（蓝绿模式）

`/重载服务` 或 WebUI 保存配置后触发热重载：

1. 重新加载配置（`reload_settings()`），重新读取 `.env` + `settings.json`。
2. 清空缓存注册表（`clear_all_caches()`），释放旧资源。
3. **蓝绿模式创建新服务**：按顺序依次创建 OCR → 审核 → LLM → 记忆 → 表情包 → 图像描述 → Agent → 微信桥接的新实例。若 **LLM 服务创建失败**，整个重载回滚，旧服务保持不变（系统继续使用旧配置运行）。
4. **原子切换**：新服务全部就绪后，构建全新的注册表 dict 一次性替换 `registry._services`（`clear() + re-register` 之间存在短暂的无服务窗口，蓝绿模式消除了这一窗口）。
5. **延时关闭旧服务**：切换完成后，逐一关闭旧服务（调用 `close()`），任何关闭失败不影响已上线的新服务。
6. 执行 `gc.collect()` 并尝试回收内存碎片（对 Linux 7×24 运行进程有价值，保留此项）。

关键改进（蓝绿模式相比旧的事务性重载）：

- **零停机窗口**：旧服务持续服务直到新服务就绪。
- **关闭容错**：旧服务关闭异常不会导致回滚或服务中断。
- **原子切换**：单次 dict 赋值，无中间状态。

> **启动 vs 热重载的 LLM 降级差异**：启动时（`Application.run()`）LLM 初始化失败会注册 `MockLLMService` 替身保证机器人可用（详见 ADR-0010）；热重载时则执行完整回滚保持旧服务不变。前者目标是"保活"，后者目标是"保稳"。

#### 2.4.5 元数据与全局状态

**配置热重载元数据**：后端 API 返回的每个配置项包含 `"needs_restart": bool` 字段，标识哪些变更需重启进程。该字段来源于 `FIELD_META` 中的 `restart_required` 元数据（经 [`config/field_meta.py`](../config/field_meta.py) 派生为 `RESTART_REQUIRED_FIELDS`），与 `FIELD_VISIBILITY` 中的 `read_only` 分类部分重叠但定义独立。

**缓存注册表**（`utils/infra/cache_registry.py`）：要求所有使用全局可变状态（字典、TTLCache、deque 等）的模块注册清理函数，确保热重载后状态清零。

**全局状态容器**（[`utils/state/domains.py`](../utils/state/domains.py)）：集中管理所有跨模块的全局可变状态，各域类委托到独立状态模块。`GlobalState` 单例的容器属性、`reset()` 和 `stats()` 方法详见源码。设计原则：

- **集中不耦合**：状态集中声明，各模块仍自行管理业务逻辑。
- **域分离**：每个状态域有独立清理接口，支持按域重置。
- **可观测**：`stats()` 方法返回所有容器当前大小。
- **可重置**：`reset()` 方法用于测试清理和热重载。

完整的状态域清单见 [七、全局状态管理](#七全局状态管理)。

### 2.5 安全体系

安全防护采用**六层过滤**：本地黑名单 → PII 检测 → 百度文本审核 → 注入检测 → 上下文安全扫描 → 自动黑名单。

| 层级 | 组件 | 职责 |
|------|------|------|
| 本地过滤 | `audit.py` | 关键词黑名单替换 |
| PII 检测 | `audit.py` | 邮箱/手机/身份证/API Key 正则匹配 |
| 云端审核 | 百度内容审核 API | 政治敏感、色情、暴力检测 |
| 注入检测 | adaptive_router | 轻量 LLM 判断指令注入 |
| 上下文扫描 | `security.py` | 多轮渐进式攻击检测 |
| 自动黑名单 | `auto_blacklist.py` | 累计触发阈值后自动拉黑并热重载 |

> **外部服务错误码参考**：各第三方 API 的错误码分类与异常定义集中在 [`utils/infra/errors.py`](../utils/infra/errors.py)（如 `BaiduAuditFailureError` 对应 282107 审核失败、`BaiduImageInvalidError` 对应 216200-216202 图片格式错误），具体判定逻辑在 [`utils/network/baidu_error_handler.py`](../utils/network/baidu_error_handler.py#L69-L114)。外部服务升级 API 版本时，维护者需同步更新上述文件中的错误码映射。

### 2.6 Agent 工具调用

Agent 基于 OpenAI Function Calling 实现工具调用循环。`AgentService` 的实现（含 RTK 实时裁剪、消息序列清理 `_sanitize_messages`、逐工具启用开关 `get_tools()`、缓存预热 `warm_cache`）详见 [`core/services/agent.py`](../core/services/agent.py)。工具结果去重由 [`core/services/read_gate.py`](../core/services/read_gate.py) 的 `ReadGate` 处理（per-conversation SHA256 哈希去重，TTL 300s），避免重复工具结果浪费 token。

所有工具定义继承 `BaseTool` 并提供 `name`/`description`/`parameters`/`execute`/`output_filter`，见 [`base/tool_base.py`](../base/tool_base.py)。`ToolRegistry` 类定义于 [`base/tool_base.py`](../base/tool_base.py#L117)，全局实例 `_tool_registry` 及 12 个内置工具的注册清单见 [`core/services/agent.py`](../core/services/agent.py#L141-L152)。

**超长工具结果的两段式处理**：工具输出超限时，`AgentCompactionMixin` 只把预览 + 占位符 + 文件路径留在上下文里，
原文落到 `data/tool-results/{conversation_id}/{tool_call_id}.json`（统一由
[`utils/text/tool_result_store.py`](../utils/text/tool_result_store.py) 写入）。模型可调用 `read_tool_result` 工具
按路径读回全文（默认截断 20000 字符，路径必须落在 `data/tool-results/` 内）。目录清理为 TTL + 总量双限：
每次落盘后按 `DEFAULT_RETENTION_DAYS=7` 天 / `DEFAULT_MAX_TOTAL_BYTES=200MB` 节流（1 小时最多一次）清扫过期与最旧文件。

**《缺氧》知识库（data/oni_rag）**：`query_oni_wiki` 是唯一缺氧知识工具（2026-08 将原 `oni_rag_search` 搜索能力并入），以 `data/oni_rag/**/*.md` **明文 Markdown 为唯一事实来源**（SSOT，运行时解析、无落盘二进制索引 / JSON 缓存；检索用内存派生索引 [`utils/oni_rag_index.py`](../utils/oni_rag_index.py)：CJK bigram 倒排 + BM25 + 标题/标签加权）：`top_k=1` 查找语义返回最佳条目完整内容（同页多块按 `page_key` 聚合）、`top_k>1` 搜索语义返回排序列表（支持分类过滤），本地命中即后台刷新保持最新。该数据库是《缺氧》Wiki 的**镜像**（Wiki 侧持续新增/删除/大改词条），后台刷新拉取 bwiki API 后按变更类型写回 Markdown（[`utils/oni_rag_writer.py`](../utils/oni_rag_writer.py)）：新增按分类落到 `<分类目录>/_auto.md`（判定不出落 `99_uncategorized/`）并按标题序插入、大改就地更新、重命名就地改名（依据 MediaWiki 解析重定向后的规范化页名）、删除仅在确认真实缺页时移除本地副本——上游信号严格区分：缺页只认 `missingtitle`/`pageid=-1`，"有页面无正文"与 opensearch 请求失败都算"不确定"，API 故障/被拦截/网络抖动一律不删；页面标题统一经 `strip_wiki_markup()` 净化，避免 `[[..]]` 标记污染条目名；网络不可用自动回退纯本地检索；数据库**不随仓库分发**（`data/*` 全量 gitignore，初始为空、由查询按需抓取增长），`data/oni_rag/INDEX.md` 为生成物，由写入后的去抖重建或 `scripts/build_oni_index.py` 自动生成。

### 2.6.1 插件系统（运行时钩子）

Agent 提供一套**轻量级插件系统**，允许在不修改核心代码的情况下，在 `_run_loop` 的 5 个阶段注入自定义逻辑：

| 钩子点 | 触发时机 | 典型用途 |
|--------|----------|----------|
| `on_after_compaction` | 上下文压缩完成后 | 修正消息结构、重新注入上下文 |
| `on_before_llm` | LLM 调用前 | 插入系统提示、注入记忆、过滤内容 |
| `on_before_tool` | 工具执行前 | 修改工具参数、记录日志 |
| `on_after_tool` | 工具执行后 | 脱敏/润色工具结果 |
| `on_before_output` | 最终回复输出前 | 追加来源引用、格式调整 |

插件通过**内置包发现**自动注册（`core/plugins/builtin/`，每个插件一个子包——插件是仓库内同权代码，不进 `data/`），继承 `AgentPlugin` ABC 即可。插件框架位于 [`core/plugins/`](../core/plugins/)（零依赖核心），桥接层为 [`core/services/agent_hook_mixin.py`](../core/services/agent_hook_mixin.py)（安全隔离插件异常/超时）。

> **迁移中（[ADR-0019](archive/adr/0019-context-paradigm-and-plugin-tree.md)）**：上表的 5 个固定钩子将改为
> **事件总线**（`llm/before`、`tool/after`、`send/before` 等，支持 `priority`/`prepend`/可否决的 `waterfall`，
> 监听器随组件自动释放），并把生效范围从「仅 Agent 路径」扩展到**直答路径与整条管线**；
> 插件启用方式由全局开关升级为**声明式组件树 + 会话级约定启用**。当前 5 钩子写法在 P2 前仍然有效。

详细说明见独立文档：[插件开发指南](plugin-development.md)。

### 2.7 限流与重试

- **用户级限流**：基于用户 ID 的滑动窗口，内存计数（已注册缓存清理器）。
- **全局 API 限流**：控制所有 LLM API 请求的总频率。
- **重试**：使用 `tenacity` 库，装饰器 `common_retry_with_5xx` 对可重试异常（网络超时、5xx 状态码）进行指数退避重试，不可重试错误（审核失败、权限错误）则直接抛出。

表情发送的短退避重试与五级回退链见 [4.2 表情包 (SQLite)](#42-表情包-sqlite)。

### 2.8 字段可见性系统

配置字段的**元数据**（可见性、中文标签、重启需求、数字列表、WebUI 分区归属）统一在各 [`config/fields/*.py`](../config/fields/) 模块的 `FIELD_META` 字典中**就地声明**，由 [`config/field_meta.py`](../config/field_meta.py) 聚合为单一真实来源，再派生出各消费方使用的视图：

- `FIELD_VISIBILITY`（可见性非默认字段）→ [`config/field_registry.py`](../config/field_registry.py) 推导四类集合；
- `RESTART_REQUIRED_FIELDS` / `NUMERIC_LIST_FIELDS` → 由 `restart_required` / `numeric_list` 元数据派生；
- `FIELD_LABELS`（中文标签覆盖表）→ [`config/field_registry.py`](../config/field_registry.py) 的 `get_field_label` 消费；
- `FIELD_SECTIONS`（WebUI 分区归属）→ [`config/config_sections.py`](../config/config_sections.py) 自动填充各卡片字段。

前端配置页面通过 `GET /api/config/` 返回的 `visibility` 字段动态决定 UI 行为：

| visibility | 含义 | 前端行为 |
|------------|------|----------|
| `read_write` | 可读写 | 正常编辑，保存到 `PUT /api/config/` |
| `write_only` | 仅写入（API Key） | 密码框输入，保存到 `PUT /api/config/apikeys`，响应脱敏 |
| `read_only` | 只读（需重启） | 禁用输入框，橙色「需重启」标签 |
| `hidden` | 不可见 | 过滤不渲染 |

新增配置项时，只需在对应 `config/fields/*.py` 的 `FIELD_META` 中声明所需元数据（`visibility` / `label` / `restart_required` / `numeric_list` / `section`，`section` 支持多个分区），`field_registry.py` / `config_sections.py` 等派生层自动更新，无需手工修改。`RESTART_REQUIRED_FIELDS` 由 `restart_required=True` 派生，与 `read_only` 分类部分重叠但定义独立。

### 2.9 日志架构

日志系统基于 Python logging 模块构建，支持两种输出格式（通过 `LOG_FORMAT` / `log_format` 配置，默认 `text`）：

| 格式 | 说明 | 适用场景 |
|------|------|----------|
| `text` | 人类可读文本 | 终端查看 |
| `json` | JSON Lines 格式，每条日志为一行 JSON | ELK / Loki 日志聚合 |

**自定义 SUCCESS 级别**（level=25）：用于标记成功操作（消息发送成功、服务连接成功等），日志显示为绿色 `[SUCCESS]` 前缀。

**notice 事件降噪**：nonebot 的通知事件日志（`[notice.*]` 前缀，如群成员变动/文件上传）经 [`config/logging_config.py`](../config/logging_config.py) 的 `notice_event_log_filter` 统一降为 DEBUG 级——群成员批量变动（踢人/加群）时会瞬时涌入大量此类事件，与机器人业务无关，逐条打印只会放大磁盘占用；降级后仅在 `log_level` 含 DEBUG 时可见，便于故障时按需排查。

详见 [`utils/infra/logger.py`](../utils/infra/logger.py)（`CustomLogger`、`MappingFormatter`）和 [`config/logging_config.py`](../config/logging_config.py)（`setup_root_logger`）。

### 2.10 熔断器

轻量级熔断器（[`utils/infra/circuit_breaker.py`](../utils/infra/circuit_breaker.py)）用于保护对外部服务的调用（ChromaDB、DashScope 等），避免请求堆积和级联故障。

**状态机**：`CLOSED`（正常工作）→ `OPEN`（熔断拒绝）→ `HALF_OPEN`（冷却期满，放行探测调用）。各服务的阈值/窗口/冷却期参数在调用处通过 `get_or_create_cb(name, threshold, window, cooldown)` 配置。

熔断器状态可通过 WebUI 仪表盘查看（`GET /api/status/`，由 [`webui/api/status.py`](../webui/api/status.py) 提供）。

---

## 三、前端架构

前端详情见独立文档 [webui-frontend.md](webui-frontend.md)。核心要点：React 19 + TypeScript + Vite + Ant Design 6，JWT 认证，后端驱动渲染的配置页面。

另有移动端应用 [`webui-mobile/`](../webui-mobile/)（Capacitor 8.5 + React/antd-mobile WebView + Java 平台能力插件，最终形态为 Android APK，非网站），页面集合与桌面端基本一致（文件管理页 `/files` 暂仅桌面端，桌面端已支持白名单文本在线编辑），服务器地址由用户运行时配置；扫码、原生 HTTP/TLS、multipart、Keystore 安全存储、APK 下载安装由 `android/.../plugins/` 提供，详见 [webui-mobile.md](webui-mobile.md)。

---

## 四、数据持久化

### 4.1 长期记忆（门面模式 + 双后端）

记忆系统通过 `MemoryService` 门面（`core/services/memory.py`）统一对外接口，根据 `memory_backend` 配置自动选择后端实现：

- `memory_backend = "file"`（默认）：`FileMemoryBackend`（`memory/file_backend.py`）
- `memory_backend = "chromadb"`：`ChromaMemoryBackend`（`memory/chroma_backend.py`）

所有后端实现在 `memory/` 包中统一管理：

| 文件 | 职责 |
|------|------|
| `base.py` | `MemoryBackend` 抽象基类 + 共享实现：`rank_memories()`（评分公式统一）/ `make_doc_id()` / `_multi_recall()`（多路召回）/ `effort_top_k()`（effort→top_k 映射）/ `_recent_exclude_before()`（时间过滤） |
| `chroma_backend.py` | ChromaDB HTTP 客户端向量检索实现（支持多路召回策略） |
| `file_backend.py` | JSONL + FTS5 文件记忆核心 CRUD（默认后端，支持多路召回: time/importance/relevance） |
| `file_utils.py` | jieba 分词扩展 / 重要性评分 / 事实提取工具 / **CJK 相关性评分（短语匹配 + 否定词惩罚）**；同时收敛 scripts/ 记忆导出/导入/迁移脚本的公共实现（raw_logs / FTS 读取、文件后端建表、导出组装） |
| `file_personality.py` | 人格文件生成 + 实体关系图谱提取 mixin |
| `file_maintenance.py` | 摘要循环 / 备份 / SQLite 维护 mixin |
| `file_admin.py` | 管理接口 mixin（WebUI CRUD + 导出） |
| `summary_utils.py` | 摘要生成与查询改写纯工具函数（与基类分离，依赖 LLM 服务） |
| `ai_retrieval.py` | **AI 驱动检索网关** — `AIRetrievalGateway` 分析上下文生成多维 query、AI 相关性过滤、记忆缺失检测、截断 JSON 修复、失败降级原始查询 |

记忆系统的三大核心流程——对话时写入、检索读取、后台维护——由不同的模块协作完成：

```mermaid
sequenceDiagram
    participant Msg as MessageContext
    participant Backend as MemoryService 门面
    participant FTS as SQLite FTS5 (memory_fts)
    participant Meta as memory_meta
    participant Log as raw_logs/*.jsonl
    participant Fact as _recent_facts 缓冲
    participant Entity as memory_entities / relations
    participant LLM as 大语言模型
    participant Pers as personality/ (core_facts / user_facts)
    participant Agent as Agent 工具 (search_memory)

    rect rgb(230, 255, 230)
        Note over Msg,Log: 对话时写入路径 (同步非阻塞)
        Msg->>Backend: add(conv_id, role, content, metadata)
        Backend->>Log: 追加写 JSONL (O(1))
        Backend->>FTS: INSERT INTO memory_fts
        Backend->>Meta: INSERT INTO memory_meta (doc_id, importance, user_id)
        Backend-->>Msg: OK
        Msg->>Backend: _append_user_fact(user_id, content) 🔄
        Backend->>Fact: extract_facts() → 正则匹配
        Fact-->>Msg: (下次 LLM 调用时随 personality_text 注入)
    end

    rect rgb(230, 230, 255)
        Note over Msg,Agent: 检索读取路径
        Msg->>Backend: search_adaptive(query, effort)
        alt effort=low — 快速检索
            Backend->>FTS: FTS5 MATCH 查询 (top_k=2)
        else effort=medium — 标准检索
            Backend->>Backend: 查询改写 + 多路召回 (time/importance/relevance)
            Backend->>FTS: 三路排序策略并发执行
        else effort=high — 深度检索
            Backend->>Backend: 多路召回 + 迭代检索增强
            Backend->>FTS: 检索 → LLM判断 → 补充 query → 再检索(最多2轮)
        end
        FTS-->>Backend: 相关文本 (按排序策略加权)
        Backend-->>Msg: 记忆文本列表

        alt AI 检索启用 (effort=medium/high)
            Note over Msg,Gateway: 可选 AI 增强通道
            Msg->>Gateway: AIRetrievalGateway
            Gateway->>Gateway: 分析上下文 → 生成多维搜索 query
            Gateway->>Backend: 多 query 并发检索
            Backend-->>Gateway: 合并结果
            Gateway->>Gateway: AI 相关性评分 (阈值0.3)
            Gateway->>Gateway: 记忆缺失检测 → 补充检索
            Gateway-->>Msg: 过滤后的高相关记忆
        end

        Msg->>Backend: get_personality_text(user_id)
        Backend->>Pers: 读取 core_facts.md + user_facts.md 片段
        Backend->>Fact: 合并 _recent_facts 缓冲
        Pers-->>Msg: 人格参考文本

        Agent->>Backend: search_by_entity(entity_name)
        Backend->>Entity: 实体名 → 关联关系查询
        Entity-->>Agent: "小明 住在 北京" / "小明 喜欢 猫"
    end

    rect rgb(255, 245, 230)
        Note over Backend,Entity: 后台维护循环 (每小时)
        Backend->>FTS: 查询旧消息 (超过 memory_summary_max_age)
        FTS-->>Backend: 过期消息批量
        Backend->>LLM: _generate_summary(消息文本)
        LLM-->>Backend: 摘要文本
        Backend->>FTS: INSERT INTO memory_fts (source_type='summary')
        Backend->>LLM: _extract_entities_from_summary(摘要)
        LLM-->>Backend: JSON {entities: [...], relations: [...]}
        Backend->>Entity: INSERT 实体 + 关系 (去重)
        Backend->>Pers: _update_personality_file(全量记录)
        Pers-->>Pers: 原子写入 (.tmp → os.replace)
    end
```

WebUI 管理接口通过 `MemoryAdminService` Protocol（`base/interfaces.py`，`@runtime_checkable`）统一调用所有后端的 `get_conversation_ids()`、`list_memories()`、`delete_memory()`、`update_memory()` 方法。

- **存储**：对话消息即时追加到 `data/raw_logs/*.jsonl` 文件（按 ISO 周分文件，O(1) 追加写），同时写入 SQLite FTS5 全文索引（`data/memory_index.db`）。
- **索引**：使用 SQLite FTS5（`unicode61` tokenizer）支持中文全文搜索，毫米级响应，无外部网络依赖。
- **检索**：支持按 effort 分级检索（`search_adaptive(effort)`），根据 effort 等级和 `enable_ai_retrieval` 配置选择检索策略：
  - **effort=low**：简单 FTS5 查询（top_k=2），低延迟。
  - **effort=medium**：查询改写 + 三路召回（time/importance/relevance 三种排序策略）。
  - **effort=high + AI 检索禁用**：多路召回 + **多轮迭代检索**（`_iterative_retrieval`：检索 → LLM 判断 → 补充 query → 再检索，最多 2 轮）。
  - **effort=medium/high + AI 检索启用**：`AIRetrievalGateway` 分析上下文生成多维 query → 多 query 并发检索 → AI 相关性评分（阈值 0.3）→ 记忆缺失检测 → 补充检索（检索计划 JSON 截断自动修复；解析失败降级为原始查询，避免空查询静默跳过）。
- `search_memory` Agent 工具支持 AI 增强检索（`enable_ai_retrieval` 配置），也支持跨会话检索（`global_search=True`）、精确实体知识检索（`entity` 参数）、来源类型过滤（`source_type`），以及实体关系表 `search_by_entity()` 方法。
- **事实提取**：对话时即时从用户消息中提取身份、偏好等事实，存入内存缓冲 `_recent_facts` 并同时持久化到 `personality/recent_facts.json`（原子写入），重启不丢失。
- **热迁移**：短期上下文淘汰时，高重要性消息自动写入长期记忆 FTS 索引，减少有价值信息流失。
- **叙事摘要**：人格文件重写时，调用 LLM 生成有温度的叙事性记忆总结（注入完整角色设定 `SYSTEM_PROMPT`），追加到 `core_facts.md` 的 `## 记忆` 章节。
- **实体提取**：后台摘要任务生成摘要后，调用 LLM 结构化提取实体和关系，存入 `memory_entities` + `memory_relations` 表，支持精确知识检索（如"小明喜欢什么"）。提取 prompt 模板花括号已转义、经 `.replace()` 注入，LLM 输出格式异常时记录日志且不阻塞摘要提交。
- **跨模态**：图片描述写入时标记 `source_type='image_description'`，检索时可选 `source_type` 过滤。WebUI 提供 `GET /api/memory/timeline` 按时间线浏览记忆。
- **切换**：通过配置 `MEMORY_BACKEND=chromadb` 可回退到原有 ChromaDB 向量检索方案。

### 4.2 表情包 (SQLite)

表情包系统使用 SQLite 存储元数据、三级 JSON 映射表（emoji/face/mface）。LLM 输出中的 `[表情:标签]` 标记通过**五级回退链**实现文本-表情交替发送：本地图片 → QQ 商城表情 → QQ 小黄豆 → Unicode emoji → 静默（无匹配则跳过该片段）。mface 商城表情发送失败时走**短退避**重试（区别于限流的"长退避"），3 次仍失败则降级为对应文本片段补发（`pipeline/message_sender.py`）。AI 绘图（`generate_image`）是独立工具：图片落盘 `data/generated_images/` 后由工具经 `ReplySink.send_image` 发送；该路径复用 `MessageSender` 的全局限流与重试，但不进入 `[表情:标签]` 表情包回退链，也不经过回复文本标签解析或文本审核。

| 职责 | 源码入口 |
|------|---------|
| 表情包 CRUD 服务 | [`core/services/meme.py`](../core/services/meme.py) |
| 标签解析与回退链 | [`utils/text/meme_utils.py`](../utils/text/meme_utils.py) |
| 自动学习商城表情 | [`adapters/onebot_v11/message.py`](../adapters/onebot_v11/message.py) → `_try_learn_mface()` |
| 文本-表情交替发送 | [`pipeline/message_sender.py`](../pipeline/message_sender.py) → `split_meme_segments()` + `resolve_meme_tag()`；mface 发送失败降级为文本补发 |

### 4.3 配置持久化 (JSON)

WebUI 修改的配置保存到 `config/settings.json`，重启后依然生效。`config_loader.py` 在初始化时将其合并到 `Settings` 对象中。

---

## 五、部署架构

### 5.1 与 OneBot 客户端交互

```mermaid
sequenceDiagram
    participant OneBot as OneBot 实现
    participant NoneBot2
    OneBot->>NoneBot2: WebSocket 反向连接到 :8080/onebot/v11/ws
    NoneBot2-->>OneBot: 心跳/API 调用
    QQ 用户->>OneBot: 消息
    OneBot->>NoneBot2: 推送消息事件
    NoneBot2->>NoneBot2: 处理
    NoneBot2->>OneBot: 调用 API 回复消息
    OneBot->>QQ 用户: 发送消息
```

### 5.2 图片下载与容器路径映射

当图片 URL 无法从消息段直接获取时，使用 `one_bot_api_base` 拼接 OneBot HTTP API 路径 `{base}/data/images/{file}` 作为图片下载地址。此配置在 `NetworkConfig` 中定义，由 [image_processing.py](../pipeline/steps/image_processing.py) 中 `_extract_images_from_base_event()` 的 fallback 路径使用。

在 Docker 部署场景中，`container_host_home_map` 用于将表情包文件从宿主机路径映射为容器内可访问路径，由 `get_container_path()` 函数处理。

### 5.3 进程守护与运维

| 组件 | 位置 | 说明 |
|------|------|------|
| 主进程守护 | systemd：`/etc/systemd/system/jstart.service` | 崩溃自动重启（`Restart=always`） |
| 日志轮转 | `/etc/logrotate.d/jstart` | **每日轮转并自动重启服务**，轮转时调用 `mask_log.py` 脱敏 |
| Nginx 前端 | `/etc/nginx/sites-available/jstart-webui` | 静态文件托管 + `/webui/api` 反向代理 + SPA fallback |
| Prometheus 指标 | `GET {WEBUI_MOUNT_PATH}/api/metrics` | Prometheus 文本格式指标，定义与埋点见 [`utils/infra/metrics.py`](../utils/infra/metrics.py)；受 `verify_admin` JWT 鉴权保护，外部采集需代理层绕过 |
| 快速操作 | `botctl` | shell 脚本，封装 start/stop/restart/logs 等常用命令 |

**运行期资源监控与预警**：除 Prometheus 指标外，jstart 内建 [`core/services/resource_monitor.py`](../core/services/resource_monitor.py)（`ResourceMonitor`，随 Application 启动/关闭）周期性检查四类风险，日志告警（ERROR）并附带进程级快照辅助定位：

| 检查项 | 阈值（默认） | 告警附带信息 |
|--------|-------------|-------------|
| 系统内存使用率 | ≥85% | jstart 自身 RSS + Top 5 内存进程（name/pid/RSS） |
| 系统 CPU 使用率 | ≥95% | Top 5 内存进程（供参考） |
| 系统磁盘 IO 速率（读+写 BPS） | ≥50MB/s | Top 5 IO 进程（尽力而为） |
| 机器人断线持续时间 | ≥5 分钟 | 机器人与告警时长 |
| jstart 自身 RSS 相对启动基线 | 增长 ≥500MB | 进程内泄漏识别 |

所有告警带**冷却去重**（同状态默认 10 分钟）与**恢复日志**（INFO 回落/重连）。依赖 `psutil`（可选，缺失时静默降级为仅断线监控）。**非 sudo 权限**：系统内存/CPU/磁盘 IO 均读全局 `/proc` 接口（普通用户可读）；Top IO 进程依赖进程级 `/proc/<pid>/io`（仅属主与 root 可读），其他用户进程（如异用户运行的 NapCat/QQNT）读取失败时自动跳过，属尽力而为的定位辅助——若需完整进程级 IO 画像，可将 NapCat 与 jstart 运行于同一系统用户。

**踢人风暴检测**：[`core/services/kick_storm.py`](../core/services/kick_storm.py) 在事件绑定层（`core/event_bindings.py`）统计群踢人事件速率：同一群 **60s 内踢出 ≥10 人**即触发 WARNING（同群冷却 10 分钟）。背景：群成员被批量踢出时 QQNT 内核可能触发资源失控（CPU 100%/磁盘 IO 暴增/内存攀升），而 OneBot 侧 kick 通知只是冰山一角（非管理员仅收到部分通知，[事件绑定层对 kick 本身零处理](../core/event_bindings.py)）——此检测在事件到达时**立即**告警并精确到群号，早于系统资源告警数十分钟。

systemd 服务模板（jstart.service / jstart-chromadb.service）与 logrotate 脱敏示例分别嵌入在 `bot.py` 与 `scripts/mask_log.py` 末尾注释中。Nginx 站点配置（`jstart-webui`）暂无仓库内模板，需按上表描述自行维护。详细运维指南见 [生产部署与运维](deployment.md)。

**第三方适配降级行为**：微信桥接在 iLink SDK 异常时自动切换至降级模式，逻辑见 [`adapters/wechat/degrade.py`](../adapters/wechat/degrade.py)；NapCat 私有 API 命令（贴表情/群签到/在线状态）见 [`commands/napcat_admin.py`](../commands/napcat_admin.py)，其调用失败时的降级处理随各命令实现。两处均可通过配置项（`WeChatConfig`、`OneBotConfig`）控制降级阈值。

**NapCat 耦合范围**（基于静态分析）：NapCat 特定逻辑集中在 [`adapters/onebot_v11/napcat_compat.py`](../adapters/onebot_v11/napcat_compat.py)（154 行隔离层）和 [`commands/napcat_admin.py`](../commands/napcat_admin.py)（3 个私有 API 命令）两个专用文件中。全代码库 NapCat 提及的 Python 源文件共 12 个（含测试与脚本，排除后 8 个），**核心业务层仅 [`core/services/resource_monitor.py`](../core/services/resource_monitor.py) 的注释提及**（Top IO 进程说明），core/tools/、core/plugins/ 与微信适配器渗透率为 0%，协议抽象层（base/）仅注释提及。已知问题：[`adapters/onebot_v11/bot.py`](../adapters/onebot_v11/bot.py#L175) 中存在 3 行 NapCat 字段兼容代码（另见 L218、L231）未走隔离层，属于技术债。

---

## 六、扩展指南

扩展 Jstart 添加新服务、Agent 工具、命令、协议适配器的方法详见独立文档：[二次开发指南](dev-guide.md)。

> **迁移中（[ADR-0019](archive/adr/0019-context-paradigm-and-plugin-tree.md)）**：下表「添加新服务 / 新工具 /
> 新协议适配器 / 管理缓存状态」的步骤将改为**声明 `inject`/`provide` 的组件** + `ctx.effect` 托管副作用，
> 组件经**组件树**（条目 `id`/`config`/`disabled`）启用，不再改 `agent._tool_registry` 或手工注册清理器。

| 任务 | 涉及文件 | 简要步骤 |
|------|----------|----------|
| 添加新服务 | `base/config_views/` + `core/services/` | 定义 ConfigView → 实现服务（Configurable 混入）→ 注册 ServiceRegistry |
| 添加新工具 | `core/tools/` | 继承 BaseTool → 导出 → 注册到 agent._tool_registry（内置 15 个工具：search_memory / send_reply / web_search / generate_image / query_oni_wiki（含原 oni_rag_search 搜索能力）/ fetch_url / get_system_time / get_group_msg_history / get_friend_msg_history / list_memes / get_meme_image_by_id / get_meme_image_by_keyword / execute_skill / read_tool_result / wait，注册详见 [`core/services/agent.py`](../core/services/agent.py#L144-L157)）。`_adjust_effort` 在 `_run_loop` 中动态注入，RTK 由 `BaseTool.output_filter()` 自动调用，二者均为非独立注册工具。Skills 安全执行子系统独立于 `skills/` 顶层包，经 `core/tools/skill_execution.py` 桥接。《缺氧》知识库工具读写均为明文 Markdown（见 [2.6](#26-agent-工具调用)） |
| 添加新命令 | `commands/` | on_command → 装饰器 → 导入 bot.py |
| 添加协议适配器 | `adapters/` | 实现 BotProtocol → 事件转换 → 消息转换 |
| 管理缓存/状态 | `utils/state/cache_cleaners.py`, `utils/state/conversation_store.py` 等 | 直接 import 独立模块（见下方 [七、全局状态管理](#七全局状态管理)） |
| 记忆后端迁移 | `scripts/` 目录 | 文件记忆 ↔ ChromaDB 双向迁移见 [`scripts/migrate_file_to_chromadb.py`](../scripts/migrate_file_to_chromadb.py) 和 [`scripts/migrate_chromadb_to_file.py`](../scripts/migrate_chromadb_to_file.py)；数据导出见 [`scripts/export_file_memory.py`](../scripts/export_file_memory.py) / [`scripts/export_chromadb_memory.py`](../scripts/export_chromadb_memory.py)；导入见 [`scripts/import_memory.py`](../scripts/import_memory.py) |

---

## 七、全局状态管理

> **迁移中（[ADR-0019](archive/adr/0019-context-paradigm-and-plugin-tree.md)）**：全局状态的「人工登记清理器 +
> 热重载统一清空」将被**组件 effect 自动追踪**（LIFO 回退）取代；跨重载**不再保留**组件内存状态，
> 需延续的状态应放入更长寿命的依赖（服务）。在 P3 落地前，本节机制仍然有效。

所有全局可变状态拆分为独立模块，每个模块管理一个独立的状态域，互不耦合。`utils/state/domains.py` 中的域类（`GlobalState`）通过属性委托组合这些模块，提供统一的 `reset()` 接口（热重载时调用，覆盖全部域）。

设计原则：

- **域分离**：每个状态域仅维护单一类别的可变状态，域间零耦合。
- **模块级单例**：各域使用模块级变量而非类实例，import 即获取引用。
- **可清理**：每个域提供 `reset()` 方法，热重载时统一调用。
- **可观测**：`GlobalState.stats()` 返回所有容器当前大小。

### 状态域清单

| 域 | 模块 | 保存内容 | 清理方式 |
|----|------|---------|---------|
| 会话短期上下文 | [`utils/state/conversation_store.py`](../utils/state/conversation_store.py) | `{conv_id: {messages, last_time}}` 字典 + `asyncio.Lock` | `clear()` 清空字典 |
| 缓存清理器注册表 | [`utils/state/cache_cleaners.py`](../utils/state/cache_cleaners.py) | 清理回调列表 `List[Callable]` | `reset()` 清空列表 |
| 消息去重 | [`utils/state/message_dedup.py`](../utils/state/message_dedup.py) | TTLCache（已处理消息 ID）+ 活跃处理器计数 | `reset()` 清空缓存 |
| LLM 缓存用量 | [`utils/state/cache_usage.py`](../utils/state/cache_usage.py) | Token 计数 + 滑动窗口命中率（`_CacheUsageTracker` 模块级单例） | `reset()` 清零计数器 |
| Agent 压缩历史 | [`utils/state/compaction.py`](../utils/state/compaction.py) | `List[CompactionHistoryEntry]` + backoff 计数 + `asyncio.Lock` | `reset()` 清空列表 |
| 限流 | [`utils/throttle/throttle.py`](../utils/throttle/throttle.py) | 用户级 + 全局请求窗口（`deque` 列表） | 已注册 cache_cleaner，热重载自动清理 |
| 熔断器 | [`utils/infra/circuit_breaker.py`](../utils/infra/circuit_breaker.py) | `{name: CircuitBreaker}` 字典 + `asyncio.Lock` | `get_breakers().clear()` 清空字典 |
| 缓存注册表 API | [`utils/infra/cache_registry.py`](../utils/infra/cache_registry.py) | 将各域清理器注册为统一回调，对外暴露 `clear_all_caches()` | 各注册的 cleaner 按序执行 |
| 后台任务追踪 | [`utils/state/bg_tasks.py`](../utils/state/bg_tasks.py) | fire-and-forget 后台任务集合（模块级全局容器，支持自定义容器）：强引用防 GC 提前回收、done 自动移除、异常安全消费（检查 cancelled 再取异常） | `cancel_all()` 取消并清空（已注册 cache_cleaner，热重载自动清理） |
| 微信伪 QQ 映射（仅展示/兼容） | [`adapters/wechat/event.py`](../adapters/wechat/event.py) | 用户 ID 已改为命名空间字符串 `wechat:u:<wxid>`；伪 QQ 只用于旧版展示与诊断预览 | `clear_mappings()` 清空，伪 QQ 号可确定性重建 |
| Mermaid 渲染缓存 | [`utils/text/mermaid_renderer.py`](../utils/text/mermaid_renderer.py) | 渲染结果 + 代码缓存字典 | `_cache`/`_code_cache` 清空 |
| 表情映射表 | [`utils/text/meme_utils.py`](../utils/text/meme_utils.py) | `_TAG_EMOJI_MAP` / `_TAG_FACE_ID_MAP` / `_TAG_MFACE_MAP`（JSON 持久化源） | `reload_meme_maps()` 从磁盘重载（保留 WebUI 运行时编辑） |

### 使用建议

- **模块内状态**：模块级变量（如 parser.py 的 `_consecutive_timeouts`）无需迁移到 domains.py，直接留在原模块。
- **跨模块状态**：被多个模块读写的全局变量（如限流 deque、会话上下文）应通过 domains.py 管理。
- **新状态域**：新增全局可变状态时，在 `utils/state/` 下创建新文件，定义模块级变量和 `reset()`，然后在 `domains.py` 中添加对应域类。
- **测试隔离**：`ServiceRegistry.isolate()` 上下文管理器隔离服务注册表；状态域测试前调用 `GlobalState.reset()`。

---

## 八、架构设计决策（ADR）

核心设计决策通过 [ADR（Architecture Decision Record）](archive/adr/) 记录，独立存放于 `docs/archive/adr/` 目录。每条 ADR 包含背景、决策和后果，定期评审以确认仍符合当前需求。

| 编号 | 决策 | 状态 |
|------|------|------|
| [ADR-0001](archive/adr/0001-fts5-over-elasticsearch.md) | FTS5 而非 Elasticsearch | Accepted |
| [ADR-0002](archive/adr/0002-fake-qq-mapping.md) | 伪 QQ 映射（微信桥接） | Accepted |
| [ADR-0003](archive/adr/0003-file-memory.md) | 文件记忆而非纯向量库 | Accepted |
| [ADR-0004](archive/adr/0004-nonebot-single-file.md) | NoneBot 绑定限定于单文件 | Accepted |
| [ADR-0005](archive/adr/0005-service-registry.md) | ServiceRegistry 服务定位器模式 | Accepted |
| [ADR-0006](archive/adr/0006-configview.md) | ConfigView 模式 | Accepted |
| [ADR-0007](archive/adr/0007-pipeline-steps.md) | 12 步消息管线 | Accepted |
| [ADR-0008](archive/adr/0008-onebot-image-sending.md) | OneBot 图片发送方案 | Accepted |
| [ADR-0009](archive/adr/0009-protocol-first-architecture.md) | 协议前置架构 | Accepted |
| [ADR-0010](archive/adr/0010-application-lifecycle.md) | 应用生命周期管理 | Accepted |
| [ADR-0011](archive/adr/0011-resilience-engineering.md) | 韧性工程与熔断 | Accepted |
| [ADR-0012](archive/adr/0012-agent-concurrency-safety.md) | Agent 并发安全提交协议 | Accepted |
| [ADR-0013](archive/adr/0013-config-preset-delta.md) | 配置预设差量合并 | Accepted |
| [ADR-0014](archive/adr/0014-rtk-filter.md) | RTK 实时冗余裁剪 | Accepted |
| [ADR-0015](archive/adr/0015-test-isolation-strategy.md) | 测试隔离策略 | Accepted |
| [ADR-0016](archive/adr/0016-llm-architecture.md) | LLM 交互架构 | Accepted |
| [ADR-0017](archive/adr/0017-webui-shared-shared-layer.md) | 双端共享代码层（webui-shared） | Accepted |
| [ADR-0018](archive/adr/0018-config-field-meta-colocation.md) | 配置字段元数据内聚（FIELD_META co-location + 派生层正名） | Accepted |
| [ADR-0019](archive/adr/0019-context-paradigm-and-plugin-tree.md) | 上下文范式与插件树（可回退 effect / 反应式 coeffect / 声明式组件树 / HMR） | Accepted（P0–P5 分期实施中） |

> **评审周期**：每季度评审一次 ADR，确认各决策仍符合当前业务需求。评审结论更新对应 ADR 的 `Status` 字段（可取值：Accepted / Deprecated / Superseded）。

---

## 附 A：启动生命周期与状态机

描述 bot.py 启动到服务就绪的完整时序、MessageContext 状态机和 FileMemoryBackend 数据状态流。

### A.1 启动初始化时序

启动流程由 [`core/application.py`](../core/application.py) 的 `Application` 类封装。包含 8 个阶段（bootstrap → init_framework → init_services → validate_config → bind_handlers → mount_webui → mount_wechat → run），配置优先级为 系统环境变量 > `.env` > `settings.json` > `CONFIG_PRESET` 预设 > `config/fields/*.py` 默认值。各阶段的异常回退策略详见 `Application.run()` 源码。

`Application` 不直接依赖 NoneBot。NoneBot 的初始化/事件循环/生命周期钩子统一封装在 [`core/runtime.py`](../core/runtime.py) 的 `NoneBotRuntime` 中，Application 以组合方式委托调用。若替换框架，只需提供新的 Runtime 实现。

协议适配器通过工厂模式解耦：`core/application.py` 的 `init_framework` 向 `adapters/__init__.py` 注册 `onebot_v11` / `wechat` / `qqbot` 工厂，按 `PROTOCOL_ADAPTER` 配置用 `create_adapter()` 选择，再 `set_adapter()`；核心入口通过 `adapters.get_adapter()` 获取，不再硬编码 OneBot 类型。

### A.2 MessageContext 状态机

12 步管线由 [`pipeline/runner.py`](../pipeline/runner.py#L1-L17) 的 `run_message_pipeline` 编排，`MessageContext` 提供各步骤方法。`is_context_safe()`（来自 [`pipeline/security.py`](../pipeline/security.py)）在第 8 步与 `route()` 并行执行，并非独立顺序步骤。完整状态转换和每步的输入/输出/异常分支定义在 [`pipeline/message_context.py`](../pipeline/message_context.py) 源码中。

管线步骤职责速查（各步骤的职责与失败处理详见 [dev-guide.md → 消息管线步骤速查](dev-guide.md#消息管线步骤速查)）：

| # | 步骤函数 | 实现文件 |
|---|---------|---------|
| 1 | `initialize()` | [`pipeline/message_context.py`](../pipeline/message_context.py) |
| 2 | `check_permission()` | [`pipeline/steps/permission.py`](../pipeline/steps/permission.py) |
| 3 | `wait_rate_limit()` | [`pipeline/message_context.py`](../pipeline/message_context.py) |
| 4 | `extract_images()` | [`pipeline/steps/image_processing.py`](../pipeline/steps/image_processing.py) |
| 5 | `process_images()` | [`pipeline/steps/image_processing.py`](../pipeline/steps/image_processing.py) |
| 6 | `build_final_text()` | [`pipeline/steps/image_processing.py`](../pipeline/steps/image_processing.py) |
| 7 | `audit_input()` | [`pipeline/steps/audit.py`](../pipeline/steps/audit.py) |
| 8 | `route()` ⚡ | [`pipeline/steps/routing.py`](../pipeline/steps/routing.py) |
| 9 | `generate_reply()` | [`pipeline/steps/reply_generation.py`](../pipeline/steps/reply_generation.py) |
| 10 | `audit_output()` | [`pipeline/steps/audit.py`](../pipeline/steps/audit.py) |
| 11 | `send_reply()` | [`pipeline/message_sender.py`](../pipeline/message_sender.py) |
| 12 | `store_memories()` | [`pipeline/steps/memory_steps.py`](../pipeline/steps/memory_steps.py) |

> `is_context_safe()` 并非 `MessageContext` 的步骤方法，而是由 `pipeline/runner.py` 在步骤 8 处创建 `asyncio.create_task` 与 `route()` 并行调度。`retrieve_memories()` 由步骤 9 (`generate_reply`) 内部调用，不独立作为管线步骤。effort 配置（模型 / top_k / 查询改写开关等）由 [`utils/effort_utils.py`](../utils/effort_utils.py) 统一读取。详见 [`pipeline/steps/memory_steps.py`](../pipeline/steps/memory_steps.py)。

路由决策树：

```text
复杂度 0 (简单聊天) → effort=low, 简单 FTS5 检索 (top_k=2)
复杂度 1 (中等问题) → effort=medium, 查询改写 + 多路召回 (time/importance/relevance)
复杂度 2 (复杂问题) → effort=high, 多路召回 + 迭代检索 (最多 2 轮)
复杂度 3 (注入检测) → 直接拒绝，触发自动黑名单计数器
```

### A.3 FileMemoryBackend 数据状态流

**写入流**：`add(conversation_id, role, content, metadata)` 依次执行：

1. 空内容检查 → return
2. JSONL 日志追加写 (O(1))
3. SQLite FTS5 索引写入
4. 元数据写入 (importance, doc_id)
5. commit

**检索流**：`search(conversation_id, query, top_k)` 三级退避：

1. FTS5 MATCH 搜索 → 排序评分 → 返回 top_k
2. (退避) LIKE 模糊搜索 → 按时间倒序
3. (退避) 时间倒序 SELECT

**后台摘要循环**（默认每小时执行）：

1. 查询过期消息 → LLM 生成摘要 → 写入 FTS (source_type='summary')
2. 实体提取 (entities + relations)
3. 更新人格文件 (core_facts.md + user_facts.md)
4. SQLite 维护 (PRAGMA optimize)

**摘要失败退避**：LLM 连续不可用（如上游服务超时）时，若连续 3 个会话摘要失败（返回空），本轮摘要循环提前结束并跳过人格更新，随后**指数退避**（每轮间隔倍增，上限 4 倍基准间隔）；LLM 恢复后自动回退到基准间隔，避免在资源紧张/上游故障期间反复触发高开销的 LLM 调用。

---

## 附 B：并发与异步模型

### B.1 异步/同步划分

**异步非阻塞操作**（不进线程池，纯 asyncio）：

- LLM API 调用：`openai.AsyncOpenAI + httpx.AsyncClient`
- HTTP 请求（OCR/审核/Rerank/IQS/搜索）：经 [`utils/network/http_client.py`](../utils/network/http_client.py) 的 `build_async_client()` 统一构造（语义化超时 FAST/DEFAULT/MEDIUM/SLOW + 创建日志），重试/熔断由上层中间件承载
- SQLite 读写：`aiosqlite`
- 文件 I/O：`aiofiles`（JSONL 日志追加写）
- Agent 工具执行：`asyncio.wait_for` 包裹
- 后台任务循环：`asyncio.create_task`（摘要、备份、心跳）

**同步操作**（进程启动时执行）：

- 配置加载：Pydantic Settings 一次性读取
- SQLite 初始化 DDL：`sqlite3`（非 aiosqlite）
- 缓存清理：热重载时同步执行

### B.2 锁机制

| 锁 | 作用范围 | 保护对象 | 实现 |
|----|---------|---------|------|
| Agent 历史提交锁 | 每个会话独立 | agent_history append | `asyncio.Lock` + LRU |
| 全局 API 限流锁 | 全局 | `_global_requests` deque | `asyncio.Lock` |
| 用户级限流锁 | 每个用户独立 | 用户请求窗口 | `asyncio.Lock` |
| 熔断器注册表锁 | 全局 | `_breakers` dict | `asyncio.Lock` |
| 百度 Token 刷新锁 | 每个 API Key 独立 | access_token 缓存 | `asyncio.Lock` + 双重检查 |

**短期上下文双层锁设计**：

- Phase 1：全局锁（微秒级，检查/创建 entry）
- Phase 2：per-conversation 锁（实际读写，不同会话完全并行）

### B.3 后台任务

| 任务 | 启动时机 | 周期 | 停止方式 |
|------|---------|------|---------|
| 记忆摘要 | FileMemoryBackend init | memory_summary_interval (3600s) | 进程退出 |
| 数据库备份 | FileMemoryBackend init | file_memory_backup_interval (86400s) | 进程退出 |
| 日志清理 | 备份循环内调用 | 同备份周期 | 随备份循环 |
| 缓存预热 | Agent 工具结果超阈值 | 按需 | 自动完成 |
| 微信心跳 | 微信适配器 init | wechat_heartbeat_interval (22h) | 进程退出 |

> 所有 fire-and-forget 后台任务（记忆存储、Agent 缓存预热、微信心跳/重连、Mermaid 渲染、短期摘要等）统一经 [`utils/state/bg_tasks.py`](../utils/state/bg_tasks.py) 的 `track()` 追踪：持有强引用防 GC 提前回收、done 自动移除、异常安全消费（先检查 `cancelled()` 再取异常，避免 `CancelledError` 传播到事件循环异常处理器）；热重载时经 cache_cleaner 取消全局容器中未完成任务。需要 shutdown 精确取消的使用点（如 skills/executor.py 的自动恢复任务池）传入自定义容器。

### B.4 Agent 并发安全

Agent 模式并发安全设计要点：

1. `generate_reply` 不写入全局状态，仅返回本地历史副本。
2. `commit_agent_history` 在文本或图片成功发送后调用，受 per-conversation 锁保护。
3. 同一会话的多条并发消息各自持有独立 Agent 循环。
4. 锁仅作用于 append 操作，不会序列化整个对话流程。
5. 上下文条目缺失时（会话空闲过期、热重载 `clear_all_caches()`、LRU 清理，或会话首条消息时后台 `update_context` 尚未建条目），`commit_agent_history` 惰性重建最小条目并写入本轮历史，避免 Agent 历史静默丢失。

### B.5 无锁模块级状态

以下模块使用全局变量但无需锁：

- Token 计数器：仅 Agent 单线程写入
- 压缩历史记录：仅 Agent 单线程访问
- 清理器列表：仅启动时注册
