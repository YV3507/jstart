# 文档中心

> **原则**：源码是 SSOT（Single Source of Truth），文档以引用代码位置为主，不重复罗列代码细节。

## 读者导航

| 场景 | 文档 |
|------|------|
| 新用户：5 步跑通核心功能 | [quick-start.md](quick-start.md) |
| 生产部署与运维（systemd / Nginx / ChromaDB） | [deployment.md](deployment.md) |
| 理解整体架构、数据流与设计决策 | [architecture.md](architecture.md) |
| 二次开发（加命令 / 工具 / 服务 / 适配器） | [dev-guide.md](dev-guide.md) |
| 插件开发（运行时钩子） | [plugin-development.md](plugin-development.md) |
| 运行与编写测试 | [testing.md](testing.md) |
| 命令参考（所有人） | [commands.md](commands.md) |
| WebUI 桌面端前端开发 | [webui-frontend.md](webui-frontend.md) |
| 移动端 APK 应用开发 | [webui-mobile.md](webui-mobile.md) |

## 新用户入门

| 文档 | 内容 |
|------|------|
| [quick-start.md](quick-start.md) | 快速开始（5 步跑通核心功能，WebUI 在线配置） |
| [deployment.md](deployment.md) | 生产部署与运维（systemd / 日志轮转 / Nginx / ChromaDB） |

## 开发者文档

| 文档 | 内容 |
|------|------|
| [architecture.md](architecture.md) | 整体架构、启动生命周期、并发模型、模块速览 |
| [dev-guide.md](dev-guide.md) | 二次开发指南（代码位置速查） |
| [testing.md](testing.md) | 测试运行方式、覆盖范围、编写约定 |
| [plugin-development.md](plugin-development.md) | 插件系统架构、钩子参考、创建与部署 |

## 参考手册

| 文档 | 适合谁 | 内容 |
|------|--------|------|
| [commands.md](commands.md) | **所有人** | 命令参考手册 |
| [webui-frontend.md](webui-frontend.md) | **前端开发者** | WebUI 前端技术栈与路由设计 |
| [webui-mobile.md](webui-mobile.md) | **前端开发者** | 移动端 APK 应用架构、构建与发布流程 |

## 配置与 API 资源

- **配置参考**：[`config/fields/`](../config/fields/)（代码即文档，所有配置项的默认值与说明）
- **API 文档**：启动 WebUI 后访问 `{mount_path}/docs`（OpenAPI/Swagger）
- **架构决策**：[archive/adr/](archive/adr/) 归档了关键设计决策的背景和选型原因（最新：[ADR-0019 上下文范式与插件树](archive/adr/0019-context-paradigm-and-plugin-tree.md)，分期规划中、尚未开工）

## 模块速览（源码位置 → 对应文档）

| 模块 | 源码位置 | 文档 |
|------|----------|------|
| **协议抽象层** | [`base/`](../base/) | [architecture.md#21-分层设计](architecture.md#21-分层设计) |
| **OneBot V11 适配器** | [`adapters/onebot_v11/`](../adapters/onebot_v11/) | [dev-guide.md#十核心模块速查](dev-guide.md#十核心模块速查) |
| **NapCat 兼容层** | [`adapters/onebot_v11/napcat_compat.py`](../adapters/onebot_v11/napcat_compat.py) | [dev-guide.md#十核心模块速查](dev-guide.md#十核心模块速查) |
| **微信适配器** | [`adapters/wechat/`](../adapters/wechat/) | [quick-start.md#10-微信适配器配置可选](quick-start.md#10-微信适配器配置可选) |
| **QQ 官方机器人适配器** | [`adapters/qqbot/`](../adapters/qqbot/) | [quick-start.md#11-官方-qq-bot-接入可选](quick-start.md#11-官方-qq-bot-接入可选) |
| **身份命名空间** | [`base/identity.py`](../base/identity.py) | [architecture.md#235-身份命名空间与-peer-来源](architecture.md#235-身份命名空间与-peer-来源) |
| **应用生命周期** | [`core/application.py`](../core/application.py) | [architecture.md#二后端架构](architecture.md#二后端架构) |
| **NoneBot 绑定薄层** | [`core/event_bindings.py`](../core/event_bindings.py) | [dev-guide.md#四添加新命令](dev-guide.md#四添加新命令) |
| **事件注册中心** | [`core/dispatcher.py`](../core/dispatcher.py) | [dev-guide.md#四添加新命令](dev-guide.md#四添加新命令) |
| **服务初始化** | [`core/init_modules.py`](../core/init_modules.py) | [architecture.md#22-服务定位器模式](architecture.md#22-服务定位器模式) |
| **ConfigView 中枢** | [`core/config_view.py`](../core/config_view.py) | [architecture.md#24-配置管理与热重载](architecture.md#24-配置管理与热重载) |
| **LLM 服务** | [`core/services/llm.py`](../core/services/llm.py) | [dev-guide.md#九外部服务集成](dev-guide.md#九外部服务集成) |
| **Agent 服务** | [`core/services/agent.py`](../core/services/agent.py) | [architecture.md#23-消息处理流程](architecture.md#23-消息处理流程) |
| **Agent 插件框架** | [`core/plugins/`](../core/plugins/) | [plugin-development.md](plugin-development.md) |
| **Agent 钩子混入** | [`core/services/agent_hook_mixin.py`](../core/services/agent_hook_mixin.py) | [plugin-development.md#八架构说明](plugin-development.md#八架构说明) |
| **记忆服务** | [`core/services/memory.py`](../core/services/memory.py) | [architecture.md#41-长期记忆门面模式--双后端](architecture.md#41-长期记忆门面模式--双后端) |
| **内容审核服务** | [`core/services/audit.py`](../core/services/audit.py) | [architecture.md#25-安全体系](architecture.md#25-安全体系) |
| **OCR 服务** | [`core/services/ocr.py`](../core/services/ocr.py) | [dev-guide.md#消息管线步骤速查](dev-guide.md#消息管线步骤速查) |
| **表情包服务** | [`core/services/meme.py`](../core/services/meme.py) | [architecture.md#42-表情包-sqlite](architecture.md#42-表情包-sqlite) |
| **图像描述服务** | [`core/services/image_caption.py`](../core/services/image_caption.py) | [dev-guide.md#十核心模块速查](dev-guide.md#十核心模块速查) |
| **自定义图像描述** | [`utils/media/image_caption/custom.py`](../utils/media/image_caption/custom.py) | [dev-guide.md#十核心模块速查](dev-guide.md#十核心模块速查) |
| **Agent 工具层** | [`core/tools/`](../core/tools/) | [dev-guide.md#二添加新-agent-工具](dev-guide.md#二添加新-agent-工具) |
| **回复工具与会话层** | [`core/tools/send_reply.py`](../core/tools/send_reply.py)、[`core/tools/wait.py`](../core/tools/wait.py)、[`core/reply_sink.py`](../core/reply_sink.py)、[`core/agent_session.py`](../core/agent_session.py)、[`core/event_bus.py`](../core/event_bus.py) | [architecture.md#232-agent-only-模式与回复工具](architecture.md#232-agent-only-模式与回复工具) |
| **决策闸门与成本预算** | [`core/agent_gate.py`](../core/agent_gate.py)、[`core/agent_budget.py`](../core/agent_budget.py) | [architecture.md#232-agent-only-模式与回复工具](architecture.md#232-agent-only-模式与回复工具) |
| **最近来源注册表** | [`core/peer_activity.py`](../core/peer_activity.py) + [`webui/api/peers.py`](../webui/api/peers.py) | [architecture.md#235-身份命名空间与-peer-来源](architecture.md#235-身份命名空间与-peer-来源) |
| **文字卡片降级** | [`utils/text/text_card.py`](../utils/text/text_card.py) | [architecture.md#233-文字卡片降级](architecture.md#233-文字卡片降级) |
| **缺氧知识库** | [`data/oni_rag/`](../data/oni_rag/)（明文 Markdown 即数据库，SSOT；不入库、初始为空、按需从 Wiki 增长）+ [`utils/oni_rag_index.py`](../utils/oni_rag_index.py)（内存检索：bigram 倒排 + BM25）+ [`utils/oni_rag_writer.py`](../utils/oni_rag_writer.py)（写入：就地更新 / 新增按分类落到 `<分类目录>/_auto.md` 并按标题序插入 / Wiki 侧重命名·删除同步）+ [`scripts/build_oni_index.py`](../scripts/build_oni_index.py)（索引生成） | [dev-guide.md#缺氧知识库dataoni_rag-明文-markdown-即数据库不入库按需增长](dev-guide.md#缺氧知识库dataoni_rag-明文-markdown-即数据库不入库按需增长) |
| **Skills 执行子系统** | [`skills/`](../skills/)（registry / meta / ast_analysis / sandbox / executor）+ [`core/services/skill_runner.py`](../core/services/skill_runner.py)（注册表/子进程池单例）+ [`core/tools/skill_execution.py`](../core/tools/skill_execution.py)（Agent 工具桥接点） | [dev-guide.md#二添加新-agent-工具](dev-guide.md#二添加新-agent-工具) |
| **消息管线编排** | [`pipeline/runner.py`](../pipeline/runner.py)（`run_message_pipeline` 公共编排器，handlers 两入口仅提供回调差异） | [architecture.md#23-消息处理流程](architecture.md#23-消息处理流程) |
| **管线步骤容器** | [`pipeline/message_context.py`](../pipeline/message_context.py)（12 步步骤方法，由 runner.py 编排） | [architecture.md#23-消息处理流程](architecture.md#23-消息处理流程) |
| **管线数据容器** | [`pipeline/message_context_data.py`](../pipeline/message_context_data.py) | [architecture.md#23-消息处理流程](architecture.md#23-消息处理流程) |
| **管线步骤** | [`pipeline/steps/`](../pipeline/steps/) | [dev-guide.md#消息管线步骤速查](dev-guide.md#消息管线步骤速查) |
| **消息发送器** | [`pipeline/message_sender.py`](../pipeline/message_sender.py) | [architecture.md#23-消息处理流程](architecture.md#23-消息处理流程) |
| **消息解析器** | [`pipeline/parser.py`](../pipeline/parser.py) | [dev-guide.md#十核心模块速查](dev-guide.md#十核心模块速查) |
| **短期上下文管理** | [`pipeline/manager.py`](../pipeline/manager.py) | [dev-guide.md#十核心模块速查](dev-guide.md#十核心模块速查) |
| **上下文安全扫描** | [`pipeline/security.py`](../pipeline/security.py) | [architecture.md#23-消息处理流程](architecture.md#23-消息处理流程) |
| **命令模块** | [`commands/`](../commands/) | [commands.md](commands.md) |
| **命令纯函数核心** | [`commands/actions_base.py`](../commands/actions_base.py) | [dev-guide.md#四添加新命令](dev-guide.md#四添加新命令) |
| **事件处理器** | [`handlers/`](../handlers/) | [dev-guide.md#十核心模块速查](dev-guide.md#十核心模块速查) |
| **消息去重** | [`utils/state/message_dedup.py`](../utils/state/message_dedup.py) | [architecture.md#七全局状态管理](architecture.md#七全局状态管理) |
| **后台任务追踪** | [`utils/state/bg_tasks.py`](../utils/state/bg_tasks.py)（`track()` 统一追踪 fire-and-forget 任务，热重载自动取消） | [architecture.md#七全局状态管理](architecture.md#七全局状态管理) |
| **记忆后端** | [`memory/`](../memory/) | [architecture.md#41-长期记忆门面模式--双后端](architecture.md#41-长期记忆门面模式--双后端) |
| **记忆摘要工具** | [`memory/summary_utils.py`](../memory/summary_utils.py) | [architecture.md#41-长期记忆门面模式--双后端](architecture.md#41-长期记忆门面模式--双后端) |
| **基础设施** | [`utils/infra/`](../utils/infra/) | [architecture.md#21-分层设计](architecture.md#21-分层设计) / [architecture.md#七全局状态管理](architecture.md#七全局状态管理) |
| **状态管理** | [`utils/state/`](../utils/state/) | [architecture.md#七全局状态管理](architecture.md#七全局状态管理) |
| **网络工具** | [`utils/network/`](../utils/network/) | [dev-guide.md#九外部服务集成](dev-guide.md#九外部服务集成) |
| **文本工具** | [`utils/text/`](../utils/text/) | [dev-guide.md#十核心模块速查](dev-guide.md#十核心模块速查) |
| **限流与重试** | [`utils/throttle/`](../utils/throttle/) | [architecture.md#27-限流与重试](architecture.md#27-限流与重试) |
| **媒体工具** | [`utils/media/`](../utils/media/) | [dev-guide.md#十核心模块速查](dev-guide.md#十核心模块速查) |
| **熔断器** | [`utils/infra/circuit_breaker.py`](../utils/infra/circuit_breaker.py) | [architecture.md#210-熔断器](architecture.md#210-熔断器) |
| **资源监控** | [`core/services/resource_monitor.py`](../core/services/resource_monitor.py)（内存/CPU/磁盘 IO/断线告警） | [architecture.md#53-进程守护与运维](architecture.md#53-进程守护与运维) |
| **踢人风暴检测** | [`core/services/kick_storm.py`](../core/services/kick_storm.py) | [architecture.md#53-进程守护与运维](architecture.md#53-进程守护与运维) |
| **Prometheus 指标** | [`utils/infra/metrics.py`](../utils/infra/metrics.py) + [`webui/api/metrics.py`](../webui/api/metrics.py) | [dev-guide.md#十核心模块速查](dev-guide.md#十核心模块速查) |
| **Agent 工具基类** | [`base/tool_base.py`](../base/tool_base.py) | [dev-guide.md#二添加新-agent-工具](dev-guide.md#二添加新-agent-工具) |
| **微信消息降级** | [`adapters/wechat/degrade.py`](../adapters/wechat/degrade.py) | [quick-start.md#104-降级模式](quick-start.md#104-降级模式) |
| **微信限流器** | [`utils/throttle/sliding_window.py`](../utils/throttle/sliding_window.py)（`SlidingWindowRateLimiter`，微信/全局/用户/发送统一复用） | [architecture.md#27-限流与重试](architecture.md#27-限流与重试) |
| **配置字段定义** | [`config/fields/`](../config/fields/) | [architecture.md#24-配置管理与热重载](architecture.md#24-配置管理与热重载) |
| **配置预设** | [`config/presets/`](../config/presets/) | [architecture.md#24-配置管理与热重载](architecture.md#24-配置管理与热重载) |
| **字段元数据** | [`config/fields/`](../config/fields/) 的 `FIELD_META` + [`config/field_meta.py`](../config/field_meta.py)（聚合派生） | [architecture.md#28-字段可见性系统](architecture.md#28-字段可见性系统) |
| **日志配置** | [`config/logging_config.py`](../config/logging_config.py) | [architecture.md#29-日志架构](architecture.md#29-日志架构) |
| **提示词注册表** | [`utils/prompts.py`](../utils/prompts.py) | [dev-guide.md#七提示词扩展](dev-guide.md#七提示词扩展) |
| **测试套件** | [`tests/`](../tests/) | [testing.md](testing.md) |
| **运维脚本** | [`scripts/`](../scripts/) | [dev-guide.md#十一实用脚本工具scripts](dev-guide.md#十一实用脚本工具scripts) |
| **WebUI 后端** | [`webui/`](../webui/) | [webui-frontend.md](webui-frontend.md) |
| **WebUI 前端** | [`webui-frontend/`](../webui-frontend/) | [webui-frontend.md](webui-frontend.md) |
| **移动端应用** | [`webui-mobile/`](../webui-mobile/)（React + antd-mobile + Capacitor，Android APK） | [webui-mobile.md](webui-mobile.md) |
