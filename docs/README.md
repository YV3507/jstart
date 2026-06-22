# 文档中心

> **原则**：源码是 SSOT（Single Source of Truth），文档以引用代码位置为主，不重复罗列代码细节。

## 新用户入门

| 文档 | 内容 |
|------|------|
| [quick-start.md](quick-start.md) | 从零部署到运维配置 |

## 开发者文档

| 文档 | 内容 |
|------|------|
| [architecture.md](architecture.md) | 整体架构、启动生命周期、并发模型、模块速览 |
| [dev-guide.md](dev-guide.md) | 二次开发指南（代码位置速查） |
| [testing.md](testing.md) | 测试运行方式、覆盖范围、编写约定 |

## 参考手册

| 文档 | 适合谁 | 内容 |
|------|--------|------|
| [commands.md](commands.md) | **所有人** | 命令参考手册 |
| [webui-frontend.md](webui-frontend.md) | **前端开发者** | WebUI 前端技术栈与路由设计 |

**配置参考**：[`config/fields/`](../config/fields/)（代码即文档，所有配置项的默认值与说明）
**API 文档**：启动 WebUI 后访问 `{mount_path}/docs`（OpenAPI/Swagger）
**架构决策**：[archive/adr/](archive/adr/) 归档了关键设计决策的背景和选型原因。

## 模块速览（源码位置 → 对应文档）

| 模块 | 源码位置 | 文档 |
|------|----------|------|
| 协议抽象层 | [`base/`](../base/) | [architecture.md#二层设计](architecture.md#21-分层设计) |
| OneBot V11 适配器 | [`adapters/onebot_v11/`](../adapters/onebot_v11/) | [dev-guide.md#九核心模块速查](dev-guide.md#九核心模块速查) |
| 微信适配器 | [`adapters/wechat/`](../adapters/wechat/) | [quick-start.md#11-微信适配器配置](quick-start.md#11-微信适配器配置) |
| 应用生命周期 | [`core/application.py`](../core/application.py) | [architecture.md#二后端架构](architecture.md#二后端架构) |
| 服务初始化 | [`core/init_modules.py`](../core/init_modules.py) | [architecture.md#22-服务定位器模式](architecture.md#22-服务定位器模式) |
| 事件注册中心 | [`core/dispatcher.py`](../core/dispatcher.py) | [dev-guide.md#三添加新命令](dev-guide.md#三添加新命令) |
| LLM 服务 | [`core/services/llm.py`](../core/services/llm.py) | [dev-guide.md#八外部服务集成](dev-guide.md#八外部服务集成) |
| Agent 服务 | [`core/services/agent.py`](../core/services/agent.py) | [architecture.md#23-消息处理流程](architecture.md#23-消息处理流程) |
| 记忆服务 | [`core/services/memory.py`](../core/services/memory.py) | [architecture.md#43-长期记忆系统](architecture.md#43-长期记忆系统) |
| 消息管线编排 | [`pipeline/message_context.py`](../pipeline/message_context.py) | [architecture.md#23-消息处理流程](architecture.md#23-消息处理流程) |
| 管线步骤 | [`pipeline/steps/`](../pipeline/steps/) | [dev-guide.md#消息管线步骤速查](dev-guide.md#消息管线步骤速查) |
| 消息发送 | [`pipeline/message_sender.py`](../pipeline/message_sender.py) | [architecture.md#231-pipeline-事务性回滚](architecture.md#231-pipeline-事务性回滚) |
| 短期上下文管理 | [`pipeline/manager.py`](../pipeline/manager.py) | [dev-guide.md#九核心模块速查](dev-guide.md#九核心模块速查) |
| 上下文安全扫描 | [`pipeline/security.py`](../pipeline/security.py) | [architecture.md#23-消息处理流程](architecture.md#23-消息处理流程) |
| 命令模块 | [`commands/`](../commands/) | [commands.md](commands.md) |
| 事件处理器 | [`handlers/`](../handlers/) | [dev-guide.md#三添加新命令](dev-guide.md#三添加新命令) |
| 记忆后端 | [`memory/`](../memory/) | [testing.md#二测试覆盖范围](testing.md#二测试覆盖范围) |
| 基础设施 | [`utils/infra/`](../utils/infra/) | [architecture.md#21-分层设计](architecture.md#21-分层设计) |
| 状态管理 | [`utils/state/`](../utils/state/) | [architecture.md 状态域管理](architecture.md) |
| 配置字段定义 | [`config/fields/`](../config/fields/) | [architecture.md#24-配置管理与热重载](architecture.md#24-配置管理与热重载) |
| 配置预设 | [`config/presets/`](../config/presets/) | [architecture.md#24-配置管理与热重载](architecture.md#24-配置管理与热重载) |
| 提示词注册表 | [`config/prompts.py`](../config/prompts.py) | [dev-guide.md#六提示词扩展](dev-guide.md#六提示词扩展) |
| 测试套件 | [`tests/`](../tests/) | [testing.md](testing.md) |
| WebUI 后端 | [`webui/`](../webui/) | [webui-frontend.md](webui-frontend.md) |
| WebUI 前端 | [`webui-frontend/`](../webui-frontend/) | [webui-frontend.md](webui-frontend.md) |
