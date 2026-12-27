# Jstart

**协议前置（Protocol-First）智能对话机器人框架**，基于大语言模型（LLM）构建，支持长期记忆、多模态感知、Agent 工具调用和多协议接入。

[![Python](https://img.shields.io/badge/Python-3.11.5%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![NoneBot2](https://img.shields.io/badge/NoneBot2-%3E%3D2.4-blueviolet?logo=python&logoColor=white)](https://nonebot.dev/)
[![OneBot](https://img.shields.io/badge/OneBot-V11-2ecc71)](https://onebot.dev/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.135-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=white)](https://react.dev/)
[![SQLite](https://img.shields.io/badge/SQLite-FTS5-003B57?logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)

当前内置 **OneBot V11**（QQ）、**WeChat**（微信）与 **QQ 官方机器人 QQBot** 三个协议适配器：OneBot 可接入 QQ 生态（NapCat / LLOneBot），WeChat 走 iLink 桥接，QQBot 直连官方开放平台（WebSocket / Webhook）。协议抽象层使得添加新平台（Telegram、Discord 等）无需修改业务代码；所有业务逻辑只依赖 `base/` 中的协议抽象，平台身份统一为命名空间字符串（如 `qq:u:` / `qqbot:u:` / `wechat:u:`）。

---

## 🏗 架构概览

```mermaid
flowchart LR
    subgraph 接入层["接入层 (Adapters)"]
        QQ["OneBot V11<br/>NapCat / LLOneBot"]
        WX["WeChat<br/>iLink SDK"]
        QB["QQ 官方机器人<br/>QQBot（WebSocket / Webhook）"]
    end
    subgraph 抽象层["协议抽象层 (base/)"]
        EV["MessageEvent / BotProtocol"]
    end
    subgraph 业务层["业务层 (core/ + pipeline/ + handlers/)"]
        RT["路由 & 安全扫描"]
        DM["对话 & 多模态"]
        AG["Agent 工具调用"]
        MEM["长期记忆<br/>文件 JSONL+FTS5 / 可选 ChromaDB"]
    end
    subgraph 管理面["管理面"]
        UI["WebUI<br/>FastAPI + React 双端"]
        CFG["配置系统<br/>env / settings.json / 预设"]
    end

    QQ --> EV
    WX --> EV
    QB --> EV
    EV --> RT --> DM --> AG
    AG --> MEM
    CFG -.-> DM
    UI <--> CFG
```

---

## ✨ 特性速览

| 类别 | 能力 |
|------|------|
| **智能对话** | OpenAI 兼容 API（DeepSeek、通义千问、ChatGLM 等），人格化系统提示词，自适应深度路由（简单闲聊 / 技术问答 / 复杂推理 / 注入拦截 四路分流） |
| **长期记忆** | 文件记忆（JSONL + SQLite FTS5），可选 ChromaDB；叙事摘要、实体提取、即时事实、热迁移 |
| **多模态** | 百度 OCR 文字识别 + 阿里云百炼 / 百度图像描述，看图回忆 |
| **多层安全** | 本地黑名单 → PII 检测 → 百度审核 → 注入检测 → 上下文渐进式安全扫描（多路独立防线） |
| **Agent 工具** | Function Calling：记忆检索、联网搜索、知识库查询（《缺氧》知识库为本地 `data/oni_rag/` 明文 Markdown，**不随仓库分发**，按需从 Wiki 抓取并增长；写入后自动重建索引）、表情包检索/看图、AI 绘图（Agnes Image，可选）、URL 抓取、系统时间；RTK 实时输出过滤 + 缓存预热 |
| **Agent 主动回复** | `send_reply` / `wait` 工具 + 会话 inbox：回复成为显式动作（不调用即静默），可感知思考期间的新消息；拟人延迟、被动回复配额与决策闸门均可配置，默认私聊与群聊全量启用（`AGENT_ONLY_ADMIN_PRIVATE` 可回滚为仅管理员私聊） |
| **表情包系统** | SQLite 本地库 + 五级回退链（本地 → 商城 → 小黄豆 → emoji → 静默），自动收集 / 学习 |
| **热重载** | `/重载服务` 运行时更新绝大多数配置，事务性回滚，自动清理缓存 |
| **配置预设** | 内置 `minimal` / `balanced` / `full` 三套场景预设，启动自动应用（默认满配置，bot 进程自身常驻约 170 MB；任意字段可被 env / WebUI 单独覆盖） |
| **WebUI** | FastAPI + React 管理后台（桌面端 + Android APK 双端，共享 `webui-shared/`）：状态监控、Agent 运行观测面板（LLM/工具/耗时/token/兜底，聚合 `logs/agent.log`）、协议监测（OneBot / 微信 / 官方 QQ Bot 分协议在线状态）、实时日志（xterm 终端流）、配置编辑与备份、来源选择器（从最近消息添加 QQ 号 / 群号）、表情包 / 记忆 / 微信管理、文件管理 |
| **运维脚本** | `botctl`（systemd 管理 / 记忆导出 / ChromaDB 容器）、`init_env.py`（.env 一键生成引导）、`build_webui.py`（前端一键构建，跨平台） |

---

## 🚀 快速开始

```bash
# 1. 生成 .env 并交互式填写必填项（管理员、白名单、LLM Key）
python scripts/init_env.py

# 2. 启动机器人（需先对接 OneBot 实现，如 NapCat，见文档 §4）
python bot.py

# 3. （可选）前端有改动时才重建 WebUI 管理后台（仓库已含 dist，可直接使用）
python scripts/build_webui.py
```

完整部署步骤（依赖安装、OneBot 对接）见 [快速开始](docs/quick-start.md)；生产环境加固（systemd 守护、日志轮转、Nginx 反向代理）见 [生产部署与运维](docs/deployment.md)。

---

## 📦 技术栈

| 类别 | 技术 |
|------|------|
| 框架 | 协议前置抽象层 + NoneBot2 绑定层（命令绑定层 `core/event_bindings.py`、`core/runtime.py` 与 OneBot 适配器 `adapters/onebot_v11/` 直接依赖 nonebot，业务逻辑经 `base/` 抽象） |
| 适配器 | `adapters/onebot_v11/`（QQ）+ `adapters/wechat/`（微信）+ `adapters/qqbot/`（QQ 官方机器人，WebSocket / Webhook） |
| LLM | OpenAI Python SDK（兼容 DeepSeek、通义千问等） |
| 记忆 | 文件记忆（JSONL + FTS5 + 实体关系表），可选 ChromaDB |
| Web | FastAPI（后端）+ React 19 + Ant Design 6（桌面端）+ antd-mobile + Capacitor 8.5 + Java 平台能力插件（Android APK 移动端），双端共享 `webui-shared/` 代码层 |
| 数据库 | SQLite（表情包元数据、FTS5 全文索引） |
| 部署 | systemd 推荐（`botctl` 封装），Docker 可自行编写 |

---

## 🐞 常见问题

| 现象 | 可能原因 | 解决方法 |
|------|----------|----------|
| 机器人不回复 | 群不在白名单、未 @ | 检查 `ALLOWED_GROUP_IDS` |
| 百度 OCR 报错 | 密钥无效、配额用尽 | 搜索日志 `baidu_error_handler` |
| 记忆无检索结果 | 未启用或数据量少 | 确认 `ENABLE_LONG_TERM_MEMORY=True` |
| WebUI 空白 | 静态文件未构建 | `python scripts/build_webui.py` 一键构建 |

---

## 📚 文档导航

完整文档体系见 [docs/README.md](docs/README.md)，快速入口：

| 读者 | 推荐文档 |
|------|----------|
| **新用户** | [快速开始](docs/quick-start.md) → [命令参考](docs/commands.md) |
| **开发者** | [架构设计](docs/architecture.md) → [二次开发指南](docs/dev-guide.md) |
| **运维** | [架构设计](docs/architecture.md) → [`config/fields/`](config/fields/) |

---

## 📄 许可证

本项目基于 [Apache License 2.0](LICENSE) 开源，版权与第三方内容说明见 [NOTICE](NOTICE)。
第三方组件、版本及其完整许可文本见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)，并随前端构建产物和 Android APK 分发。

## 🔐 安全

请勿在公开 Issue 或 PR 中披露漏洞细节、真实凭据或个人数据。漏洞请通过
[GitHub 私密漏洞报告](https://github.com/YV3507/jstart/security/advisories/new) 提交，详见 [SECURITY.md](SECURITY.md)。

## 🤝 参与贡献

欢迎提交 Issue 和 Pull Request。开发和测试说明见 [CONTRIBUTING.md](CONTRIBUTING.md)，参与项目即表示同意遵守[行为准则](CODE_OF_CONDUCT.md)。
