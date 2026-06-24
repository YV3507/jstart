# 二次开发指南

> **相关 ADR**：[ADR-0009: 协议前置架构](adr/0009-protocol-first-architecture.md)、[ADR-0010: 应用生命周期管理](adr/0010-application-lifecycle.md)、[ADR-0012: Agent 并发安全提交协议](adr/0012-agent-concurrency-safety.md)、[ADR-0014: RTK 实时冗余裁剪](adr/0014-rtk-filter.md)

扩展 Jstart 的功能涉及以下能力：添加新服务、新 Agent 工具、新命令、新协议适配器、管理全局缓存。

---

## 一、添加新服务

1. **定义 ConfigView** — 在 `base/config_views/service_configs.py` 或 `system_configs.py` 中定义专用 ConfigView，继承 `ConfigViewBase`（`from_global()` 自动映射，无需手写映射代码）。
2. **定义接口** — 在 `base/interfaces.py` 中定义 Protocol。
3. **实现服务** — 在 `core/services/` 下创建文件，继承 `Configurable` 混入类以获取统一 `_get_cfg()` 方法。
4. **注册服务** — 在 `core/init_modules.py` 的 `init_services()` 中添加注册逻辑。
5. **添加枚举** — 在 `base/service_registry.py` 的 `Services` 类中添加名称常量。

完整实现步骤和单测示例详见：
- ConfigView 定义：[`base/config_views/service_configs.py`](file:///d:/jstart/base/config_views/service_configs.py)（继承 `ConfigViewBase`，`_FIELD_NAMES` 自动映射）
- 服务接口：[`base/interfaces.py`](file:///d:/jstart/base/interfaces.py)（Protocol 定义）
- 服务实现：[`core/services/`](file:///d:/jstart/core/services/)（继承 `Configurable` 混入类获取统一 `_get_cfg()`）
- 服务注册：[`core/init_modules.py`](file:///d:/jstart/core/init_modules.py) 的 `init_services()`
- 枚举常量：[`base/service_registry.py`](file:///d:/jstart/base/service_registry.py) 的 `Services` 类

### 关联配置（添加新服务时必填）

新服务所需的配置项应在 `config/fields/` 下对应文件中定义（如 LLM 相关放 `llm.py`，消息相关放 `message.py`）。请确认：

- [ ] 在 `config/fields/*.py` 中添加了新的配置常量及其注释（类型、默认值、作用描述）
- [ ] 在 `base/config_views/` 中添加了对应的 ConfigView（`_FIELD_NAMES` 引用新字段）
- [ ] 如果新配置项影响 WebUI 展示，检查 `webui-frontend/src/pages/Settings/fieldConfig.ts` 是否需要添加对应渲染配置
- [ ] 如果新配置项是敏感字段（API Key 等），在 ConfigView 中标记 `write_only=True`

### 1.1 Mermaid 图表渲染扩展

`utils/text/mermaid_renderer.py` 提供了 Mermaid 图表渲染能力，流程如下：

1. **回复生成** (`reply_generation.py`): `markdown_to_text()` 保护 ` ```mermaid ` 块不被剥离，然后 `process_mermaid_blocks()` 渲染每个块为 PNG
2. **渲染服务**：默认使用 `mermaid.ink` API（零依赖），可通过 `MERMAID_RENDER_SERVICE` 切换到自建服务
3. **缓存机制**：渲染结果按 SHA256 哈希缓存到 `data/mermaid_cache/`，相同代码不重复请求
4. **消息发送** (`message_sender.py`): `[mermaid:UUID]` 标签在 `send_reply()` 中被自动转换为图片段发送
5. **故障回退**：渲染失败时保留 Mermaid 代码作为纯文本，不阻塞回复流程

### 图片发送协议

发送 Mermaid 渲染后的 PNG 图片时，采用 `file://` URI 方案而非 `base64://` 内嵌：

- **分段发送** (`_ProtocolSendStrategy._do_send_segment`): 使用 `Path(seg["content"]).as_uri()` 构造 `file://` URI 传给 `MessageSegment.image(file=...)`
- **合并转发** (`_ProtocolSendStrategy._do_send_forward`): 同理使用 `file://` URI 构造转发节点

**选择原因**：部分 OneBot 实现（如 NapCat、go-cqhttp）在合并转发节点中对 `base64://` 图片渲染支持不佳，导致图片静默丢失。`file://` URI 方案让 OneBot 后端直接从磁盘读取文件，绕过了 base64 解码的兼容性问题。

### Docker 部署适配

当 Jstart 在宿主机运行而 OneBot 实现（如 NapCat）在 Docker 容器中运行时，`file://` URI 指向的宿主路径在容器内不可达。解决方案：

1. **挂载缓存目录**：将 Mermaid 缓存目录挂载到容器内相同路径：
   ```yaml
   # docker-compose.yml
   services:
     napcat:
       volumes:
         - /path/to/jstart/data/mermaid_cache:/path/to/jstart/data/mermaid_cache
   ```
2. **容器路径映射**：如果宿主机与容器路径不一致，配置 `container_host_home_map`（NetworkConfig）：
   ```yaml
   container_host_home_map: /data/jstart  # 容器内的家目录路径
   ```
   当宿主机路径以 `$HOME` 开头时，`get_container_path()` (见 `meme_utils.py`) 自动将宿主机路径替换为容器内路径，确保 `file://` URI 在容器中可读。

### Mermaid 渲染故障隔离

Mermaid 渲染的整个流程（API 调用、文件写入、路径映射）均被异常保护覆盖：

- 渲染 API 超时或返回非 2xx → 保留 Mermaid 代码为纯文本
- 缓存文件写入失败 → 降级为纯文本
- 发送时图片文件不存在 → 合并转发降级为分段发送，分段发送跳过该段
- 容器路径映射后文件仍不可达 → 降级为文本占位 `[Mermaid: UUID]`

### URL 编码格式

mermaid.ink 的 `/img/` 端点使用 URL-safe base64 编码 mermaid 定义（无 padding），格式为：

```
https://mermaid.ink/img/{urlsafe_base64_no_pad(mermaid_code)}
```

代码中的 `_build_mermaid_ink_url()` 实现：
1. 将 mermaid 源码以 UTF-8 编码为字节
2. 对字节做 URL-safe base64 编码（`base64.urlsafe_b64encode`，`+` → `-`，`/` → `_`）
3. 移除尾部 `=` padding

如需自建渲染服务，需实现相同的解码逻辑，或自行替换 `mermaid_renderer._render_mermaid()` 函数接入其他渲染引擎（如 Puppeteer）。

---

## 消息管线步骤速查

消息处理管线共 12 步，核心编排器在 [`pipeline/message_context.py`](file:///d:/jstart/pipeline/message_context.py)，各步骤职责如下：

| 步骤 | 文件 | 职责 | 失败处理 |
|------|------|------|---------|
| 1. initialize | `message_context.py` | 获取 Bot 昵称，启动引用/转发解析后台任务 | 昵称获取失败 fallback 为 "Bot" |
| 2. check_permission | [`pipeline/steps/permission.py`](file:///d:/jstart/pipeline/steps/permission.py) | 权限检查（黑名单/白名单/@触发/关键词） | 无权限时静默忽略 |
| 3. check_rate_limit | `message_context.py` | 用户级限流检查 | 触发限流时发送提示并回滚 |
| 4. extract_images | [`pipeline/steps/image_processing.py`](file:///d:/jstart/pipeline/steps/image_processing.py) | 下载消息中的图片 | 下载失败跳过该图片 |
| 5. process_images | `pipeline/steps/image_processing.py` | 并发执行 OCR + 图像描述 | 单项失败不影响另一项 |
| 6. build_final_text | `pipeline/steps/image_processing.py` | 组装最终 LLM 输入文本（await 引用解析） | 引用解析超时跳过 |
| 7. audit_input | [`pipeline/steps/audit.py`](file:///d:/jstart/pipeline/steps/audit.py) | 输入审核（百度云+本地黑名单+PII） | 审核不通过时拒绝回复 |
| 8. route | [`pipeline/steps/routing.py`](file:///d:/jstart/pipeline/steps/routing.py) | 自适应路由（复杂度评估+注入检测） | 降级为简单模式 |
| 9. generate_reply | [`pipeline/steps/reply_generation.py`](file:///d:/jstart/pipeline/steps/reply_generation.py) | 生成回复（普通/Agent 模式） | 返回错误提示 |
| 10. audit_output | `pipeline/steps/audit.py` | 输出审核 | 替换为安全回复 |
| 11. store_memories | [`pipeline/steps/memory_steps.py`](file:///d:/jstart/pipeline/steps/memory_steps.py) | 存储记忆（短期+长期） | 失败仅记录日志 |
| 12. send_reply | [`pipeline/message_sender.py`](file:///d:/jstart/pipeline/message_sender.py) | 发送回复（文本/表情交替）+ Mermaid 渲染 | 发送失败记录日志不阻塞 |

**安全扫描**（步骤 8 并行）：[`pipeline/security.py`](file:///d:/jstart/pipeline/security.py) — 多轮对话渐进式攻击检测，在步骤 8 与路由并行执行。

**事务性回滚**：步骤 2/3 失败时通过 `ctx.rollback()` 逆序释放已注册的资源（临时文件等）。

---

## 二、添加新 Agent 工具

继承 `BaseTool`，实现必需属性，然后在 `agent.py` 的 `_tool_registry` 中注册。完整示例和工具定义规范参见 [`core/tools/base.py`](file:///d:/jstart/core/tools/base.py)。

内置 6 个 Agent 工具一览（还有个 `RTK Filter` 在 `core/tools/rtk_filter.py`，但并非独立工具，由 `BaseTool.output_filter()` 自动调用）。详细定义在 [`core/services/agent.py`](file:///d:/jstart/core/services/agent.py) 的 `_tool_registry` 中，启用 RTK 和可选特性见源码：

| 工具类 | 文件 | 用途 |
|--------|------|------|
| `SearchMemoryTool` | [`core/tools/search_memory.py`](file:///d:/jstart/core/tools/search_memory.py) | 检索长期记忆，支持按会话限定/跨会话全局检索/精确实体检索 |
| `WebSearchTool` | [`core/tools/web_search.py`](file:///d:/jstart/core/tools/web_search.py) | 联网搜索，默认阿里云 IQS，支持 DuckDuckGo/Brave/Tavily |
| `OniWikiTool` | [`core/tools/oni_wiki.py`](file:///d:/jstart/core/tools/oni_wiki.py) | 《缺氧》Wiki 查询（持久缓存 >> RAG 知识库 >> MediaWiki API 兜底） |
| `OniRagSearchTool` | [`core/tools/oni_rag.py`](file:///d:/jstart/core/tools/oni_rag.py) | 《缺氧》本地 RAG 知识库关键词匹配检索 |
| `FetchUrlTool` | [`core/tools/fetch_url.py`](file:///d:/jstart/core/tools/fetch_url.py) | 获取 URL 内容并提取结构化文本（curl_cffi TLS 指纹模拟 → httpx 降级） |
| `SystemTimeTool` | [`core/tools/system_time.py`](file:///d:/jstart/core/tools/system_time.py) | 获取服务器系统时间（零外部依赖） |

工具基类规范见 [`core/tools/base.py`](file:///d:/jstart/core/tools/base.py)（`BaseTool` 的 `name`/`description`/`parameters`/`execute`/`output_filter`/`enable_rtk` 定义）。

### 关联配置（添加新工具时必填）

如果新工具依赖外部 API 或服务，需在 `config/fields/` 中添加对应配置常量，并在 `base/config_views/` 的 `AgentConfig` 中添加 `_FIELD_NAMES` 引用。工具启用开关在 `core/services/agent.py` 中检查。

---

## 三、添加新命令

在 `commands/` 下新建纯函数文件，无需任何 NoneBot 依赖。然后在 `core/event_bindings.py` 中注册到 dispatcher。

### 3.1 创建 handler 函数

命令处理器是**纯函数**，统一接收 `(event, adapter, send_func, finish_func)` 四个参数。签名定义及现有命令示例参见 [`commands/`](file:///d:/jstart/commands/) 目录下的 handler 源码。

### 3.2 注册到 dispatcher

在 [`core/event_bindings.py`](file:///d:/jstart/core/event_bindings.py) 中调用 `dispatcher.register_command()` 或 `dispatcher.register_message_handler()` 注册。`register_command` 支持 `name`/`handler`/`aliases`/`priority`/`block` 参数，详见 dispatcher 源码。

### 3.3 添加消息处理器（非命令）

对于非命令的消息监听（如自动收集、自动回复），使用 `register_message_handler`：

```python
# core/event_bindings.py
dispatcher.register_message_handler(handle_my_collector,
                                     priority=99, block=False)
```

### 3.4 添加通知处理器

```python
# core/event_bindings.py
dispatcher.register_notice_handler(handle_my_notice,
                                    notice_type="poke")
```

### 3.5 可用权限工具

| 工具 | 用途 |
|------|------|
| `check_admin(user_id, send_func=None) → bool` | 检查是否为管理员 |
| `check_whitelist(user_id, group_id, is_group, send_func=None) → bool` | 检查白名单/黑名单（支持 `require_group`、`require_friend` 细粒度控制）|

**私聊名单模式**（`private_chat_list_mode`）的行为详见[命令参考 - 权限机制](commands.md#三权限机制)。

### 3.6 测试新命令

由于 handler 是纯函数，可以直接 import 测试，无需 mock NoneBot。测试示例参见 [`tests/commands/`](file:///d:/jstart/tests/commands/) 目录下的测试文件。

### 关联配置（添加新命令时必填）

如果新命令需要权限控制或配置项支持，请确认：

- [ ] 如果命令涉及群聊范围控制，确认 `ALLOWED_GROUP_IDS` / `ALLOWED_FRIEND_IDS` 配置是否需更新
- [ ] 如果命令有独立开关或参数，在 `config/fields/core.py`（或对应文件）中添加配置常量
- [ ] 如果命令使用外部 API（如查询天气、翻译等），在 `config/fields/llm.py` 中添加 API Key 和端点配置
- [ ] 在 `commands.md` 中添加新命令的说明和用法

---

## 四、添加新协议适配器

1. 在 `adapters/` 下新建目录（如 `adapters/telegram/`）
2. 实现消息转换（`message.py`）：平台原生消息 ↔ `base.message.IncomingMessage` / `OutgoingMessage`
3. 实现事件转换（`event.py`）：平台原生事件 → `base.events.MessageEvent`
4. 实现 Bot 适配器（`bot.py`）：继承 `BotProtocol`，实现 `send_message()`、`get_self_info()` 等
5. 在 `bot.py` 入口处将平台事件转为协议抽象后送入 MessageContext

所有业务代码无需修改——MessageContext 对所有协议透明。

---

## 五、管理缓存与热重载

如果新模块包含全局可变状态（字典、TTLCache、deque 等），有两种方式确保热重载后状态被清理：

### 注册清理函数

模块内部管理全局状态时，需向 `utils/infra/cache_registry` 注册清理函数：

```python
from utils.infra.cache_registry import register_cache_cleaner

_my_cache = {}
def _clear(): _my_cache.clear()
register_cache_cleaner(_clear)
```

对于新的服务类，推荐将状态放到独立的 `utils/state/` 子模块中管理。

---

## 六、提示词扩展

系统提示词通过 [`config/prompts.py`](file:///d:/jstart/config/prompts.py) 的 `PromptRegistry` 管理，采用**静态/动态分离**设计。新增提示词只需在 `PromptRegistry` 中注册模板，服务中通过 `PROMPT_REGISTLER.render(name, **kwargs)` 获取。

---

## 七、Agent 上下文压缩与缓存管理

Agent 服务通过 `core/services/agent_compaction.py`（`AgentCompactionMixin`）管理长对话上下文。分层水位检测（green/yellow/red）、消息序列稳定化、缓存预热与追踪的完整实现见 `core/services/agent_compaction.py` 和 `utils/state/cache_usage.py`、`utils/state/compaction.py` 源码。

---

## 八、外部服务集成

各外部服务的端点地址、认证方式、请求/响应格式、错误码分类等定义在对应服务实现源码中：

| 服务 | 实现文件 | 配置字段 |
|------|---------|---------|
| LLM API（OpenAI 兼容） | [`core/services/llm.py`](file:///d:/jstart/core/services/llm.py) | `config/fields/llm.py` |
| 百度云 OCR | [`core/services/ocr.py`](file:///d:/jstart/core/services/ocr.py) | `config/fields/core.py` |
| 百度云内容审核 | [`core/services/audit.py`](file:///d:/jstart/core/services/audit.py) | `config/fields/core.py` |
| DashScope Rerank | [`utils/network/rerank.py`](file:///d:/jstart/utils/network/rerank.py) | `config/fields/llm.py` |
| 阿里云 IQS（联网搜索） | [`utils/network/aliyun_iqs.py`](file:///d:/jstart/utils/network/aliyun_iqs.py) | `config/fields/llm.py` |

### 8.1 内部工具模块

以下工具模块由 Agent 工具或管线步骤内部调用，无需独立配置：

| 模块 | 实现文件 | 用途 |
|------|---------|------|
| 缺氧 Wiki API 解析器 | [`utils/parser/bwiki_api_parser.py`](file:///d:/jstart/utils/parser/bwiki_api_parser.py) | 通过 MediaWiki API 获取 Wikitext，解析 HTML 信息框，供 oni_wiki Agent 工具使用 |
| Token 估算 | [`utils/infra/token_counter.py`](file:///d:/jstart/utils/infra/token_counter.py) | 使用 tiktoken 本地估算消息列表 token 数，用于 Agent 水位检测 |
| 自动黑名单 | [`utils/text/auto_blacklist.py`](file:///d:/jstart/utils/text/auto_blacklist.py) | 跟踪注入检测/安全扫描触发次数，超过阈值自动加入黑名单并热重载生效 |

## 九、核心模块速查

关键模块的文件路径及入口方法一览（方法签名的 SSOT 是源码）：

| 模块 | 文件 |
|------|------|
| 协议抽象 | [`base/bot_protocol.py`](file:///d:/jstart/base/bot_protocol.py) |
| 消息模型 | [`base/message.py`](file:///d:/jstart/base/message.py) |
| 事件模型 | [`base/events.py`](file:///d:/jstart/base/events.py) |
| 管线编排 | [`pipeline/message_context.py`](file:///d:/jstart/pipeline/message_context.py) |
| 管线数据容器 | [`pipeline/message_context_data.py`](file:///d:/jstart/pipeline/message_context_data.py) |
| 消息发送器 | [`pipeline/message_sender.py`](file:///d:/jstart/pipeline/message_sender.py) |
| 消息解析器 | [`pipeline/parser.py`](file:///d:/jstart/pipeline/parser.py) |
| 上下文安全扫描 | [`pipeline/security.py`](file:///d:/jstart/pipeline/security.py) |
| 短期上下文管理 | [`pipeline/manager.py`](file:///d:/jstart/pipeline/manager.py) |
| 记忆后端 | [`memory/file_backend.py`](file:///d:/jstart/memory/file_backend.py) |
| Agent 服务 | [`core/services/agent.py`](file:///d:/jstart/core/services/agent.py) |
| Agent 压缩 | [`core/services/agent_compaction.py`](file:///d:/jstart/core/services/agent_compaction.py) |
| LLM 服务 | [`core/services/llm.py`](file:///d:/jstart/core/services/llm.py) |
| 记忆服务门面 | [`core/services/memory.py`](file:///d:/jstart/core/services/memory.py) |
| 内容审核服务 | [`core/services/audit.py`](file:///d:/jstart/core/services/audit.py) |
| OCR 服务 | [`core/services/ocr.py`](file:///d:/jstart/core/services/ocr.py) |
| 表情包服务 | [`core/services/meme.py`](file:///d:/jstart/core/services/meme.py) |
| 图像描述服务 | [`core/services/image_caption.py`](file:///d:/jstart/core/services/image_caption.py) |
| OneBot V11 适配器 | [`adapters/onebot_v11/`](file:///d:/jstart/adapters/onebot_v11/) |
| 微信适配器 | [`adapters/wechat/`](file:///d:/jstart/adapters/wechat/) |
| 微信心跳保活 | [`adapters/wechat/heartbeat.py`](file:///d:/jstart/adapters/wechat/heartbeat.py) |
| 事件注册中心 | [`core/dispatcher.py`](file:///d:/jstart/core/dispatcher.py) |
| 应用生命周期 | [`core/application.py`](file:///d:/jstart/core/application.py) |
| 服务初始化 | [`core/init_modules.py`](file:///d:/jstart/core/init_modules.py) |
| 服务注册表 | [`base/service_registry.py`](file:///d:/jstart/base/service_registry.py) |
| 服务接口 | [`base/interfaces.py`](file:///d:/jstart/base/interfaces.py) |
| 配置注入 | [`base/configurable.py`](file:///d:/jstart/base/configurable.py) |
| ConfigView 基类 | [`base/config_view_base.py`](file:///d:/jstart/base/config_view_base.py) |
| 熔断器 | [`utils/infra/circuit_breaker.py`](file:///d:/jstart/utils/infra/circuit_breaker.py)（含 `BAIDU_CB_NAME` 共享熔断器常量） |
| Prometheus 指标 | [`utils/infra/metrics.py`](file:///d:/jstart/utils/infra/metrics.py) + [`webui/api/metrics.py`](file:///d:/jstart/webui/api/metrics.py) |
| 限流与重试 | [`utils/throttle/throttle.py`](file:///d:/jstart/utils/throttle/throttle.py) |
| 提示词注册表 | [`config/prompts.py`](file:///d:/jstart/config/prompts.py) |
| 错误层次结构 | [`utils/infra/errors.py`](file:///d:/jstart/utils/infra/errors.py) |
| 全局缓存注册表 | [`utils/infra/cache_registry.py`](file:///d:/jstart/utils/infra/cache_registry.py) |
| 状态域管理 | [`utils/state/`](file:///d:/jstart/utils/state/)（conversation_store / cache_cleaners / cache_usage / compaction / message_dedup / domains） |
| 百度 Token 管理 | [`utils/network/baidu_auth.py`](file:///d:/jstart/utils/network/baidu_auth.py) |
| 百度错误码分类 | [`utils/network/baidu_error_handler.py`](file:///d:/jstart/utils/network/baidu_error_handler.py) |
| 阿里云 IQS 搜索 | [`utils/network/aliyun_iqs.py`](file:///d:/jstart/utils/network/aliyun_iqs.py) |
| DashScope Rerank | [`utils/network/rerank.py`](file:///d:/jstart/utils/network/rerank.py) |
| 日志系统 | [`utils/infra/logger.py`](file:///d:/jstart/utils/infra/logger.py)（`CustomLogger`、SUCCESS 级别、JSON 格式）+ [`config/logging_config.py`](file:///d:/jstart/config/logging_config.py) |
| 字段可见性 | [`config/constants.py`](file:///d:/jstart/config/constants.py)（`FIELD_VISIBILITY` 四级可见性、`CONFIG_SECTIONS` 分类） |
| RTK 实时裁剪 | [`core/tools/rtk_filter.py`](file:///d:/jstart/core/tools/rtk_filter.py)（工具输出冗余内容裁剪） |
| Token 估算 | [`utils/infra/token_counter.py`](file:///d:/jstart/utils/infra/token_counter.py) |
| 自动黑名单 | [`utils/text/auto_blacklist.py`](file:///d:/jstart/utils/text/auto_blacklist.py) |
| Mermaid 渲染 | [`utils/text/mermaid_renderer.py`](file:///d:/jstart/utils/text/mermaid_renderer.py) |
| 表情包工具 | [`utils/text/meme_utils.py`](file:///d:/jstart/utils/text/meme_utils.py) |
| 微信桥接处理器 | [`handlers/wechat_bridge.py`](file:///d:/jstart/handlers/wechat_bridge.py) |
| 表情包收集器 | [`handlers/collector.py`](file:///d:/jstart/handlers/collector.py) |
| 戳一戳处理器 | [`handlers/poke.py`](file:///d:/jstart/handlers/poke.py) |
| 动作命令基础 | [`commands/actions_base.py`](file:///d:/jstart/commands/actions_base.py)（协议无关的戳一戳等逻辑） |
| 图像描述供应商 | [`utils/media/image_caption/`](file:///d:/jstart/utils/media/image_caption/)（aliyun / baidu / custom / mock） |
| 记忆后端基类 | [`memory/base.py`](file:///d:/jstart/memory/base.py)（`MemoryBackend` ABC，定义所有后端的 CRUD 接口） |
| 记忆文件管理 | [`memory/file_admin.py`](file:///d:/jstart/memory/file_admin.py)（WebUI CRUD mixin） |
| 记忆人格文件 | [`memory/file_personality.py`](file:///d:/jstart/memory/file_personality.py) |
| 记忆前台维护 | [`memory/file_maintenance.py`](file:///d:/jstart/memory/file_maintenance.py) |
| 记忆摘要工具 | [`memory/summary_utils.py`](file:///d:/jstart/memory/summary_utils.py)（LLM 摘要与查询改写） |
| 记忆文件工具 | [`memory/file_utils.py`](file:///d:/jstart/memory/file_utils.py)（FTS5 查询展开、重要性估算） |
| WebUI API — 配置 | [`webui/api/config.py`](file:///d:/jstart/webui/api/config.py) |
| WebUI API — 认证 | [`webui/api/auth.py`](file:///d:/jstart/webui/api/auth.py) |
| WebUI API — 状态 | [`webui/api/status.py`](file:///d:/jstart/webui/api/status.py) |
| WebUI API — 表情包 | [`webui/api/meme.py`](file:///d:/jstart/webui/api/meme.py) |
| WebUI API — 记忆 | [`webui/api/memory.py`](file:///d:/jstart/webui/api/memory.py) |
| WebUI API — 表情映射 | [`webui/api/expression.py`](file:///d:/jstart/webui/api/expression.py) |
| WebUI API — 微信 | [`webui/api/wechat.py`](file:///d:/jstart/webui/api/wechat.py) |
| WebUI API — 连接测试 | [`webui/api/test_endpoints.py`](file:///d:/jstart/webui/api/test_endpoints.py) |

### 9.1 事件处理器（handlers/）

事件处理器与命令（commands/）的区别：命令**需要用户输入命令前缀**触发，而事件处理器**自动响应**消息/通知事件。注册方式统一在 [`core/event_bindings.py`](file:///d:/jstart/core/event_bindings.py) 中通过 `dispatcher.register_message_handler()` / `register_notice_handler()` 完成。

| 处理器 | 文件 | 触发条件 | 职责 |
|--------|------|---------|------|
| 主消息处理器 | [`handlers/message.py`](file:///d:/jstart/handlers/message.py) | 任何非命令的群/私聊消息 | 消息去重 → 协议前置转换 → 创建 MessageContext → 执行12步管线（项目**唯一**直接使用 NoneBot `on_message` 装饰器的文件） |
| 戳一戳通知 | [`handlers/poke.py`](file:///d:/jstart/handlers/poke.py) | 机器人被戳一戳 | 根据配置回戳或回复消息 |
| 表情包收集 | [`handlers/collector.py`](file:///d:/jstart/handlers/collector.py) | 群聊中的图片消息 | 自动将图片添加至表情包库 |
| 微信桥接 | [`handlers/wechat_bridge.py`](file:///d:/jstart/handlers/wechat_bridge.py) | 启动时（`on_startup` 事件） | 注册微信消息回调，将微信消息转换为 MessageContext 管线处理 |

所有 handler 均为纯函数，接收 `(event, adapter, send_func, finish_func)` 四个参数。

---

## 十、实用脚本工具（scripts/）

| 脚本 | 用途 |
|------|------|
| [`mask_log.py`](file:///d:/jstart/scripts/mask_log.py) | 日志脱敏（替换 QQ 号等敏感信息），由 logrotate 轮转后自动调用 |
| [`export_file_memory.py`](file:///d:/jstart/scripts/export_file_memory.py) | 从文件记忆后端（JSONL + SQLite FTS5）导出记忆为 JSONL 格式 |
| [`export_chromadb_memory.py`](file:///d:/jstart/scripts/export_chromadb_memory.py) | 从 ChromaDB 后端导出长期记忆为 JSONL 格式 |
| [`import_memory.py`](file:///d:/jstart/scripts/import_memory.py) | 将导出的 JSONL 文件导入到指定记忆后端（file / chromadb） |
| [`migrate_chromadb_to_file.py`](file:///d:/jstart/scripts/migrate_chromadb_to_file.py) | ChromaDB → 文件记忆后端迁移 |
| [`migrate_file_to_chromadb.py`](file:///d:/jstart/scripts/migrate_file_to_chromadb.py) | 文件记忆后端 → ChromaDB 迁移 |
| [`gen_tree.py`](file:///d:/jstart/scripts/gen_tree.py) | 生成项目目录结构树，自动读取 `.gitignore` 排除规则 |
| [`inspect_oni_message.py`](file:///d:/jstart/scripts/inspect_oni_message.py) | OniChat 消息格式分析工具，dump 后分析 JSON 结构 |
