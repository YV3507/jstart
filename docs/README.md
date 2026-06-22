# Jstart 文档中心

欢迎！本文档系统涵盖 Jstart 的架构设计、部署运维、功能模块和开发指南。

---

## 快速上手

| 文档 | 适合谁 | 内容 |
|------|--------|------|
| [README.md](../README.md) | 所有人 | 项目简介、特性清单、技术栈总览 |
| [quick-start.md](quick-start.md) | **新用户** | 从零部署 → 运维配置 → 故障排查 → 微信适配器配置 |
| [architecture.md](architecture.md) | 所有开发者 | 整体架构 + 目录概览 mermaid 图（替代原 project-structure.md）|

## 架构与设计

| 文档 | 内容 |
|------|------|
| [architecture.md](architecture.md) | 整体架构 + 启动生命周期 + 并发模型 + 关键算法 + 数据库 Schema + 可靠性设计 |
| [file-memory.md](file-memory.md) | 文件记忆方案：数据架构、FTS5 检索、人格记忆、配置项 |
| [security.md](security.md) | 安全体系：六层过滤、PII 检测、注入检测、自动黑名单 |
| [meme-system.md](meme-system.md) | 表情包系统：存储架构、五级回退链、自动学习、WebUI 管理 |

## 架构决策记录（ADR）

| 文档 | 内容 | 状态 |
|------|------|------|
| [ADR-0001](adr/0001-fts5-over-elasticsearch.md) | FTS5 而非 Elasticsearch | Accepted |
| [ADR-0002](adr/0002-fake-qq-mapping.md) | 伪 QQ 映射（微信桥接） | Accepted |
| [ADR-0003](adr/0003-file-memory.md) | 文件记忆而非纯向量库 | Accepted |
| [ADR-0004](adr/0004-nonebot-single-file.md) | NoneBot 绑定限定于单文件 | Accepted |
| [ADR-0005](adr/0005-service-registry.md) | ServiceRegistry 服务定位器模式 | Accepted |
| [ADR-0006](adr/0006-configview.md) | ConfigView 模式 | Accepted |
| [ADR-0007](adr/0007-pipeline-steps.md) | 12 步消息管线 | Accepted |

> **评审周期**：每季度评审一次 ADR，确认各决策仍符合当前需求。评审结论更新对应 ADR 的 `Status` 字段。

## 功能模块

| 文档 | 内容 |
|------|------|
| [commands.md](commands.md) | 完整命令参考：管理员命令、用户命令、参数说明、内联表情语法 |
| [configuration.md](configuration.md) | 配置分组索引（完整默认值见 `config/fields/`） |
| [config/presets/](../config/presets/) | 5 个场景化配置预设（源码即文档） |

## 开发扩展

| 文档 | 内容 |
|------|------|
| [dev-guide.md](dev-guide.md) | 二次开发指南 + 外部服务集成规范 + 核心 API 速查 |
| [testing.md](testing.md) | 测试运行方式、覆盖范围、编写新测试的约定 |

## WebUI

| 文档 | 内容 |
|------|------|
| [webui-api.md](webui-api.md) | WebUI API 端点速览（详细接口见 OpenAPI） |
| [webui-frontend.md](webui-frontend.md) | 前端技术栈、路由设计、认证体系、目录结构 |

## 配置参考

- **[config/fields/](../config/fields/)** — 230+ 项配置的默认值与详尽说明（按域拆分 5 个文件，代码即文档）
- **[config/presets/](../config/presets/)** — 5 个场景化配置预设（minimal / balanced / full / performance / debug）

---

> 文档维护：修改代码后，请同步更新对应文档。核心设计决策（排序公式、启动流程、可靠性策略）已归并入 `architecture.md` 附录，避免分散在多个文件中导致遗漏。
