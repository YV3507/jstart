# 二次开发指南

> **相关 ADR**：[ADR-0009: 协议前置架构](archive/adr/0009-protocol-first-architecture.md)、[ADR-0010: 应用生命周期管理](archive/adr/0010-application-lifecycle.md)、[ADR-0012: Agent 并发安全提交协议](archive/adr/0012-agent-concurrency-safety.md)、[ADR-0014: RTK 实时冗余裁剪](archive/adr/0014-rtk-filter.md)、[ADR-0016: LLM 交互架构](archive/adr/0016-llm-architecture.md)、[ADR-0019: 上下文范式与插件树](archive/adr/0019-context-paradigm-and-plugin-tree.md)

> **注意（ADR-0019 生效中）**：本文档描述的"添加新服务 / 新工具 / 新命令 / 缓存清理"路径正在被
> [ADR-0019](archive/adr/0019-context-paradigm-and-plugin-tree.md) 的**组件树 + effect 自动追踪**取代
> （P0–P5 分期实施）：新组件以 `inject`/`provide`/`ctx.effect` 声明，注册与回退由运行时托管，
> `register_cache_cleaner()` 降级为过渡期逃生舱。迁移完成前两种写法并存，迁移完成后本文档相应章节重写。

扩展 Jstart 的功能涉及以下能力：添加新服务、新 Agent 工具、新命令、新协议适配器、管理全局缓存。

---

## 一、添加新服务

1. **定义 ConfigView** — 在 `base/config_views/service_configs.py` 或 `system_configs.py` 中定义专用 ConfigView，继承 `ConfigViewBase`（`from_global()` 自动映射，无需手写映射代码）。
2. **定义接口** — 在 `base/interfaces.py` 中定义 Protocol。
3. **实现服务** — 在 `core/services/` 下创建文件，继承 `Configurable` 混入类以获取统一 `_get_cfg()` 方法。
4. **注册服务** — 在 `core/init_modules.py` 的 `init_services()` 中添加注册逻辑。
5. **添加枚举** — 在 `base/service_registry.py` 的 `Services` 类中添加名称常量。

完整实现步骤和单测示例详见：
- ConfigView 定义：[`base/config_views/service_configs.py`](../base/config_views/service_configs.py)（继承 `ConfigViewBase`，`_FIELD_NAMES` 自动映射）
- 服务接口：[`base/interfaces.py`](../base/interfaces.py)（Protocol 定义）
- 服务实现：[`core/services/`](../core/services/)（继承 `Configurable` 混入类获取统一 `_get_cfg()`）
- 服务注册：[`core/init_modules.py`](../core/init_modules.py) 的 `init_services()`
- 枚举常量：[`base/service_registry.py`](../base/service_registry.py) 的 `Services` 类

### 关联配置（添加新服务时必填）

新服务所需的配置项应在 `config/fields/` 下对应文件中定义（如 LLM 相关放 `llm.py`，消息相关放 `message.py`）。请确认：

- [ ] 在 `config/fields/*.py` 中添加了新的配置常量及其注释（类型、默认值、作用描述）
- [ ] 在同一个 `config/fields/*.py` 文件的 `FIELD_META` 中补充一条元数据记录（`label`/`visibility`/`restart_required`/`numeric_list`/`section`），`field_registry.py` 为纯派生层无需手工修改；`config_sections.py` 的分节/卡片骨架（key/label/icon）需手工维护，卡片内字段归属由 `FIELD_META.section` 自动填充
- [ ] 在 `base/config_views/` 中添加了对应的 ConfigView（`_FIELD_NAMES` 引用新字段）
- [ ] 如果新配置项影响 WebUI 展示，在 `FIELD_META` 的 `section` 中填写展示位置（格式 `section/card`，可多个），并检查 `webui-shared/src/config/fieldConfig.ts` 是否需要添加对应渲染配置
- [ ] 如果新配置项是敏感字段（API Key 等），在 `FIELD_META` 中为其声明 `visibility: "write_only"`（ConfigView 不处理可见性，WebUI 按派生自 FIELD_META 的 `FIELD_VISIBILITY` 过滤）

---

## 消息管线步骤速查

消息处理管线共 12 步，核心编排器在 [`pipeline/runner.py`](../pipeline/runner.py)（`run_message_pipeline` 公共编排，`handlers/message.py` 与 `handlers/wechat_bridge.py` 仅为薄入口），各步骤职责如下：

| 步骤 | 文件 | 职责 | 失败处理 |
|------|------|------|---------|
| 1. initialize | `message_context.py` | 获取 Bot 昵称，启动引用/转发解析后台任务 | 空昵称 fallback "小叽"；获取失败 fallback "Bot" |
| 2. check_permission | [`pipeline/steps/permission.py`](../pipeline/steps/permission.py) | 权限检查（黑名单/白名单/@触发/关键词） | 无权限时静默忽略 |
| 3. wait_rate_limit | `message_context.py` | 用户级限流：阻塞等待窗口配额 | 等待直至配额释放，不拒绝消息 |
| 4. extract_images | [`pipeline/steps/image_processing.py`](../pipeline/steps/image_processing.py) | 下载消息中的图片 | 下载失败跳过该图片 |
| 5. process_images | `pipeline/steps/image_processing.py` | 并发执行 OCR + 图像描述 | 单项失败不影响另一项 |
| 6. build_final_text | `pipeline/steps/image_processing.py` | 组装最终 LLM 输入文本（await 引用解析） | 引用解析超时跳过 |
| 7. audit_input | [`pipeline/steps/audit.py`](../pipeline/steps/audit.py) | 输入审核（百度云+本地黑名单+PII） | 审核不通过时拒绝回复 |
| 8. route + ⚡ `is_context_safe()` | [`pipeline/steps/routing.py`](../pipeline/steps/routing.py) + [`pipeline/security.py`](../pipeline/security.py) | 自适应路由（复杂度评估+注入检测）+ **并行**多轮渐进式攻击检测 | 降级为简单模式 / 安全警告 |
| 9. generate_reply | [`pipeline/steps/reply_generation.py`](../pipeline/steps/reply_generation.py) | 生成回复（普通/Agent 模式） | 返回错误提示 |
| 10. audit_output | `pipeline/steps/audit.py` | 输出审核 | 替换为安全回复 |
| 11. send_reply | [`pipeline/message_sender.py`](../pipeline/message_sender.py) | 发送回复（文本/表情交替）+ Mermaid 渲染 | 发送失败记录日志不阻塞 |
| 12. store_memories | [`pipeline/steps/memory_steps.py`](../pipeline/steps/memory_steps.py) | `send_reply` 后异步存储记忆（短期+长期） | 失败仅记录日志 |

> **⚡ `is_context_safe()`** 由 `pipeline/runner.py` 以 `asyncio.create_task` 创建，与 `route()` 并行执行，在 `route()` 返回后 await 结果。非 `MessageContext` 的独立顺序步骤。

**事务性回滚**：异常路径（`RateLimitExceeded` / `OpenAIError` / `Exception`）由 `handlers/message.py` 在 finish 前调用 `ctx.rollback()` 逆序释放已注册的资源（临时文件等）；权限失败仅 `ctx._cancel_enhance_task()`，不触发 rollback。

> **Agent-only 路径（默认全量）**：当 `ENABLE_AGENT_ONLY` 开启时（默认，私聊与群聊均生效；`AGENT_ONLY_ADMIN_PRIVATE=True` 可回滚为仅管理员私聊），`pipeline/runner.py` 在完成前 8 步后改走 `_run_agent_only()`：同一会话严格串行 + inbox 聚合，`send_reply` 工具是文本回复的唯一入口，输出审核在工具内执行；思考期间到达的新消息由 `AgentSession` inbox 在 LLM 调用边界注入。会话快照落在 `data/agent_sessions/`，重启后恢复并向模型注入时间说明。若模型产出最终文本却没有调用 `send_reply`，默认由 `AGENT_ONLY_FALLBACK_SEND` 兜底把该文本交回 `ReplySink` 发送（仍走审核/配额/拟人延迟，追踪中记为 `reply_fallback` 事件）；关闭该开关则恢复严格沉默语义。`send_reply` 的正文由 `ReplySink._deliver` 交给 `MessageSender`，与普通回复共用同一套发送编排：Markdown 清理、表情包标签解析、mermaid 图片占位、长文本文字卡片降级、首段引用用户消息。独立工具 `generate_image` 生成图片后调用 `ReplySink.send_image`，通过已解析段入口复用 `MessageSender` 的全局发送限流与三次重试，不重新进入表情包或文本标签解析，也不做文本审核；图片发送遵循拟人延迟。图片与文本各自发生，同一轮最多一条文本，可在图片之前或之后发送；只有图片时 Runner 仍提交图片对应的占位历史。

---

## Mermaid 图表渲染与图片发送

`utils/text/mermaid_renderer.py` 提供了 Mermaid 图表渲染能力，流程如下：

1. **回复生成** (`reply_generation.py`): `markdown_to_text()` 保护 Mermaid 块不被剥离，然后 `process_mermaid_blocks()` 渲染每个块为 PNG。支持两种输入格式：
   - Markdown 围栏：```` ```mermaid \n...\n``` ````
   - 自定义标签：`[Mermaid 图表]\n...\n[/Mermaid]`（也接受短闭合 `[/M图表]`；渲染失败/禁用时统一回退为 `[Mermaid 图表]...[/Mermaid]` 纯文本）
2. **渲染服务**：默认使用 `mermaid.ink` API（零依赖），可通过 `MERMAID_RENDER_SERVICE` 切换到自建服务
3. **缓存机制**：渲染结果按 SHA256 哈希缓存到 `data/mermaid_cache/`，相同代码不重复请求
4. **消息发送** (`message_sender.py`): `[mermaid:UUID]` 标签在 `send_reply()` 中被自动转换为图片段发送
5. **故障回退**：渲染失败时保留 Mermaid 代码作为纯文本，不阻塞回复流程

### 图片发送协议

发送 Mermaid 渲染后的 PNG 图片时，将本地绝对路径（经 `get_container_path()` 容器路径映射）直接作为 `MessageSegment.image(file=...)` 的参数传入，由 OneBot 实现层从磁盘读取，而非 `base64://` 内嵌：

- **分段发送** (`_ProtocolSendStrategy._do_send_segment`): 图片段直接传绝对路径给 `OutgoingMessage.image()`
- **合并转发** (`_ProtocolSendStrategy._do_send_forward`): 同理以绝对路径构造 `ForwardNode` 转发节点

**选择原因**：部分 OneBot 实现（如 NapCat、go-cqhttp）在合并转发节点中对 `base64://` 图片渲染支持不佳，导致图片静默丢失。绝对路径直传方案让 OneBot 后端直接从磁盘读取文件，绕过了 base64 解码的兼容性问题。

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

### 文字卡片降级（协议不支持合并转发时）

当协议没有合并转发能力（如官方 QQBot、微信）且长回复超过 `FORWARD_THRESHOLD` 时，发送器把文本与表情包合成为**单张 PNG**（[`utils/text/text_card.py`](../utils/text/text_card.py)）发送，避免多段刷屏：

- 表情包按标记位置块级插入；GIF 取首帧合成；
- 按内容哈希缓存到 `data/text_card_cache/`；
- 配置：`TEXT_IMAGE_FALLBACK` / `TEXT_IMAGE_WIDTH` / `TEXT_IMAGE_FONT_PATH` / `TEXT_IMAGE_CACHE_DIR`；
- Pillow 或中文字体缺失时自动回退为原分段发送。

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

## 二、添加新 Agent 工具

继承 `BaseTool`，实现必需属性，然后在 `agent.py` 的 `_tool_registry` 中注册。完整示例和工具定义规范参见 [`base/tool_base.py`](../base/tool_base.py)。

内置 15 个注册 Agent 工具一览（还有个 `RTK Filter` 在 `utils/text/rtk_filter.py`，但并非独立工具，由 `BaseTool.output_filter()` 自动调用）。详细定义在 [`core/services/agent.py`](../core/services/agent.py) 的 `_tool_registry` 中，启用 RTK 和可选特性见源码：

| 工具类 | 文件 | 用途 |
|--------|------|------|
| `SearchMemoryTool` | [`core/tools/search_memory.py`](../core/tools/search_memory.py) | 检索长期记忆，支持按会话限定/跨会话全局检索/精确实体检索 |
| `WebSearchTool` | [`core/tools/web_search.py`](../core/tools/web_search.py) | 联网搜索，默认阿里云 IQS，支持 DuckDuckGo/Brave/Tavily |
| `OniWikiTool` | [`core/tools/oni_wiki.py`](../core/tools/oni_wiki.py) | 《缺氧》知识库查询（2026-08 并入原 oni_rag_search）：`top_k=1` 查找 / `top_k>1` 搜索 + 分类过滤（检索走内存 bigram 倒排 + BM25，见 [`utils/oni_rag_index.py`](../utils/oni_rag_index.py)）；本地 Markdown 数据库（`data/oni_rag`，**不入库**，初始为空、按需抓取增长）优先，命中即后台刷新保持最新，未命中经 MediaWiki API 拉取并写回（已有条目就地更新；新条目按分类落到 `<分类目录>/_auto.md` 并按标题序插入；Wiki 侧重命名/删除时同步改名/移除，改名只认 API 规范化页名即真实重定向，删除仅在确认真实缺页时执行），网络不可用回退纯本地 |

| `FetchUrlTool` | [`core/tools/fetch_url.py`](../core/tools/fetch_url.py) | 获取 URL 内容并提取结构化文本（curl_cffi TLS 指纹模拟 → httpx 降级；wiki.gg / huijiwiki 站点走 MediaWiki API 直取，绕开 Cloudflare 403；多语言路径变体 `/zh/wiki/标题` 自动映射到 `/zh/api.php`；API 被 Cloudflare 交互式挑战硬拦时短路常规链路并提示改用 oni_wiki；连接不可达时跳过剩余 TLS 指纹快速降级） |
| `SystemTimeTool` | [`core/tools/system_time.py`](../core/tools/system_time.py) | 获取服务器系统时间（零外部依赖） |
| `GetGroupMsgHistoryTool` | [`core/tools/get_group_msg_history.py`](../core/tools/get_group_msg_history.py) | 获取指定群聊的最近消息记录 |
| `GetFriendMsgHistoryTool` | [`core/tools/get_friend_msg_history.py`](../core/tools/get_friend_msg_history.py) | 获取与指定好友的最近私聊记录 |
| `ReadToolResultTool` | [`core/tools/read_tool_result.py`](../core/tools/read_tool_result.py) | 回读被卸载的超长工具结果（`data/tool-results/{conversation_id}/…json`），默认截断 20000 字符，只读 |
| `SkillExecutionTool` | [`core/tools/skill_execution.py`](../core/tools/skill_execution.py) | 执行 Skills 技能（YAML 编排 + AST 白名单 + 子进程沙箱，经顶层 `skills/` 包；技能注册表 / 子进程池单例见 [`core/services/skill_runner.py`](../core/services/skill_runner.py)；开关见 `SkillConfig`） |
| `ListMemesTool` | [`core/tools/list_memes.py`](../core/tools/list_memes.py) | 表情包图片表查询：分页 + 标签过滤，返回 ID/标签/使用次数/文件名 |
| `GetMemeImageByIdTool` | [`core/tools/get_meme_image_by_id.py`](../core/tools/get_meme_image_by_id.py) | 按表情包 ID 查看图片：视觉开启时把原图附给主模型，否则调图像描述服务并把实际内容写进结果（禁止仅凭标签想象） |
| `GetMemeImageByKeywordTool` | [`core/tools/get_meme_image_by_keyword.py`](../core/tools/get_meme_image_by_keyword.py) | 按关键词检索表情包并查看图片（精确 → 模糊匹配，行为同上） |
| `SendReplyTool` | [`core/tools/send_reply.py`](../core/tools/send_reply.py) | Agent 文本回复入口（含审核、被动回复配额、拟人延迟），三态返回 `sent` / `audit_blocked` / `send_failed`；正文经 `ReplySink._deliver` → `MessageSender`，与普通回复共用表情包 / mermaid / Markdown / 文字卡片发送管线（图片由 `generate_image` 独立直接发送） |
| `GenerateImageTool` | [`core/tools/generate_image.py`](../core/tools/generate_image.py) | AI 绘图（Agnes Image）：文生图落盘 `data/generated_images/`（最多保留 300 张），生成后由工具经 `ReplySink.send_image` 发送；复用 `MessageSender` 的已解析段入口完成全局限流与重试，不经过 `[图片:]` 标签、表情包回退链或文本审核，但遵循拟人延迟。文本配文可在图片前后通过 `send_reply` 发送，同一轮最多一条；开关 `ENABLE_AGNES_IMAGE`，Base URL 国内站 `https://api.agnes-ai.cn/v1` / 国际站 `https://apihub.agnes-ai.com/v1`（密钥与站点需匹配） |
| `WaitTool` | [`core/tools/wait.py`](../core/tools/wait.py) | 让 Agent 主动等待（静默继续听），单次上限 `AGENT_WAIT_MAX_SECONDS` |
| `AdjustEffortTool` | [`core/tools/adjust_effort.py`](../core/tools/adjust_effort.py) | Agent 循环内自主调整资源预算（effort 级别）。**非注册工具**：由 `_run_loop` 动态注入并拦截处理，不计入 15 个注册工具 |

> 工具输出压缩统一由 [`utils/text/rtk_filter.py`](../utils/text/rtk_filter.py) 的 `rtk_filter()` 承担；历史上独立的 `content_compressor` 模块因生产零调用已于 2026-11 删除。

### 缺氧知识库（data/oni_rag）— 明文 Markdown 即数据库（不入库，按需增长）

该目录**不随仓库分发**（`data/*` 全量 gitignore），初始为空，由 `query_oni_wiki` 按需从 Wiki 抓取增长；部署后首次查询即自动创建分类目录与 Markdown 文件。

《缺氧》知识库以 `data/oni_rag/**/*.md` **明文 Markdown 为唯一事实来源**（SSOT）：无二进制索引、无 JSON 缓存，运行时由 [`utils/oni_rag.py`](../utils/oni_rag.py) 的 `OniRagLoader` 解析为文档块（每个 `---\n\n---` 分隔的 front-matter 块一个条目），检索用内存派生索引 [`utils/oni_rag_index.py`](../utils/oni_rag_index.py)（CJK bigram 倒排 + BM25 + 标题/标签加权，随块列表身份变化自动重建，不落盘）。

- **读取**：`query_oni_wiki` 统一承载搜索与查找（2026-08 并入原 oni_rag_search）——`top_k>1` 关键词检索、`top_k=1` 标题查找（同页多块按 `page_key` 聚合：`source` URL → `id` 前缀 → 文件+标题），都只读 Markdown。
- **更新**：`query_oni_wiki` 的后台刷新拉取 bwiki API 后**直接写回 Markdown**（见 [`utils/oni_rag_writer.py`](../utils/oni_rag_writer.py)）。数据库是 Wiki 的镜像，Wiki 侧会持续新增/删除/大改词条，因此写回按变更类型分别路由：**新增** → 按分类落到 `data/oni_rag/<分类目录>/_auto.md`（分类来源：调用方 `category` → Wiki categories 映射 → 判定不出落 `99_uncategorized/_auto.md`），并在文件内**按标题序插入**（同标题块相邻）；**大改** → 已有条目就地更新正文（保留其余 front-matter 字段）；**重命名/重定向** → 同页块就地改名（**仅当**标题取自"直接查询该标题"得到的 API 规范化页名，即 MediaWiki 已解析重定向——opensearch 模糊命中的标题不作为改名依据）；**删除** → 移除本地副本（仅当确认为真实缺页）。分类词汇分两层：用户输入词汇（`CATEGORY_DIRS`）与 Wiki 分类词汇（`WIKI_CATEGORY_ALIASES`，如"气体/液体/固体/金属 → 资源"，见 `resolve_wiki_category`）。数据库随工具使用持续演进，人工可直接编辑任一 Markdown 文件，改动即时生效（loader 按文件 (mtime_ns, size) 签名自动重载，同一 mtime 刻度内的连续写入由 size 变化兜底识别）。
- **写入防线**：① 结果校验——API 故障 / 错误码 / 空或过短正文在 `oni_wiki` 层被阻断，不落盘；② **状态区分**——写回前先把拉取结果判为「命中 / 真实不存在 / 上游异常」三态（[`oni_wiki.py`](../core/tools/oni_wiki.py) 的 `_fetch_page`），且每一态都有独立的上游信号：`页面「X」不存在` 只能由 API 明确的 `missingtitle` / `pageid=-1` 产生（[`bwiki_api_parser.py`](../utils/parser/bwiki_api_parser.py) 的 `fetch_wikitext_with_meta`），"页面存在但未返回正文"改为抛 `BWikiPageUnavailableError`；opensearch **请求失败（返回 `None`）与"无候选"（返回 `[]`）严格区分**。因此 API 故障、被拦截、网络抖动、分类查询失败一律视为"不确定"，**绝不执行删除**，宁可保留过期本地副本（已确认不存在的词条仅进入 15 分钟内存缓存，避免重复打 API；上游异常不缓存，网络恢复即重试）；③ **标题净化**——页面标题取 API 回报的规范化页名（已解析重定向），并经 `strip_wiki_markup()` 去掉 `[[A|B]]`/`'''`/`{{模板}}` 等标记，避免 `'''[[精炼金属]]'''` 这类正文写法污染 front-matter 的 title（否则按标题的精确匹配会全部失效，库里留下无法收敛的重复条目）；④ 写前校验——写入器用与 loader 相同的切分规则回读验证（块数不变 + 标题存在），序列化缺陷（如正文误含 `---\n\n---` 块分隔符）在落盘前被拦截，原文件保持不动；⑤ 原子写（tmp + `os.replace`），失败清理残留 tmp。
- **索引**：`data/oni_rag/INDEX.md` 为**生成物且不入库**——每次写入/刷新后由 `OniWikiTool` 去抖（3s）自动重建，也可手动跑 [`scripts/build_oni_index.py`](../scripts/build_oni_index.py)；知识库为空（尚未拉取任何词条）时不生成空索引。
- **测试纪律**：写入器与工具测试一律使用工作区临时目录（`tests/.tmp/`，见 `tests/tmp_utils.py`），**绝不触碰真实数据目录**；`tests/core/tools/test_oni_wiki.py` 内置真实数据只读校验（执行后文件 mtime 快照必须不变）。

工具基类规范见 [`base/tool_base.py`](../base/tool_base.py)（`BaseTool` 的 `name`/`description`/`parameters`/`execute`/`output_filter`/`enable_rtk` 定义）。

### 关联配置（添加新工具时必填）

如果新工具依赖外部 API 或服务，需在 `config/fields/` 中添加对应配置常量，并在 `base/config_views/` 的 `AgentServiceConfig` 中添加 `_FIELD_NAMES` 引用。工具启用开关在 `core/services/agent.py` 中检查。

---

## 三、添加插件

在 `core/plugins/builtin/` 下创建一个插件目录，继承 `AgentPlugin` 并实现需要的钩子方法即可。
插件是**仓库内代码**（随版本发布、被测试与类型检查覆盖）；插件与主进程同权（无沙箱），
因此不放 `data/`——需要用户热插拔且不可信的代码请用 Skills（`data/skills/`，子进程沙箱）。

### 3.1 快速创建

```
core/plugins/builtin/
└── my_plugin/
    └── __init__.py          # 插件入口
```

```python
# core/plugins/builtin/my_plugin/__init__.py
from core.plugins import AgentPlugin

class MyPlugin(AgentPlugin):
    name = "my_plugin"
    description = "示例插件"

    async def on_before_llm(self, messages, ctx):
        messages.insert(1, {"role": "system", "content": "请简短回答。"})

    async def on_after_tool(self, tool_name, result, ctx):
        return f"[脱敏]{result}" if "敏感" in result else None
```

### 3.2 验证插件

```bash
# 在隔离环境中测试所有钩子
python scripts/test_plugin.py core/plugins/builtin/my_plugin/ --verbose
```

### 3.3 完整文档

所有钩子的详细说明、消息保护机制、状态共享、最佳实践见独立文档：[插件开发指南](plugin-development.md)。

---

## 四、添加新命令

在 `commands/` 下新建纯函数文件，无需任何 NoneBot 依赖。然后在 `core/event_bindings.py` 中注册到 dispatcher。

### 4.1 创建 handler 函数

命令处理器是**纯函数**，统一接收 `(event, adapter, send_func, finish_func)` 四个参数。签名定义及现有命令示例参见 [`commands/`](../commands/) 目录下的 handler 源码。

### 4.2 注册到 dispatcher

在 [`core/event_bindings.py`](../core/event_bindings.py) 中调用 `dispatcher.register_command()` 或 `dispatcher.register_message_handler()` 注册。`register_command` 支持 `name`/`handler`/`aliases`/`priority`/`block` 参数，详见 dispatcher 源码。

### 4.3 添加消息处理器（非命令）

对于非命令的消息监听（如自动收集、自动回复），使用 `register_message_handler`：

```python
# core/event_bindings.py
dispatcher.register_message_handler(handle_my_collector,
                                     priority=99, block=False)
```

### 4.4 添加通知处理器

```python
# core/event_bindings.py
dispatcher.register_notice_handler(handle_my_notice,
                                    notice_type="poke")
```

### 4.5 可用权限工具

| 工具 | 用途 |
|------|------|
| `await check_admin(user_id, send_func=None) → bool` | 检查是否为管理员（`async`） |
| `await check_whitelist(user_id, group_id, is_group, send_func=None) → bool` | 检查白名单/黑名单：群聊检查 `allowed_group_ids`，私聊由 `private_chat_list_mode` 决定（`whitelist`/`blacklist`）|

**私聊名单模式**（`private_chat_list_mode`）的行为详见[命令参考 - 权限机制](commands.md#三权限机制)。

### 4.6 测试新命令

由于 handler 是纯函数，可以直接 import 测试，无需 mock NoneBot。测试示例参见 [`tests/commands/`](../tests/commands/) 目录下的测试文件。

### 关联配置（添加新命令时必填）

如果新命令需要权限控制或配置项支持，请确认：

- [ ] 如果命令涉及群聊范围控制，确认 `ALLOWED_GROUP_IDS` / `ALLOWED_FRIEND_IDS` 配置是否需更新
- [ ] 如果命令有独立开关或参数，在 `config/fields/core.py`（或对应文件）中添加配置常量
- [ ] 如果命令使用外部 API（如查询天气、翻译等），在 `config/fields/llm.py` 中添加 API Key 和端点配置
- [ ] 在 `commands.md` 中添加新命令的说明和用法

---

## 五、添加新协议适配器

1. 在 `adapters/` 下新建目录（如 `adapters/telegram/`）
2. 实现消息转换（`message.py`）：平台原生消息 ↔ `base.message.IncomingMessage` / `OutgoingMessage`
3. 实现事件转换（`event.py`）：平台原生事件 → `base.events.MessageEvent`
4. 实现 Bot 适配器（`bot.py`）：继承 `BotProtocol`，实现 `send_message()`、`get_self_info()` 等
5. 在 `bot.py` 入口处将平台事件转为协议抽象后送入 MessageContext

所有业务代码无需修改——MessageContext 对所有协议透明。

---

## 六、管理缓存与热重载

> **⚠️ 迁移中（ADR-0019）**：本节描述的"手工登记清理函数"正在被 **effect 自动追踪**取代
> （`ctx.effect`：组件卸载时按 LIFO 自动回退其副作用）。迁移完成后，新增组件不再需要本节步骤，
> `register_cache_cleaner()` 仅作为过渡期逃生舱保留。**在 P3 落地前，本节写法仍然有效。**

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

## 七、提示词扩展

系统提示词通过 [`utils/prompts.py`](../utils/prompts.py) 的 `PromptRegistry` 管理，采用**静态/动态分离**设计。新增提示词通过 `get_prompt_registry()` 获取全局注册表，再 `register(PromptSection(...))` 注册，最终由 `assemble()` 组装为完整系统提示词。

---

## 八、Agent 上下文压缩、缓存与运行追踪

Agent 服务通过 `core/services/agent_compaction.py`（`AgentCompactionMixin`）管理长对话上下文。分层水位检测（green/yellow/red）、消息序列稳定化、缓存预热与追踪的完整实现见 `core/services/agent_compaction.py` 和 `utils/state/cache_usage.py`、`utils/state/compaction.py` 源码。

### 运行追踪（logs/agent.log）

排查「消息已到达但用户收不到回复」一类静默故障时，常规 `console.log` 会受 `LOG_LEVEL` 过滤且信息分散。`core/agent_trace.py` 提供独立的 JSONL 追踪文件 `logs/agent.log`：每次 agent 运行写入 `session_start` / `llm_call` / `tool_call` / `reply` / `finish` 事件，记录模型、迭代、消息数、耗时、工具名与参数、`send_reply` 三态及最终状态（`replied` / `silent` / `error` / `timeout`）；模型忘记调 `send_reply` 而由兜底逻辑发出时，额外写一条 `reply_fallback` 事件（含 `reason` 与文本）。

- 开关：`ENABLE_AGENT_TRACE`（默认开）、`AGENT_TRACE_TEXT_LIMIT`（默认 2000 字符，超出截断）。
- 实现：独立 logger `jstart.agent`（`propagate=False`，不受控制台日志级别影响），`RotatingFileHandler` 10MB × 3；`ContextVar` 绑定当前运行，`pipeline/runner.py`、`core/services/agent.py`、`core/reply_sink.py` 均在同一 trace 下写入。
- 隐私：用户 ID 脱敏；工具参数/结果、LLM 文本均按上限截断。
- 关闭后 `create_agent_trace()` 返回 `None`，调用方（runner / agent loop / ReplySink）零开销。

### 运行观测面板

追踪日志由 WebUI「运行观测」页（`/observe`）可视化，后端为 [`webui/api/agent_stats.py`](../webui/api/agent_stats.py)：

- `GET /api/agent/stats`：按 `window_minutes`（默认 1440）聚合会话数、已回复 / 沉默 / 兜底 / 异常、运行与 LLM 延迟分位、token 用量（`llm_call.usage`）、工具调用与失败、会话排行、时间分桶、最近会话；未收到 `finish` 的运行标记为 `aborted`。
- `GET /api/agent/health`：日志存在性、大小、最后修改、行数。
- 性能：文件按 `(mtime_ns, size)` 缓存解析结果并放入线程池，最多解析 5 万行；移动端为精简版（统计卡 + 最近会话）。
- 「协议监测」页（原「微信桥接」，`/wechat`）轮询 `GET /api/status/protocols` 展示 OneBot / 微信 / 官方 QQ Bot 分协议在线状态，微信桥接管理操作保留在同一页面。

---

## 九、外部服务集成

各外部服务的端点地址、认证方式、请求/响应格式、错误码分类等定义在对应服务实现源码中：

| 服务 | 实现文件 | 配置字段 |
|------|---------|---------|
| LLM API（OpenAI 兼容） | [`core/services/llm.py`](../core/services/llm.py) | `config/fields/llm.py` |
| 百度云 OCR | [`core/services/ocr.py`](../core/services/ocr.py) | `config/fields/vision.py` |
| 百度云内容审核 | [`core/services/audit.py`](../core/services/audit.py) | `config/fields/security.py` |
| DashScope Rerank | [`utils/network/rerank.py`](../utils/network/rerank.py) | `config/fields/memory.py` |
| 阿里云 IQS（联网搜索） | [`utils/network/aliyun_iqs.py`](../utils/network/aliyun_iqs.py) | `config/fields/agent.py` |

### 9.1 内部工具模块

以下工具模块由 Agent 工具或管线步骤内部调用，无需独立配置：

| 模块 | 实现文件 | 用途 |
|------|---------|------|
| 缺氧 Wiki API 解析器 | [`utils/parser/bwiki_api_parser.py`](../utils/parser/bwiki_api_parser.py) | 通过 MediaWiki API 获取 Wikitext，解析 HTML 信息框，供 oni_wiki Agent 工具使用 |
| 缺氧知识库读取层 | [`utils/oni_rag.py`](../utils/oni_rag.py) | `RagChunk` + `OniRagLoader`：扫描 `data/oni_rag/**/*.md`（不入库、按需增长，目录缺失时返回空列表）、解析 front-matter、切分文档块、(mtime_ns, size) 签名热加载；供 oni_rag_search / oni_wiki / 索引脚本共用 |
| 缺氧知识库写入器 | [`utils/oni_rag_writer.py`](../utils/oni_rag_writer.py) | 知识库 Markdown 写入：front-matter 序列化、按标题就地更新（保留未知键）、追加新块、API 文本→Markdown 转换、写前校验回退；由 oni_wiki 后台刷新调用 |
| 身份命名空间 | [`base/identity.py`](../base/identity.py) | 平台前缀 ID 构造/解析/规范化（`qq:u:` / `qqbot:u:` / `qqbot:g:` / `qqbot:gu:` / `wechat:u:`），`make_conversation_id` / `same_id` 等 |
| CQ 码解析层 | [`base/message.py`](../base/message.py) | `parse_cq_codes` / `segment_to_cq_text` / `expand_cq_segments`：把 CQ 码按适配器字典翻译为平台原生段（无能力时丢弃或文本降级） |
| 回复工具与会话 | [`core/reply_sink.py`](../core/reply_sink.py)、[`core/tools/send_reply.py`](../core/tools/send_reply.py)、[`core/agent_session.py`](../core/agent_session.py)、[`core/event_bus.py`](../core/event_bus.py) | 发送回执三态、拟人延迟、被动回复配额、会话 inbox/快照、事件总线最小内核 |
| 文字卡片 | [`utils/text/text_card.py`](../utils/text/text_card.py) | 长回复合成 PNG（文本 + 表情包块级插入、GIF 首帧、磁盘缓存），用于无合并转发能力的协议 |
| Token 估算 | [`utils/infra/token_counter.py`](../utils/infra/token_counter.py) | 使用 tiktoken 本地估算消息列表 token 数，用于 Agent 水位检测 |
| 自动黑名单 | [`utils/text/auto_blacklist.py`](../utils/text/auto_blacklist.py) | 跟踪注入检测/安全扫描触发次数，超过阈值自动加入黑名单并热重载生效 |

## 十、核心模块速查

> 核心模块的综合索引表统一维护在 [`README.md`](README.md#模块速览源码位置--对应文档) 的"模块速览"一节。本节仅列出 dev-guide 各章节涉及的关键源码路径，完整的模块→文件映射请以 README.md 为准。

### 10.1 历史修订的模块要点

| 模块 | 文件 | 备注 |
|------|------|------|
| 管线编排 | [`pipeline/runner.py`](../pipeline/runner.py) | 12 步消息管线公共编排器（`run_message_pipeline`）；[`pipeline/message_context.py`](../pipeline/message_context.py) 提供步骤方法 |
| 短期上下文管理 | [`pipeline/manager.py`](../pipeline/manager.py) | 短期上下文 CRUD、Agent 历史提交 `commit_agent_history()` |
| 消息发送器 | [`pipeline/message_sender.py`](../pipeline/message_sender.py) | 分段发送：文本 + 表情包交替 |
| 上下文安全扫描 | [`pipeline/security.py`](../pipeline/security.py) | 多轮渐进式攻击检测（`is_context_safe()`） |
| 事件处理器入口 | [`handlers/message.py`](../handlers/message.py) | 唯一直接使用 NoneBot `on_message` **装饰器**的文件（`core/event_bindings.py` 亦调用 `on_message` 做命令/通知绑定） |
| 配置注入 | [`base/configurable.py`](../base/configurable.py) | `Configurable` 混入类，提供统一 `_get_cfg()` |
| ConfigView 基类 | [`base/config_view_base.py`](../base/config_view_base.py) | `ConfigViewBase`；字段映射元类 `_SettingsMeta` 在 [`config/config_loader.py`](../config/config_loader.py#L195)

### 10.2 事件处理器（handlers/）

事件处理器与命令（commands/）的区别：命令**需要用户输入命令前缀**触发，而事件处理器**自动响应**消息/通知事件。注册方式统一在 [`core/event_bindings.py`](../core/event_bindings.py) 中通过 `dispatcher.register_message_handler()` / `register_notice_handler()` 完成。

| 处理器 | 文件 | 触发条件 | 职责 |
|--------|------|---------|------|
| 主消息处理器 | [`handlers/message.py`](../handlers/message.py) | 任何非命令的群/私聊消息 | 消息去重 → 协议前置转换 → 委托 `pipeline/runner.py::run_message_pipeline` 执行 12 步管线（项目中唯一以 `on_message` 装饰器形式注册的处理器文件；`core/event_bindings.py` 亦调用 `on_message()` 做命令/通知动态绑定） |
| 戳一戳通知 | [`handlers/poke.py`](../handlers/poke.py) | 机器人被戳一戳 | 根据配置回戳或回复消息 |
| 表情包收集 | [`handlers/collector.py`](../handlers/collector.py) | 群聊中的图片消息 | 自动将图片添加至表情包库 |
| 微信桥接 | [`handlers/wechat_bridge.py`](../handlers/wechat_bridge.py) | 启动时（`on_startup` 事件） | 注册微信消息回调，将微信消息转交 `pipeline/runner.py::run_message_pipeline` 走同一 12 步管线 |

所有 handler 均为纯函数，接收 `(event, adapter, send_func, finish_func)` 四个参数。

---

## 十一、实用脚本工具（scripts/）

| 脚本 | 用途 |
|------|------|
| [`init_env.py`](../scripts/init_env.py) | 一键生成并引导填写 `.env`：必填项（管理员/白名单/LLM Key）+ 配置预设选择（`--preset` 直接指定），仅标准库、安装依赖前可运行 |
| [`build_webui.py`](../scripts/build_webui.py) | 一键构建 WebUI 前端：检查 Node 版本、安装依赖、构建并复制产物到后端静态目录（跨平台） |
| [`test_plugin.py`](../scripts/test_plugin.py) | 插件行为验证工具：隔离环境中测试插件的 5 个钩子，支持 --verbose/--hook/--timeout |
| [`mask_log.py`](../scripts/mask_log.py) | 日志脱敏（替换 QQ 号等敏感信息），由 logrotate 轮转后自动调用 |
| [`export_file_memory.py`](../scripts/export_file_memory.py) | 从文件记忆后端（JSONL + SQLite FTS5）导出记忆为 JSONL 格式 |
| [`export_chromadb_memory.py`](../scripts/export_chromadb_memory.py) | 从 ChromaDB 后端导出长期记忆为 JSONL 格式 |
| [`import_memory.py`](../scripts/import_memory.py) | 将导出的 JSONL 文件导入到指定记忆后端（file / chromadb） |
| [`migrate_chromadb_to_file.py`](../scripts/migrate_chromadb_to_file.py) | ChromaDB → 文件记忆后端迁移 |
| [`migrate_file_to_chromadb.py`](../scripts/migrate_file_to_chromadb.py) | 文件记忆后端 → ChromaDB 迁移 |
| [`gen_tree.py`](../scripts/gen_tree.py) | 生成项目目录结构树，自动读取 `.gitignore` 排除规则 |
| [`build_oni_index.py`](../scripts/build_oni_index.py) | 重建 `data/oni_rag/INDEX.md` 知识库索引（**生成物、不入库**；经 `OniRagLoader` 解析，统计数与运行期一致；知识库为空时不生成；写入/刷新后 `OniWikiTool` 会自动去抖重建，本脚本用于手动兜底/首次生成） |
| [`inspect_oni_message.py`](../scripts/inspect_oni_message.py) | OniChat 消息格式分析工具，dump 后分析 JSON 结构 |
