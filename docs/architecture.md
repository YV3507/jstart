# 架构设计文档

本文档详细描述 Jstart 的整体架构、核心组件、数据流以及关键设计决策，旨在帮助开发者理解系统内部运作并进行二次开发。

---

## 一、概述

Jstart 采用**协议前置（Protocol-First）+ 前后端分离 + 分层服务化**的架构。

- **协议层**：通过 `base/` 中定义的协议抽象（`MessageEvent`、`BotProtocol`、`IncomingMessage`、`OutgoingMessage`）使所有业务逻辑与具体通信协议解耦。
- **适配器层**：`adapters/` 目录存放各协议的实现（当前内置 `onebot_v11/` 和 `wechat/`），负责将平台原生事件/API 转换为协议抽象。
- **后端**：核心业务逻辑（LLM、记忆、审核等）完全依赖于协议抽象，通过**服务定位器模式**管理服务实例，通过 `MessageContext` + 处理步骤管道串联完整生命周期。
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
        A3["Telegram / Discord / ... (未来)"]
    end
    subgraph Adapters[适配器层]
        B["adapters/onebot_v11/"]
        B2["adapters/wechat/"]
        B3["adapters/telegram/ (未来)"]
    end
    subgraph Core[核心引擎]
        C["base/ 协议抽象"]
        D["MessageContext 编排器 + 处理步骤管道"]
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
| **适配器层** | `adapters/` | 将各平台协议转换为协议抽象（当前：OneBot V11、微信） |
| **表现层** | `handlers/`, `commands/` | **纯函数**，接收协议无关的 `MessageEvent`，解析参数，委托给应用层处理。与 NoneBot 零耦合 |
| **绑定层** | `core/dispatcher.py`, `core/event_bindings.py` | 事件注册中心 + 项目中**唯一**直接依赖 NoneBot 的绑定薄层。将纯函数 handler 注册到 NoneBot matcher |
| **应用层** | `core/services/`, `pipeline/message_context.py` | 实现业务逻辑，协调服务与工具 |
| **配置层** | `core/config_view.py`, `base/config_view_base.py`, `base/configurable.py` | ConfigView 依赖注入中枢：19 个 ConfigView（定义在 `base/config_views/service_configs.py` 和 `system_configs.py` 中，`_FIELD_NAMES` 风格）+ Configurable 混入类（5 个服务类统一 _get_cfg()） |
| **工具层** | `core/tools/`, `config/prompts.py`, `utils/infra/decorators.py` | Agent 工具注册表 + PromptRegistry 分层提示词 + 纯函数权限检查（`check_admin` / `check_whitelist`）|
| **基础设施层** | `base/`, `utils/` 各模块 | 对外部 API、数据库、向量存储的封装。`base/` 为纯基础设施包，零外部依赖（服务定位器、ConfigView 基类、Protocol 接口、协议抽象） |

### 2.2 服务定位器模式

所有核心服务（LLM、Memory、OCR、Audit、Meme、ImageCaption、Agent）均通过全局单例 `ServiceRegistry` 管理。

```python
# base/service_registry.py
registry = ServiceRegistry()  # 全局单例

# 注册
registry.register(Services.LLM, OpenAIService())

# 获取（可选服务返回 None，必需服务抛异常）
llm = Services.llm()
```

#### 类型化访问器（推荐用法）

为避免字符串 key 拼写错误和类型不安全，`Services` 类提供类型化类方法访问器：

```python
from base.service_registry import Services

# 可选获取（服务未注册时返回 None）
llm = Services.llm()            # → Optional[LLMService]
mem = Services.memory()         # → Optional[MemoryService]

# 必需获取（服务未注册时抛 RuntimeError）
llm = Services.require_llm()    # → LLMService（非 None 担保）
```

所有核心服务（LLM、Memory、OCR、Audit、Meme、ImageCaption）均有对应的访问器与 `require_*` 变体。

#### ServiceRegistry 进阶 API

```python
# 类型化获取（泛型，返回指定类型）
llm = registry.typed_get(Services.LLM, LLMService)        # 不存在时抛 ServiceNotFoundError
llm = registry.typed_get_or_none(Services.LLM, LLMService)  # 不存在时返回 None

# 服务快照
snapshot = registry.all_services  # → Dict[str, Any] 只读快照

# 测试隔离上下文管理器
with registry.isolate():
    # registry 状态在此块内独立，块外不受影响
    registry.register(Services.LLM, MockLLMService())
    ...
```

这种模式的优势：
- 解耦服务消费者与具体实现，方便替换（如 Mock 服务）。
- 支持热重载：`/重载服务` 时清空注册表、关闭旧服务、重新初始化即可。
- 类型安全：类型化访问器提供 IDE 自动补全和静态类型检查。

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
    participant Router as 自适应路由 (LLM)
    participant Security as 上下文安全扫描 (LLM)
    participant Memory as 长期记忆 (ChromaDB)
    participant LLM as 大语言模型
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
    Ctx->>Parser: 解析引用 / 合并转发
    Parser-->>Ctx: 增强后的用户文本
    NB->>Ctx: check_permission()
    Ctx-->>NB: 权限结果 (群白名单/私聊名单模式)
    alt 无权限
        NB-->>OneBot: 忽略
    end
    NB->>Ctx: check_rate_limit()
    Ctx->>Rate: 检查用户限流
    Rate-->>Ctx: 是否允许
    alt 触发限流
        Ctx-->>NB: 限流提示
        NB-->>OneBot: 发送限流消息
    end
    NB->>Ctx: extract_images()
    Ctx->>Media: 下载消息中的图片
    Media-->>Ctx: 图片二进制数据
    NB->>Ctx: process_images()
    Ctx->>Media: 并发: OCR + 图像描述
    Media-->>Ctx: OCR 文本 & 描述列表
    Ctx->>Ctx: build_final_text (拼接用户文本+OCR+描述)
    NB->>Ctx: audit_input()
    Ctx->>Audit: 输入文本审核
    Audit-->>Ctx: 审核结果
    alt 审核不通过
        Ctx-->>NB: 拒绝回复
        NB-->>OneBot: 发送拒绝消息 (可选)
    end
    NB->>Ctx: route()
    Ctx->>Router: 发送路由提示词
    Router->>LLM: 调用轻量模型
    LLM-->>Router: 复杂度数字 & 注入标志
    Router-->>Ctx: (complexity, is_injection)
    alt 检测到注入
        Ctx-->>NB: 注入拦截
        Note over Ctx: 可选: 自动黑名单计数 + 阈值判定
        NB-->>OneBot: 发送拦截消息 (可选)
    end
    NB->>Ctx: 上下文安全扫描
    Ctx->>Security: 检查多轮对话历史
    Security->>LLM: 分析渐进式攻击
    LLM-->>Security: 安全评估结果
    Security-->>Ctx: 是否安全
    alt 扫描到危险
        Note over Ctx: 可选: 自动黑名单计数 + 阈值判定
        Ctx-->>NB: 清空上下文 / 拦截
        NB-->>OneBot: 发送警告回复 (可选)
    end
    NB->>Ctx: retrieve_memories(complexity)
    Ctx->>Memory: 自适应检索长期记忆
    Memory-->>Ctx: 相关记忆文本列表
    NB->>Ctx: generate_reply(use_agent, complexity)
    alt 普通对话模式
        Ctx->>LLM: 组装系统提示+记忆+上下文+用户消息
        LLM-->>Ctx: 模型回复
    else Agent 模式
        Ctx->>Agent: 启动 Agent 循环 (初始消息 = 当前全局 history 快照的本地副本)
        loop 工具调用
            Agent->>LLM: 调用 (带工具列表)
            LLM-->>Agent: 请求调用工具
            Agent->>Tool: 执行工具 (search_memory / web_search / oni_wiki / oni_rag_search / fetch_url)
            Tool-->>Agent: 工具结果
            Agent->>LLM: 继续对话 (含工具结果)
        end
        LLM-->>Agent: 最终回答
        Note over Agent: ⚠ 不写全局 agent_history
        Agent-->>Ctx: 回复文本 + 本地 pending_history
    end
    NB->>Ctx: audit_output()
    Ctx->>Audit: 输出文本审核
    Audit-->>Ctx: 审核结果
    alt 审核不通过
        Ctx-->>NB: 替换为安全回复
    end
    NB->>Ctx: store_memories()
    Ctx->>Memory: 存入用户消息 (长期)
    Ctx->>Memory: 存入助手回复 (长期)
    Ctx->>Ctx: 更新短期上下文 (含摘要可能)
    alt 存在图片
        Ctx->>Media: 后台存储图片描述到记忆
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
    Note over NB,Ctx: ⚠ Agent 模式：send_reply 成功后才提交历史
    alt Agent 模式且有 pending_history
        NB->>Manager: commit_agent_history()
        Manager->>Manager: per-conversation 锁 → append 本轮 [user_msg, assistant_reply]
        Manager-->>NB: 完成
    end
```

> **机器人昵称获取**：协议前置模式下通过 `BotProtocol.get_self_info()` 获取，传统模式下通过 `Bot.get_login_info()` 获取。若获取失败（网络异常或 API 不支持），默认 fallback 为 `"Bot"`（协议模式）或 `"QQ用户"`（传统模式），合并转发消息时使用此名称作为发送者。

> **⚡ 并发安全：Agent 历史延迟提交**：Agent 模式在运行期间持有 `agent_history` 的本地副本（通过 `get_agent_history()` 快照），不直接写入全局。回复文本通过 `generate_reply()` 以 `(text, pending_history)` 元组返回。`send_reply()` 发送成功后，handler 调用 `commit_agent_history()`，在 per-conversation 粒度的锁保护下执行 **append 而非替换** 操作，将本轮 `[user_msg, assistant_reply]` 附加到全局历史末尾。这样，即使消息 A 和 B 同时到达同一会话且 A 先完成发送、B 后完成发送，最终 `agent_history` 不会丢失任一轮的对话记录。短期上下文（`update_context`）在 `store_memories()` 阶段已写入，不受此延迟影响。

> **🧹 Pipeline 事务性回滚**：`MessageContext` 支持资源跟踪和事务性回滚。管线步骤可通过 `ctx.track_resource(cleanup)` 注册异步清理回调，当异常发生时 handler 调用 `ctx.rollback()` 逆序执行所有已注册清理任务。回滚幂等（多次调用安全）、单任务容错（单个清理失败不阻断其余任务），重置限流标志位。详见 [Pipeline 回滚](#pipeline-事务性回滚) 章节。

### 2.4 配置管理与热重载

配置加载优先级：**.env 环境变量** > **config/settings.json** (WebUI 编辑持久化) > **config/__init__.py** 默认值。

场景化配置预设存储在 `config/presets/` 目录下（5 个独立文件），通过环境变量 `CONFIG_PRESET` 在启动时输出场景信息，仅供参考不会覆盖实际配置，帮助新人快速理解不同场景的合理参数范围。

#### ConfigView 依赖注入（核心架构）

为了避免全局 `config` 对象的直接耦合，项目全面采用 **ConfigView 依赖注入** 模式。所有业务模块通过 `_get_cfg()` 辅助函数动态读取配置，保证热重载生效。

```
[config_loader.py]                       _SettingsMeta 元类自动映射
       │                                 从 config.py 的 UPPER_CASE 常量自动生成
       │                                 220 个 Pydantic 字段，消除重复 Field
       │                                 热重载时 lambda 捕获模块引用而非值
       │
       │  — 仅 config_view.py 内部 from_global() 方法引用 —
       │     （通过 ConfigViewBase 自动 _FIELD_NAMES 映射）
       ▼
[core/config_view.py]                    19 个 ConfigView（_FIELD_NAMES 风格）
       │                                 分布在 base/config_views/service_configs.py / system_configs.py
       │                                 全部继承 base/config_view_base.py 的 ConfigViewBase
       │                                 from_global() 自动通过字段名映射
       │                                 新增 ConfigView 时零样板代码
       ▼
[各业务模块]                             通过 _get_cfg() 读取配置
       │                                 6 个服务类：base/configurable.py 的 Configurable 混入类提供
       │                                 工具模块：模块级 _get_cfg() 函数
       │                                 每次调用 = 最新配置，热重载 100% 兼容
       ▼
[运行时行为]
```

**Settings 元类** (`config/config_loader.py`)：

```python
class _SettingsMeta(type(BaseSettings)):
    """元类：自动从 config.py 发现 UPPER_CASE 常量并生成对应字段"""

    def __new__(mcs, name, bases, namespace, **kwargs):
        for const_name in dir(default_config):
            if const_name.isupper() and const_name not in ('CONFIG_PRESETS',):
                field_name = const_name.lower()
                # 自动生成 Field(default_factory=lambda: getattr(mod, name))
                # lambda 捕获模块引用而非值，确保热重载工作
                namespace[field_name] = Field(
                    default_factory=lambda name=const_name, mod=default_config:
                        getattr(mod, name)
                )
```

这种设计确保 **config.py 是默认值的唯一真实来源（Single Source of Truth）**。新增配置只需在 `config.py` 添加一个常量，Pydantic 字段和 ConfigView 自动映射无需任何额外代码。热重载时 lambda 通过模块引用读取当前值，而非在类创建时固化。**注意**：每个模块的 ConfigView 只需声明自己需要的字段（接口隔离原则），而非全部 230+ 个字段。

**ConfigViewBase** (`base/config_view_base.py`)：
```python
class ConfigViewBase:
    _FIELD_NAMES: ClassVar[Optional[List[str]]] = None

    @classmethod
    def from_global(cls: type[T]) -> T:
        from config.config_loader import config as cfg
        vals = {name: getattr(cfg, name) for name in cls._FIELD_NAMES}
        obj = cls.__new__(cls)
        object.__setattr__(obj, '_values', vals)
        return obj
```

**Configurable 混入类** (`base/configurable.py`)：
```python
class Configurable:
    _config_cls = None         # 子类声明对应的 ConfigView 类

    def __init__(self, cfg=None):
        self._cfg = cfg        # 支持注入（测试用）

    def _get_cfg(self):
        if self._cfg is not None:
            return self._cfg
        return self._config_cls.from_global()  # 生产环境自动读取全局配置
```

ConfigView 类清单（19 个，定义在 `base/config_views/service_configs.py` 和 `system_configs.py` 中。所有类使用 `_FIELD_NAMES` 风格声明字段，无需 dataclass 装饰器）：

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
| `MessageContextConfig` | `pipeline/message_context.py`（协议无关编排器） |
| `ContextManagerConfig` | `pipeline/manager.py`（短期上下文管理） |
| `ContextConfig` | `pipeline/parser.py`, `message_sender.py` |
| `SecurityScanConfig` | `pipeline/security.py`（多轮对话安全扫描） |
| `ToolConfig` | `core/tools/web_search.py`, `search_memory.py`, `fetch_url.py` |
| `HandlerConfig` | `handlers/`, `commands/` |
| `WebUIConfig` | `webui/` |
| `NetworkConfig` | `utils/throttle/`, `utils/network/`, `utils/media/` |
| `WeChatConfig` | `handlers/wechat_bridge.py` |
| `EntryConfig` | `bot.py`, `config/logging_config.py`, `scripts/export_memory.py` | `log_level`, `log_format`（支持 `text` / `json`）

关键设计原则：
- 所有 ConfigView 类使用 `_FIELD_NAMES` 风格声明字段，纯 Python 类无需 dataclass 装饰器。
- `from_global()` 通过 `ConfigViewBase` 基类提供，通过 `__getattr__` 代理到 `_values` 字典，使用**延迟导入**（函数内 `import`）避免循环依赖。
- 仅 `EntryConfig` 在启动时一次性读取（`HOST`、`PORT`、`LOG_LEVEL` 等需重启生效），其余均通过 `_get_cfg()` 动态读取。
- 5 个核心服务类（LLM / Memory / Agent / OCR / Audit）通过 `Configurable` 混入类获得统一 `_get_cfg()` 并支持测试注入。
- 新增 ConfigView 时仅需声明字段列表，无需编写任何映射代码。

```
[config_loader.py]
    │
    ├─ .env                   (高优先级，手动编辑)
    │
    ├─ config/settings.json   (中优先级，WebUI 写入)
    │
    ├─ config/presets/        (场景化预设模板，仅供参考)
    │   ├── minimal.py
    │   ├── balanced.py
    │   ├── full.py
    │   ├── performance.py
    │   └── debug.py
    │
    └─ config/__init__.py     (低优先级，默认值，单一真实来源)
```

**热重载机制** (`/重载服务` 或 WebUI 保存)：
1. 重新加载配置（`reload_settings()`），重新读取 `.env` + `settings.json`。
2. 清空缓存注册表（`clear_all_caches()`），释放旧资源。
3. **蓝绿模式创建新服务**：按顺序依次创建 OCR → 审核 → LLM → 记忆 → 表情包 → 图像描述 → Agent → 微信桥接的新实例。若 **LLM 服务创建失败**，整个重载回滚，旧服务保持不变（系统继续使用旧配置运行）。
4. **原子切换**：新服务全部就绪后，构建全新的注册表 dict 一次性替换 `registry._services`（`clear() + re-register` 之间存在短暂的无服务窗口，蓝绿模式消除了这一窗口）。
5. **延时关闭旧服务**：切换完成后，逐一关闭旧服务（调用 `close()`），任何关闭失败不影响已上线的新服务。
6. 执行 `gc.collect()` 并尝试回收内存碎片（对 Linux 7×24 运行进程有价值，保留此项）。

关键改进（蓝绿模式相比旧的事务性重载）：
- **零停机窗口**：旧服务持续服务直到新服务就绪
- **关闭容错**：旧服务关闭异常不会导致回滚或服务中断
- **原子切换**：单次 dict 赋值，无中间状态

**配置热重载元数据**：后端 API 返回的每个配置项包含 `"needs_restart": bool` 字段，与可见性 `read_only` 正交。`read_write` 且 `needs_restart=true` 的字段（如 `host`, `port`）在 WebUI 中可修改，但会标注"修改后需重启才能生效"。

**缓存注册表** (`utils/infra/cache_registry.py`) 要求所有使用全局可变状态（字典、TTLCache、deque 等）的模块注册清理函数，确保热重载后状态清零。

**全局状态容器** (`utils/state/domains.py`) 集中管理所有跨模块的全局可变状态，各域类委托到独立状态模块：

```python
from utils.state.domains import GlobalState
state = GlobalState()  # 全局单例
# 容器属性：state.cache_cleaners / state.conversation_context / state.circuit_breakers
#           state.global_requests / state.user_limits / state.processed_message_ids
#           state.cache_usage (cache_read_tokens, cache_miss_tokens, hit_rate)
state.reset()          # 一键清理所有状态（测试用）
state.stats()          # 返回各容器大小统计
```

设计原则：
- **集中不耦合**：状态集中声明，各模块仍自行管理业务逻辑。
- **域分离**：每个状态域有独立清理接口，支持按域重置。
- **可观测**：`stats()` 方法返回所有容器当前大小。
- **可重置**：`reset()` 方法用于测试清理和热重载。

---

## 四、架构设计决策（ADR）

### ADR-1: FTS5 而非 Elasticsearch

**背景**: 需要为长期记忆实现全文搜索。

**决策**: 使用 SQLite FTS5。
- 零依赖：FTS5 是 SQLite 编译组件，无需额外部署
- 性能足够：单表 10 万条级别查询 < 50ms
- 轻量运维：数据库文件打包备份，无集群管理成本
- 不足补偿：通过 CJK 重叠度评分和可选 Rerank 服务补偿语义理解

### ADR-2: 伪 QQ 映射（微信桥接）

**背景**: 微信用户 ID 格式与 QQ 号不同，但核心业务代码基于 QQ 号设计。

**决策**: 微信 user_id → hash(wechat_fake_qq_base + hash_offset)。
- 零改动：无需修改权限、记忆、限流等业务代码
- 可逆：映射稳定且可追溯
- 冲突避免：使用 800000000 开始的号段远离真实 QQ 号
- 限制：映射后的伪 QQ 号需手动加入 ALLOWED_FRIEND_IDS

### ADR-3: 文件记忆而非纯向量库

**背景**: 需要为 LLM 提供长期记忆。

**决策**: 文件系统 + FTS5（默认），ChromaDB 为可选后端。
- 零外部依赖：仅需 aiosqlite，无需 Docker 容器
- 安装即用：克隆→安装→启动，三步完成
- 混合检索：FTS5 + 排序公式 + 可选 Rerank
- 可切换：`memory_backend=chromadb` 一键切换

### ADR-4: NoneBot 绑定限定于单文件

**背景**: NoneBot 2 是插件化框架，典型使用方式是多文件注册。

**决策**: 所有 NoneBot 绑定集中在 `core/event_bindings.py`。
- 测试便利：handler 和 command 是纯函数，无 NoneBot 依赖即可测试
- 移植性：若更换框架，只需替换一个绑定文件
- 代价：`event_bindings.py` 较集中，通过 `__import__` 动态导入 handler 模块

### ADR-5: ServiceRegistry 服务定位器模式

**背景**: 多个服务之间存在复杂依赖关系。

**决策**: 使用 `ServiceRegistry`（服务定位器模式）而非构造函数 DI 注入。
- 惰性加载：`MessageContext` 在需要时才获取服务，避免初始化循环依赖
- 可替换性：启动时通过 `registry.register` 切换实现
- 测试性：可 `registry.register(Services.XXX, mock_service)` 轻松 Mock
- 不足：全局可变状态，但通过 `get_or_none`（返回 None 而非报错）降低耦合

### ADR-6: ConfigView 模式

**背景**: 120+ 配置项，需要热重载支持。

**决策**: 19 个 ConfigView（`_FIELD_NAMES` 风格） + 统一 `from_global()` 惰性读取。
- 按域分组：高内聚
- 惰性计算：首次访问时从 Settings 单例读取
- 热重载透明：配置更新 → Settings 更新 → ConfigView 自动获取最新值
- 类型安全：Pydantic 校验 + `_FIELD_NAMES` 声明式字段清单
- 零样板代码：无需手写 `@dataclass` 装饰器，纯 Python 类 + `_FIELD_NAMES` 列表即可

### ADR-7: 12 步消息管线

**背景**: 消息处理涉及多个步骤（权限、OCR、审核、路由、回复等）。

**决策**: 12 个独立步骤通过 `MessageContext` 编排。
- 单一职责：每步只做一件事，便于测试和替换
- 可编排：可在中间插入新步骤
- 错误隔离：各步骤捕获自身异常，不阻断整个管线
- 透明可见：`final_text`、`captions` 等中间结果可审计

#### Pipeline 事务性回滚

`MessageContext` 在三个阶段支持资源跟踪和事务性回滚：

1. **注册**：管线步骤调用 `ctx.track_resource(cleanup)` 注册异步清理回调（如释放临时文件、撤销 API 调用副作用）
2. **回滚触发**：`handlers/message.py` 在 `RateLimitExceeded`、`OpenAIError`、`Exception` 三个异常分支中，在 `finish` 调用前执行 `await ctx.rollback()`
3. **清理**：按注册顺序**逆序**执行所有清理任务，重置限流标志位

```python
# 管线步骤中的使用示例
async def some_step(ctx: MessageContext):
    temp_file = create_temp_resource()
    ctx.track_resource(lambda: cleanup_temp(temp_file))
    ...
```

设计保证：
- **幂等性**：多次调用 `rollback()` 安全，第二次调用时清理列表已清空
- **单任务容错**：单个清理任务失败仅记录日志，不阻断其余任务
- **限流复位**：无论是否注册了清理任务，`rollback()` 都会重置 `_is_rate_limited` 标志

> 关于更多可靠性设计细节（熔断器参数、超时重试、降级策略明细），见 [附 E：可靠性设计](#附-e可靠性设计)。

### 2.5 安全体系

安全防护采用**六层过滤**：[本地黑名单 → PII 检测 → 百度文本审核 → 注入检测 → 上下文安全扫描 → 自动黑名单](security.md)。

| 层级 | 组件 | 职责 |
|------|------|------|
| 本地过滤 | `audit.py` | 关键词黑名单替换 |
| PII 检测 | `audit.py` | 邮箱/手机/身份证/API Key 正则匹配 |
| 云端审核 | 百度内容审核 API | 政治敏感、色情、暴力检测 |
| 注入检测 | adaptive_router | 轻量 LLM 判断指令注入 |
| 上下文扫描 | `security.py` | 多轮渐进式攻击检测 |
| 自动黑名单 | `auto_blacklist.py` | 累计触发阈值后自动拉黑并热重载 |

> 详见独立文档：[安全体系](security.md)。

### 2.6 Agent 工具调用

Agent 基于 OpenAI Function Calling 实现工具调用循环。

```python
# core/services/agent.py
class AgentService(Configurable):
    tool_registry = ToolRegistry()
    # 已注册: SearchMemoryTool, WebSearchTool, OniWikiTool(持久缓存+懒更新),
    #         OniRagSearchTool, FetchUrlTool(URL 内容获取), SystemTimeTool

    # 逐工具启用开关（从 ToolConfig 读取）
    def get_tools(self) -> List[Dict[str, Any]]:
        cfg = ToolConfig.from_global()
        enable_map = {
            "search_memory":  cfg.enable_search_memory,
            "web_search":     cfg.enable_web_search,
            "query_oni_wiki": cfg.enable_query_oni_wiki,
            "oni_rag_search": cfg.enable_oni_rag_search,
            "fetch_url": cfg.enable_fetch_url,
            "get_system_time": cfg.enable_get_system_time,
        }
        return [func for func in self.tool_registry.to_openai_functions()
                if enable_map.get(func["function"]["name"], True)]

    # 工具执行：含 RTK 实时裁剪 + 超时保护
    async def execute_tool(self, tool_name, arguments, conversation_id) -> str:
        tool = self.tool_registry.get(tool_name)
        result = await asyncio.wait_for(tool.execute(**arguments),
                                        timeout=self._get_cfg().agent_tool_timeout)
        if tool.enable_rtk:
            filtered, saved = tool.output_filter(result)  # RTK 裁剪
            result = filtered
        return result

    async def run(self, initial_messages, conversation_id, ...):
        messages = self._sanitize_messages(initial_messages)  # 清理孤立 tool 消息
        while iteration < max_iterations:
            tools = self.get_tools()       # 获取启用的工具列表
            response = await llm_service.call_with_tools(messages, tools)
            if response.tool_calls:
                results = await asyncio.gather(...)  # 并行执行
                messages.extend(results)
                messages = self._sanitize_messages(messages)  # 再次清理
                asyncio.create_task(self.warm_cache(...))
            else:
                return response.content
```

**新增优化**：
- **RTK 实时输出过滤**：`AgentService.execute_tool()` 调用 `BaseTool.output_filter()` 对工具结果实时裁剪冗余文本，并通过 `warm_cache_chars_threshold` 控制是否预热缓存。
- **消息序列清理 `_sanitize_messages()`**：遍历消息序列，将缺失对应 `tool_calls` 的孤立 tool 消息转为普通 assistant 消息，防止 API 因格式错误抛出异常。在 `run()` 入口和每次工具结果追加后均执行清理。
- **逐工具启用开关**：`get_tools()` 从 `ToolConfig` 读取各工具的启用状态，已禁用的工具不会暴露给 LLM，实现细粒度功能控制。
- **缓存预热 warm_cache**：单轮工具结果总字符超阈值时，异步发送 max_tokens=2 请求触发 Provider 缓存写入，减少下一轮 API 调用的 cache miss。
- **缓存用量追踪**：`LLMService._record_usage()` 在每次 API 响应中提取 `cache_read_tokens` / `cache_miss_tokens`，低于阈值时输出预警日志。

**工具注册** (`core/tools/`)：
- 所有工具继承 `BaseTool`，提供 `name`, `description`, `parameters`, `execute`, `output_filter`。
- `ToolRegistry` 统一管理，自动生成 OpenAI 格式的函数定义。
- `requires_conversation_id` 标记控制是否自动注入会话 ID。

### 2.7 限流与重试

- **用户级限流**：基于用户 ID 的滑动窗口，内存计数（已注册缓存清理器）。
- **全局 API 限流**：控制所有 LLM API 请求的总频率。
- **重试**：使用 `tenacity` 库，装饰器 `common_retry_with_5xx` 对可重试异常（网络超时、5xx 状态码）进行指数退避重试，不可重试错误（审核失败、权限错误）则直接抛出。

### 2.8 项目统计数据

| 指标 | 数值 |
|------|------|
| 协议抽象定义 | 3（message.py / events.py / bot_protocol.py） |
| 内置协议适配器 | 2（OneBot V11 + 微信 WeChat） |
| ConfigView 数据类 | 19 个（`_FIELD_NAMES` 风格，全部继承 ConfigViewBase，自动映射） |
| 后端专属配置 | CommonMemoryConfig（共享）→ FileMemoryConfig / ChromaMemoryConfig（子类） |
| 服务类使用 Configurable 混入 | 5（LLM / Memory / Agent / OCR / Audit） |
| 命令模块使用装饰器 | 4（@require_admin / @require_whitelist / @command_error_handler） |
| 模块级 _get_cfg() 函数 | 14（工具模块 / WebUI 模块） |
| 可配置参数（Pydantic Settings） | 230+（自动从 config.py 常量映射） |
| 手动 Field 声明 | 0（_SettingsMeta 元类消除全部重复 Field） |
| 熔断器保护的外部服务 | 2（ChromaDB / DashScope embedding） |
| ServiceRegistry 核心服务 | 8 |
| 统一异常层次结构 | 1（JstartError ← 6 个子类） |
| Agent 工具 | 7（search_memory / web_search / oni_wiki(持久缓存+懒更新) / oni_rag_search / fetch_url / system_time + rtk_filter 工具） |
| 全局可变状态容器 | 6（对话上下文 / 限流 / 熔断器 / 消息去重 / 缓存清理器 / 缓存用量） |
| 一次性清理函数 | state.reset() 覆盖全部 |
| 场景化配置预设 | 5（minimal / balanced / full / performance / debug，独立文件） |
| 测试文件数 | 30 |

#### 2.6.3 表情映射系统（Expression Mapping）

`[表情:标签]` 标记通过**五级回退链**实现表情发送：本地图片 → QQ 商城表情 → QQ 小黄豆 → Unicode emoji → 静默。详见独立文档：[表情包系统](meme-system.md)。

---

## 三、前端架构

前端采用 **React 19 + TypeScript + Vite** 构建，组件库为 **Ant Design 6**。

### 3.1 技术栈

| 类别 | 技术 |
|------|------|
| 框架 | React 19 |
| 语言 | TypeScript 5 |
| 构建 | Vite 8 |
| UI 组件 | Ant Design 6 |
| 路由 | React Router 7 |
| HTTP | Axios |
| 样式 | CSS Modules + 全局 CSS |

### 3.2 路由设计

```tsx
<Routes>
  <Route path="/login" element={<Login />} />
  <Route element={<ProtectedRoute />}>   {/* 需登录 */}
    <Route path="/" element={<Dashboard />} />
    <Route path="/memes" element={<MemeManage />} />
    <Route path="/logs" element={<Logs />} />
    <Route path="/settings" element={<Settings />} />
  </Route>
</Routes>
```

- `ProtectedRoute` 检测 `localStorage` 中的 token，无 token 则重定向到 `/login`。
- 登录成功后 token 存储在 localStorage，由 axios 拦截器自动在请求头附加 `Authorization: Bearer <token>`。

### 3.3 组件结构

```
App
├── Login
├── ProtectedRoute → AppLayout
│   ├── Dashboard
│   │   └── Hitokoto
│   ├── MemeManage
│   │   └── 表格、上传弹窗、预览
│   ├── Logs
│   │   └── ResizableHeader (可拖拽列宽)
│   └── Settings
│       ├── Tabs (按类别分组)
│       ├── ConfigCard (单个配置分区)
│       │   └── FieldRenderer (根据类型渲染表单控件)
│       └── configSections / fieldConfig (配置元数据)
```

### 3.4 状态管理

- **系统状态**：`useStatus` Hook 自动轮询 `/api/status/` 接口，10 秒刷新。
- **表情包列表**：使用本地 state 管理分页、排序、过滤。
- **配置编辑**：`Settings` 页面使用 Ant Design `Form` 托管全部字段，通过 `onValuesChange` 追踪修改项，提交时仅发送变化的字段。使用 `configTransform` 工具转换布尔/数字列表等类型。

### 3.5 接口服务层

所有 API 请求均通过 `src/utils/request.ts` 中的 axios 实例发起，自动处理 token 注入、响应解包、401 跳转。服务函数（`services/auth.ts`, `services/status.ts` 等）封装具体的业务接口，并使用 TypeScript 泛型提供类型安全。

```typescript
// services/config.ts
export const getConfigs = () => request.get<ConfigMap>('/config/');
export const updateConfigs = (updates: Record<string, any>) => request.put<{message: string}>('/config/', updates);
```

---

## 四、数据持久化

### 4.1 长期记忆（门面模式 + 双后端）

记忆系统通过 `MemoryService` 门面（`core/services/memory.py`）统一对外接口，
根据 `memory_backend` 配置自动选择后端实现：

- `memory_backend = "file"`（默认）：`FileMemoryBackend`（`memory/file_backend.py`）
- `memory_backend = "chromadb"`：`ChromaMemoryBackend`（`memory/chroma_backend.py`）

所有后端实现在 `memory/` 包中统一管理：

| 文件 | 职责 |
|------|------|
| `base.py` | `MemoryBackend` 抽象基类 + `generate_summary()`/`rewrite_query()` 共享函数 |
| `chroma_backend.py` | ChromaDB HTTP 客户端向量检索实现 |
| `file_backend.py` | JSONL + FTS5 文件记忆核心 CRUD（默认后端） |
| `file_utils.py` | jieba 分词扩展 / 重要性评分 / 事实提取工具 |
| `file_personality.py` | 人格文件生成 + 实体关系图谱提取 mixin |
| `file_maintenance.py` | 摘要循环 / 备份 / SQLite 维护 mixin |
| `file_admin.py` | 管理接口 mixin（WebUI CRUD + 导出） |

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
        Msg->>Backend: search_adaptive(query, complexity)
        alt complexity=0
            Backend->>FTS: MATCH 查询 (top_k=3)
        else complexity=1
            Backend->>FTS: MATCH 查询 (top_k=5) + 查询改写
        else complexity=2
            Backend->>FTS: MATCH 查询 (top_k=10) + 多路召回
            Backend->>FTS: 重排序 (Rerank API)
        end
        FTS-->>Backend: 相关文本 (按时间衰减+重要性排序)
        Backend-->>Msg: 记忆文本列表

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
- **检索**：支持按复杂度分级检索（`search_adaptive`），复杂问题启用多路召回 + 重排序（Rerank）。`search_memory` Agent 工具支持跨会话检索（`global_search=True`）、精确实体知识检索（`entity` 参数）、来源类型过滤（`source_type`），以及实体关系表 `search_by_entity()` 方法。
- **事实提取**：对话时即时从用户消息中提取身份、偏好等事实，存入内存缓冲 `_recent_facts` 并同时持久化到 `personality/recent_facts.json`（原子写入），重启不丢失。
- **热迁移**：短期上下文淘汰时，高重要性消息自动写入长期记忆 FTS 索引，减少有价值信息流失。
- **叙事摘要**：人格文件重写时，调用 LLM 生成有温度的叙事性记忆总结（注入完整角色设定 `SYSTEM_PROMPT`），追加到 `core_facts.md` 的 `## 记忆` 章节。
- **实体提取**：后台摘要任务生成摘要后，调用 LLM 结构化提取实体和关系，存入 `memory_entities` + `memory_relations` 表，支持精确知识检索（如"小明喜欢什么"）。
- **跨模态**：图片描述写入时标记 `source_type='image_description'`，检索时可选 `source_type` 过滤。WebUI 提供 `GET /api/memory/timeline` 按时间线浏览记忆。
- **切换**：通过配置 `MEMORY_BACKEND=chromadb` 可回退到原有 ChromaDB 向量检索方案。

### 4.2 表情包 (SQLite)

表情包系统使用 SQLite 存储元数据、JSON 映射表情表、五级回退链发送。详见独立文档：[表情包系统](meme-system.md)。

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

当图片 URL 无法从消息段直接获取时，使用 `one_bot_api_base` 拼接 OneBot HTTP API 路径 `{base}/data/images/{file}` 作为图片下载地址。此配置在 `NetworkConfig` 中定义，由 [media.py](../utils/media/media.py) 中 `extract_images_from_event()` 的 fallback 路径使用。

在 Docker 部署场景中，`container_host_home_map` 用于将表情包文件从宿主机路径映射为容器内可访问路径，由 `get_container_path()` 函数处理。

### 5.3 进程守护与运维

| 组件 | 位置 | 说明 |
|------|------|------|
| 主进程守护 | `/etc/systemd/system/jstart.service` | 崩溃自动重启（`Restart=always`） |
| 进程守护 | systemd（jstart.service）                    |
| 日志轮转 | `/etc/logrotate.d/jstart` | **每日轮转并自动重启服务**，轮转时调用 `mask_log.py` 脱敏 |
| Nginx 前端 | `/etc/nginx/sites-available/jstart-webui` | 静态文件托管 + `/webui/api` 反向代理 + SPA fallback |
| 快速操作 | `botctl` | shell 脚本，封装 start/stop/restart/logs 等常用命令 |

所有模板均嵌入在项目源文件中（`bot.py`、`adapters/wechat/bot.py`、`scripts/mask_log.py` 末尾注释）。详细运维指南见 [快速开始 → 运维文件速查](quick-start.md#8-运维文件速查)。

---

## 六、扩展指南

扩展 Jstart 添加新服务、Agent 工具、命令、协议适配器的方法详见独立文档：[二次开发指南](dev-guide.md)。

| 任务 | 涉及文件 | 简要步骤 |
|------|----------|----------|
| 添加新服务 | `base/config_views/` + `core/services/` | 定义 ConfigView → 实现服务（Configurable 混入）→ 注册 ServiceRegistry |
| 添加新工具 | `core/tools/` | 继承 BaseTool → 导出 → 注册到 agent._tool_registry（内置 7 个工具：search_memory / web_search / oni_wiki / oni_rag_search / fetch_url / system_time / rtk_filter） |
| 添加新命令 | `commands/` | on_command → 装饰器 → 导入 bot.py |
| 添加协议适配器 | `adapters/` | 实现 BotProtocol → 事件转换 → 消息转换 |
| 管理缓存/状态 | `utils/state/cache_cleaners.py`, `utils/state/conversation_store.py` 等 | 直接 import 独立模块（见下方"七、全局状态管理"） |

---

## 七、全局状态管理

所有全局可变状态在 Phase 3 重构后已拆分为独立模块，不再经过 `GlobalState` 上帝对象：

| 状态域 | 模块 | 核心导出 |
|--------|------|----------|
| 会话短期上下文 | `utils/state/conversation_store.py` | `get_context()`, `get_lock()`, `clear()` |
| 缓存清理器注册表 | `utils/state/cache_cleaners.py` | `register()`, `clear_all()` |
| 消息去重 | `utils/state/message_dedup.py` | `processed_message_ids`, `active_handlers` |
| 限流（全局+用户级）| `utils/throttle/throttle.py` | `check_global_rate_limit()`, `is_rate_limited()` |
| 熔断器注册表 | `utils/infra/circuit_breaker.py` | `get_or_create_cb()`, `register_cb()` |
| LLM 缓存用量 | `utils/state/cache_usage.py` | `tracker` 单例 |
| Agent 压缩历史 | `utils/state/compaction.py` | `record()`, `get_backoff_count()`, `CompactionHistoryEntry` |

---

## 附 A：启动生命周期与状态机

描述 bot.py 启动到服务就绪的完整时序、MessageContext 状态机和 FileMemoryBackend 数据状态流。

### A.1 启动初始化时序

启动流程由 `core/application.py` 的 `Application` 类封装。包含 8 个阶段：

```
Application.run()
  ├── Phase 0: bootstrap()
  │   ├── sync_webui_editable_fields()    // 从 FIELD_VISIBILITY 推导字段分类
  │   ├── EntryConfig.from_global()       // 读取配置
  │   ├── setup_root_logger()             // 配置 loguru 日志
  │   ├── validate_field_visibility()     // 校验字段分类一致性
  │   └── 返回 EntryConfig
  │
  ├── Phase 1: init_nonebot(cfg)
  │   ├── nonebot.init()
  │   ├── driver.register_adapter(ONEBOT_V11_ADAPTER)
  │   └── setup_nonebot_log_level()
  │
  ├── Phase 2: init_services()
  │   └── init_all()  // 由 _SERVICE_TABLE 数据驱动，顺序：
  │       ├── OCR 服务 (可选)
  │       ├── 审核服务 (可选)
  │       ├── LLM 服务 ★ 关键路径 (失败时注册 MockLLMService 降级)
  │       ├── 记忆服务 (可选)
  │       ├── 表情包服务 (可选)
  │       ├── 图像描述服务 (可选)
  │       ├── Agent 服务 (始终注册)
  │       └── 微信桥接 (可选)
  │
  ├── Phase 3: validate_config()
  │   └── 运行时校验，失败仅记录日志
  │
  ├── Phase 4: bind_handlers()
  │   ├── import handlers.message
  │   └── bind_all()  // dispatcher 注册纯函数处理器
  │
  ├── Phase 5: mount_webui() (可选)
  ├── Phase 6: mount_wechat() (可选)
  │
  └── Phase 7: run() (阻塞)
      ├── driver.run()  // 进入事件循环
      ├── on_bot_connect: 日志记录 (5s 去重)
      └── handle_global_exception: 全局异常处理器
```

配置优先级：
```
高优先级                    低优先级
  .env 文件 → settings.json → config/fields/*.py 默认值
    (手动)      (WebUI编辑)    (代码内定)
```

异常回退点：

| 阶段 | 失败条件 | 回退行为 |
|------|---------|---------|
| Phase 2 LLM | 初始化失败 | 注册 MockLLMService，返回"AI服务不可用" |
| Phase 2 记忆 | ChromaDB 连接失败 | 抛出异常，跳过注册（建议使用 file 后端） |
| Phase 2 表情包 | 创建失败 | 跳过注册 |
| Phase 2 微信 | SDK 未安装 | 跳过注册 |
| Phase 5 WebUI | 模块导入失败 | 跳过挂载 |
| Phase 4 bind | 单个处理器注册失败 | 跳过该处理器，其余正常 |

### A.2 MessageContext 状态机

完整 12 步管线状态转换：

```
[*] → created → initialized → perm_checked → rate_checked → image_extracted
      → image_processed → text_built → input_audited → routed → reply_generated
      → output_audited → memory_stored → reply_sent → agent_committed → [*]
```

详细步骤表：

| 步骤 | 方法 | 输入 | 输出 | 异常分支 |
|------|------|------|------|---------|
| 1 | `initialize()` | event/bot | bot_nickname, user_text | Bot API 异常 → 默认昵称 |
| 2 | `check_permission()` | conversation_id, is_group, raw_text | bool | False → abort |
| 3 | `check_rate_limit()` | user_id | bool | False → abort |
| 4 | `extract_images()` | event | images_data | HTTP 错误 → 跳过 |
| 5 | `process_images()` | images_data | ocr_text, captions | 服务异常 → 跳过 |
| 6 | `build_final_text()` | user_text, ocr, captions | final_text | 纯组装 |
| 7 | `audit_input()` | final_text | bool | 失败 → abort; 服务异常 → 放行 |
| 8 | `route()` | final_text | (complexity, use_agent) | 服务异常 → 降级 |
| 9 | `generate_reply()` | use_agent, complexity | (reply, pending_history) | LLM 错误 → 返回错误消息 |
| 10 | `audit_output()` | reply | bool | 不通过 → 替换文本; 异常 → 放行 |
| 11 | `store_memories()` | reply | None | 异常 → 跳过 |
| 12 | `send_reply()` | reply, send_func | bool | 失败 → False |
| 13 | `commit_agent_history()` | pending_history | None | 仅 Agent 模式 |

路由决策树：

```
复杂度 0 (简单聊天) → 是否启用 Agent 由 agent_enable_complexity 控制
复杂度 1 (中等问题) → 默认启用 Agent + 可能触发工具调用
复杂度 2 (复杂问题) → 增加 RAG 检索数量 (rag_deep_top_k)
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

---

## 附 B：并发与异步模型

### B.1 异步/同步划分

**异步非阻塞操作**（不进线程池，纯 asyncio）：
- LLM API 调用：`openai.AsyncOpenAI + httpx.AsyncClient`
- HTTP 请求（OCR/审核/Rerank/IQS）：`httpx.AsyncClient`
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

### B.4 Agent 并发安全

Agent 模式并发安全设计要点：
1. `generate_reply` 不写入全局状态，仅返回本地历史副本
2. `commit_agent_history` 在 `send_reply` 成功后调用，受 per-conversation 锁保护
3. 同一会话的多条并发消息各自持有独立 Agent 循环
4. 锁仅作用于 append 操作，不会序列化整个对话流程

### B.5 无锁模块级状态

以下模块使用全局变量但无需锁：
- Token 计数器：仅 Agent 单线程写入
- 压缩历史记录：仅 Agent 单线程访问
- 清理器列表：仅启动时注册

---

## 附 C：关键算法

### C.1 FTS5 查询构建

```
build_fts_query(raw_query, enhanced_search):
  1. 分词扩展: jieba.lcut() 提取长度≥2 中文词，与原始查询拼接
  2. 分词 + 转义: 去双引号 → 替换 FTS5 特殊字符([]()*^$~{}:&|!?) → 双引号包裹
  3. OR 拼接: "词1" OR "词2" OR "词3"
```

### C.2 记忆排序公式

```
final_score =
    w_time × exp(-0.1 × age_days) +        # 时间衰减 (默认权重 0.3)
    w_importance × importance +              # 重要性 (默认 0.1)
    w_access × log(1 + access_count) +       # 访问频率 (默认 0.1)
    role_bonus +                             # 角色加成 (默认 0.1)
    cjk_boost                                # CJK 重叠加分 (overlap_ratio × 0.3)
```

### C.3 多路召回合并

当 `rag_enable_multi_recall=True` 时，使用多个 top_k 值分别检索后合并去重。例如 `[5] + [5, 8, 15] = [5, 5, 8, 15]`，结果按首次出现顺序保留。

### C.4 重要性估算 (guess_importance)

| 匹配规则 | 重要性分 |
|---------|---------|
| "我叫"/"我是"/"我的名字" | 0.8 |
| "我喜欢"/"我讨厌"/"我住在" | 0.7 |
| 长度 > 100 字符 | 0.5 |
| 默认 | 0.0 |

### C.5 表情标签匹配

`match_expression()` 五级解析链：
1. `[表情:标签]` 显式标记 → 精确匹配
2. 消息文本关键词 → LIKE 匹配
3. 同义词映射 → 替换后匹配
4. 情绪分类（关键词词典）→ 返回对应标签
5. 全库随机（兜底）

### C.6 Agent 水位管理

```
_calc_water_level(last_prompt_tokens, context_window_size):
  score = last_prompt_tokens / context_window_size
  if score >= auto_compact_pct → "red"    (默认 75%)
  elif score >= water_level_yellow_ratio → "yellow" (默认 50%)
  else → "green"

水位处理:
  red    → 自动压缩（LLM 生成摘要，替换历史消息）
  yellow → 工具对回收（压缩可回收的工具调用对）
  green  → 正常进行
```

### C.7 SQLite PRAGMA 优化

```sql
PRAGMA cache_size = -{sqlite_cache_size_kb};  -- 默认 -1000 (1000 KB)
PRAGMA temp_store = {sqlite_temp_store};       -- 默认 FILE
```

---

## 附 D：数据库 Schema 定义

### D.1 文件记忆索引库 (memory_index.db)

**FTS5 全文搜索虚拟表**：
```sql
CREATE VIRTUAL TABLE memory_fts USING fts5(
    conversation_id, role, content, timestamp, source_type,
    tokenize='unicode61'
);
```

**元数据表**：
```sql
CREATE TABLE memory_meta (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id TEXT UNIQUE NOT NULL,          -- {conv_id}_{timestamp_ms}_{role}
    conversation_id TEXT NOT NULL,
    role TEXT NOT NULL,
    source_type TEXT NOT NULL DEFAULT 'message',  -- message | image_description | summary
    timestamp REAL NOT NULL,
    user_id TEXT DEFAULT '',
    user_name TEXT DEFAULT '',
    importance REAL DEFAULT 0,            -- 0.0 ~ 1.0
    access_count INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now'))
);
CREATE INDEX idx_meta_conv ON memory_meta(conversation_id);
CREATE INDEX idx_meta_type ON memory_meta(source_type);
CREATE INDEX idx_meta_time ON memory_meta(timestamp);
```

**实体表**：
```sql
CREATE TABLE memory_entities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    entity_type TEXT NOT NULL,   -- person | location | preference | concept | event
    aliases TEXT DEFAULT '[]',   -- JSON 数组
    user_id TEXT DEFAULT '',
    conversation_id TEXT DEFAULT '',
    first_seen REAL, last_seen REAL, mention_count INTEGER DEFAULT 1,
    UNIQUE(name, entity_type, user_id)
);
```

**关系表**：
```sql
CREATE TABLE memory_relations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_id INTEGER REFERENCES memory_entities(id),
    predicate TEXT NOT NULL,     -- 住在 | 喜欢 | 讨厌 | 是 ...
    object_id INTEGER REFERENCES memory_entities(id),
    confidence REAL DEFAULT 1.0, timestamp REAL, conversation_id TEXT DEFAULT ''
);
```

### D.2 表情包数据库 (memes.db)

```sql
CREATE TABLE IF NOT EXISTS memes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_hash TEXT UNIQUE NOT NULL,
    file_path TEXT NOT NULL,
    source TEXT,
    group_id INTEGER,
    user_id INTEGER,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    usage_count INTEGER DEFAULT 0,
    last_used TIMESTAMP
);

CREATE TABLE IF NOT EXISTS tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL
);

CREATE TABLE IF NOT EXISTS meme_tags (
    meme_id INTEGER,
    tag_id INTEGER,
    confidence REAL DEFAULT 1.0,
    FOREIGN KEY (meme_id) REFERENCES memes(id) ON DELETE CASCADE,
    FOREIGN KEY (tag_id) REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (meme_id, tag_id)
);
```

### D.3 配置文件 (settings.json)

仅保存 WebUI 可写字段，原子写入策略（`.tmp` → `os.rename`）。
标签映射文件：`emoji_map.json` / `face_map.json` / `mface_map.json`（三层映射表）。

### D.4 原始日志格式 (JSONL)

```jsonl
{"timestamp": 1718841600.123, "role": "user", "content": "你好",
 "conversation_id": "group_123456", "user_id": "987654", "user_name": "小明", "type": "user"}
```

保留策略：默认 52 周（`file_memory_log_retention_weeks`），按文件修改时间清理。备份保留 30 天。

---

## 附 E：可靠性设计

### E.1 超时配置

| 服务 | 超时 | 配置项 | 默认值 |
|------|------|--------|--------|
| LLM API | llm_timeout | LLMServiceConfig | 60s |
| 路由评估 | routing_timeout | MessageContextConfig | 10s |
| 百度 OCR | 硬编码 | — | 5s |
| 百度审核 | 硬编码 | — | 5s |
| 百度图像描述 | 硬编码 | — | 5s |
| DashScope Rerank | 硬编码 | — | 10s |
| 阿里云 IQS | web_search_request_timeout | NetworkConfig | 10s |
| Embedding | embeddings_request_timeout | NetworkConfig | 30s |
| Agent 工具 | agent_tool_timeout | AgentServiceConfig | 30s |

### E.2 重试策略

通用装饰器 `common_retry_with_5xx`：
- 最多 3 次，指数退避 2→4→8 秒
- 仅重试 HTTP 5xx；审核失败/图片无效/权限错误为不可重试

| 服务 | 重试次数 | 退避 | 重试条件 |
|------|---------|------|---------|
| LLM API | 3 | 2→4→8s | 5xx |
| 路由评估 | routing_retries (默认3) | 指数 | 超时或 5xx |
| 百度 OCR | 3 | 2→4→8s | 5xx |
| 百度审核 | 3 | 2→4→8s | 5xx |
| Rerank | 3 | 2→4→8s | 5xx |
| Embedding | 3 | 2→4→8s | 5xx |

### E.3 熔断器

实现：`utils/infra/circuit_breaker.py`，状态：CLOSED → OPEN → HALF_OPEN → CLOSED

| 服务 | 名称 | 阈值 | 窗口 | 冷却 | 降级行为 |
|------|------|------|------|------|---------|
| 百度审核 | baidu_audit | 5 | 60s | 60s | 放行消息 |
| Rerank | rerank | 3 | 60s | 60s | 降级到 FTS5 原始排序 |
| 阿里云 IQS | aliyun_iqs | 3 | 30s | 30s | 返回 None |
| ChromaDB | chromadb | 3 | 60s | 30s | 降级到文件后端 |

### E.4 降级策略矩阵

| 故障场景 | 降级动作 | 用户可见影响 |
|---------|---------|-------------|
| 路由评估失败 | routing_fallback_action (默认 safe)，走复杂度 0 | Agent 不启用 |
| LLM API 失败 | 返回"AI服务暂时不可用" | 对话无法继续 |
| 全局限流 | 返回"系统繁忙" | 临时拒绝 |
| 用户限流 | 静默忽略 | 消息被跳过 |
| 审核服务熔断 | 放行 | 少量风险通过 |
| OCR 失败 | ocr_text 为空 | 丢失图片文字 |
| Rerank 降级 | FTS5 原始排序 | 排序精度略降 |
| Agent 超时 | 返回"处理时间过长" | Agent 中断 |
| 记忆后端不可用 | 跳过存储/检索 | 失去长期记忆 |

### E.5 全局缓存清理（热重载时触发）

| 清理器 | 清理内容 | 来源 |
|--------|---------|------|
| `_clear_global_requests` | 全局限流计数 | throttle.py |
| `_clear_user_limits` | 用户限流计数 | throttle.py |
| `message_dedup.clear` | 消息去重缓存 | message_dedup.py |
| `conversation_store.clear` | 短期上下文 | conversation_store.py |
| `compaction.clear` | 压缩历史 | compaction.py |
| `cache_usage.clear` | 缓存用量 | cache_usage.py |
| `cache_cleaners.reset` | 清理器注册表 | cache_cleaners.py |

### E.6 热重载事务性流程（蓝绿模式）

1. 重新加载配置（reload_settings）
2. 清理全局缓存（clear_all_caches，单任务容错）
3. 按 `_SERVICE_TABLE` 创建新服务实例
   - LLM 失败 → **完整回滚**，旧服务保持不变
   - 可选服务失败 → 跳过，继续
4. 原子切换（单次引用赋值 `registry._services = fresh_registry`）
5. 延时关闭旧服务（单服务关闭失败不影响已上线新服务）
6. 内存回收（gc.collect + malloc_trim Linux only）

**可回滚 vs 不可回滚**：

| 失败类型 | 是否回滚 |
|---------|---------|
| LLM 服务创建失败 | ✅ 完整回滚 |
| 配置加载失败 | ✅ 配置回滚 |
| 可选服务创建失败 | ❌ 跳过 |
| 单个缓存清理器失败 | ❌ 记录日志 |
| 关闭旧服务 close() 异常 | ❌ 继续 |
| settings.json 写入失败 | ❌ 单独处理 |

### E.7 数据一致性保障

**文件记忆对账**（`_reconciliation_loop`，默认每小时一次）：扫描 JSONL 文件，检查每条记录是否已写入 FTS5 索引，缺失则重新建索引。

| 配置项 | 默认值 | 说明 |
|--------|--------|------|
| `FILE_MEMORY_RECONCILIATION_INTERVAL` | 3600s | 对账间隔，0=禁用 |
| `FILE_MEMORY_RECONCILIATION_MAX_SCAN` | 500 条 | 每次最多扫描数 |

### E.8 结构化日志

支持 `text`（人类可读）和 `json`（JSON Lines，适合 ELK/Loki）两种格式，通过 `EntryConfig.log_format` 配置，默认 `json`。

### E.9 错误分类与日志级别

| 异常类 | 触发场景 | 日志级别 |
|--------|---------|---------|
| `ServiceNotFoundError` | 服务未注册 | ERROR |
| `RateLimitExceeded` | 全局限流 | WARNING |
| `CircuitBreakerOpenError` | 熔断器打开 | WARNING |
| `BaiduAuditFailureError` | 审核拒绝 | WARNING |
| `BaiduImageInvalidError` | 图片无效 | WARNING |
| `BaiduPermissionError` | 权限/配额错误 | ERROR |
| `BaiduParamError` | 参数错误 | ERROR |
| `ConfigError` | 配置校验失败 | WARNING |

**约定**：新代码应直接 import 对应独立模块，不得引用 `utils/global_state/`（该目录已在 Phase 4 重构中移除）。
