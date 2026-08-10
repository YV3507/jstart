# Jstart

**协议前置（Protocol-First）智能对话机器人框架**，基于大语言模型（LLM）构建，支持长期记忆、多模态感知、Agent 工具调用和多协议接入。

当前内置 **OneBot V11**（QQ）和 **WeChat**（微信）协议适配器，可接入 QQ 生态（NapCat / LLOneBot）和微信生态（iLink）；协议抽象层使得添加新平台（Telegram、Discord 等）无需修改业务代码。所有业务逻辑只依赖 `base/` 中的协议抽象，对具体通信协议零耦合。

---

## ✨ 特性速览

| 类别 | 能力 |
|------|------|
| **智能对话** | OpenAI 兼容 API（DeepSeek、通义千问、ChatGLM 等），人格化系统提示词 |
| **长期记忆** | 文件记忆（JSONL + SQLite FTS5），可选 ChromaDB；叙事摘要、实体提取、即时事实、热迁移 |
| **多模态** | 百度 OCR + 阿里云百炼/百度图像描述，看图回忆 |
| **多层安全** | 本地黑名单 → PII 检测 → 百度审核 → 注入检测 → 上下文安全扫描 |
| **Agent 工具** | Function Calling：记忆检索、联网搜索、Wiki 查询、系统时间；RTK 实时输出过滤 + 缓存预热 |
| **表情包系统** | SQLite 本地库 + 五级回退链（本地→商城→小黄豆→emoji→静默），自动收集/学习 |
| **热重载** | `/重载服务` 运行时更新绝大多数配置，事务性回滚，自动清理缓存 |
| **WebUI** | FastAPI + React 管理后台（桌面端 + Android APK 双端）：状态监控、实时日志（xterm 终端流）、配置编辑与备份、表情包/记忆/微信管理、文件管理 |

---

## 📦 技术栈

| 类别 | 技术 |
|------|------|
| 框架 | 协议前置抽象层 + NoneBot2 绑定层（命令绑定层 `core/event_bindings.py`、`core/runtime.py` 与 OneBot 适配器 `adapters/onebot_v11/` 直接依赖 nonebot，业务逻辑经 `base/` 抽象） |
| 适配器 | `adapters/onebot_v11/`（QQ）+ `adapters/wechat/`（微信）|
| LLM | OpenAI Python SDK（兼容 DeepSeek、通义千问等）|
| 记忆 | 文件记忆（JSONL + FTS5 + 实体关系表），可选 ChromaDB |
| Web | FastAPI（后端）+ React 19 + Ant Design 6（桌面端）+ antd-mobile + Capacitor（Android APK 移动端），双端共享 `webui-shared/` 代码层 |
| 数据库 | SQLite（表情包元数据、FTS5 全文索引）|
| 部署 | systemd 推荐，Docker 可自行编写 |

---

## 🐞 常见问题

| 现象 | 可能原因 | 解决方法 |
|------|----------|----------|
| 机器人不回复 | 群不在白名单、未 @ | 检查 `ALLOWED_GROUP_IDS` |
| 百度 OCR 报错 | 密钥无效、配额用尽 | 搜索日志 `baidu_error_handler` |
| 记忆无检索结果 | 未启用或数据量少 | 确认 `ENABLE_LONG_TERM_MEMORY=True` |
| WebUI 空白 | 静态文件未构建 | `cd webui-frontend && npm run build`，并将 `dist/` 复制到 `webui/static/` |

---

## 📚 文档导航

完整文档体系见 [docs/README.md](docs/README.md)，快速入口：

| 读者 | 推荐文档 |
|------|----------|
| **新用户** | [快速开始](docs/quick-start.md) → [命令参考](docs/commands.md) |
| **开发者** | [架构设计](docs/architecture.md) → [二次开发指南](docs/dev-guide.md) |
| **运维** | [架构设计](docs/architecture.md) → [`config/fields/`](config/fields/) |

