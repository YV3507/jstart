# 生产部署与运维

针对生产环境的加固与日常运维：systemd 守护、日志轮转与脱敏、快速操作脚本、Nginx 反向代理、可选 ChromaDB 后端、硬件建议与故障排查。

> 快速跑通核心功能见 [快速开始](quick-start.md)。本章内容均为**可选加固**，本地体验或功能验证可不配置。

---

## 1. systemd 服务守护（崩溃自动重启）

创建服务文件 `/etc/systemd/system/jstart.service`：

```ini
[Unit]
Description=Jstart QQ Bot (NoneBot2 + OneBot V11)
After=network.target
Wants=docker.service

[Service]
User=ecs-user
Group=ecs-user
WorkingDirectory=/home/ecs-user/jstart
Environment="PATH=/home/ecs-user/jstart/venv/bin:$PATH"
ExecStartPre=/bin/mkdir -p /home/ecs-user/jstart/logs
ExecStart=/home/ecs-user/jstart/venv/bin/python bot.py
Restart=always
RestartSec=5
StandardError=append:/home/ecs-user/jstart/logs/console.error.log

[Install]
WantedBy=multi-user.target
```

> 模板与 `bot.py` 末尾注释中的 jstart.service 备份完全一致（含 `Wants=docker.service`、仅追加 `StandardError`）。
> 请按实际路径替换 `User`、`Group`、`WorkingDirectory`、`ExecStart` 中的 Python 解释器路径。

加载并启动：

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now jstart
```

查看运行状态：`sudo systemctl status jstart`；跟踪日志：`journalctl -u jstart -f`。

## 2. 日志轮转（每日重启 + 脱敏）

配置 `/etc/logrotate.d/jstart` 实现**每日日志轮转**，并在轮转后自动重启服务（释放内存碎片）、脱敏旧日志：

```bash
# 日志轮转模板见 scripts/mask_log.py 末尾注释
sudo cp /home/ecs-user/jstart/scripts/mask_log.py /usr/local/bin/jstart-mask-log
```

```
/etc/logrotate.d/jstart 关键行为：
  daily + rotate 7         → 每天轮转，保留 7 天
  postrotate               → 轮转后调用 mask_log.py 脱敏旧日志
                           → 然后 systemctl restart jstart.service
```

## 3. 快速操作脚本 botctl

项目根目录下的 [`botctl`](../botctl) 脚本封装了常用操作：

```bash
./botctl start              # 启动机器人
./botctl stop               # 停止机器人
./botctl restart            # 重启机器人
./botctl status             # 查看运行状态
./botctl logs               # 实时日志
./botctl errlogs            # 实时错误日志
./botctl export-memory [输出文件]  # 导出文件后端长期记忆（内部调用 scripts/export_file_memory.py）
./botctl chroma-start|stop|restart|status|logs   # ChromaDB 容器管理（可选后端）
```

脚本内部的 `SERVICE_NAME` 等变量指向对应的 systemd 单元名和日志路径，修改端口或目录时同步修改脚本顶部变量即可。

## 4. 数据目录结构

使用默认文件记忆方案（JSONL + SQLite FTS5）时，`data/` 目录的结构详见[架构设计 - 长期记忆系统](architecture.md#41-长期记忆门面模式--双后端)。使用 ChromaDB 后端时，持久化目录为 `data/long_term_memory/`，与文件方案互斥。

## 5. Nginx 反向代理（前端）

若通过 Nginx 托管前端静态文件并代理 API 请求：

| 文件 | 作用 |
|------|------|
| `/etc/nginx/sites-available/jstart-webui` | Nginx 站点配置（静态文件 + API 代理 + SPA fallback） |
| `/etc/nginx/sites-enabled/jstart-webui` | 指向 `sites-available/jstart-webui` 的软链接 |

> 配置模板暂未随仓库提供，需按上述表格自行编写：静态托管 `webui-frontend/dist/` 构建产物 + `/webui/api` 反向代理到后端 + SPA fallback 到 `index.html`。

启用：

```bash
sudo ln -s /etc/nginx/sites-available/jstart-webui /etc/nginx/sites-enabled/jstart-webui
sudo nginx -t && sudo systemctl reload nginx
```

> 前端构建产物：仓库已包含 `webui-frontend/dist/`，部署时 nginx 直接托管，无需构建；仅修改前端源码后需重建 —— `cd webui-frontend && npm run build`（或使用 [快速开始 §6](quick-start.md) 的一键脚本）。

## 6. 可选：ChromaDB 向量记忆后端

默认文件记忆方案无需独立容器服务。如需切换为向量检索：

1. 在 `.env` 中设置 `MEMORY_BACKEND=chromadb`，并配置 `DASHSCOPE_API_KEY`（用于生成嵌入向量）。
2. 部署 ChromaDB 容器，模板见 `bot.py` 末尾注释的 `jstart-chromadb.service`（docker compose up -d）。
3. 使用 `botctl chroma-start` 管理容器。

> **查看 ChromaDB 日志**：`botctl chroma-logs` 读取 `logs/chromadb.log`，但默认 `jstart-chromadb.service` 使用 `docker compose up -d` 运行，不会向该文件输出——此时请用 `journalctl -u jstart-chromadb.service -f`（systemd 捕获）或 `docker compose logs -f`（在 compose 目录下）。

## 7. 硬件建议

| 预设 | 最低配置 | 说明 |
|---|---|---|
| `minimal` | 1C1G | 仅核心对话，关闭所有可选功能 |
| `balanced` | 1C2G | 适当阉割高级特性（联网搜索/图像描述/知识库/重排序） |
| `full`（默认） | 2C2G+ | 满配置运行；bot 进程自身常驻约 170 MB（未开 ChromaDB） |

> 启动时若使用 `full` 预设而物理内存明显不足，日志会给出切换建议（如 `balanced`）。

## 8. 故障排查速查表

| 症状 | 可能原因 | 修复步骤 |
|------|---------|---------|
| **机器人完全不回复** | 群号不在白名单 | 将群号加入 `ALLOWED_GROUP_IDS` |
| | 未 @ 且不含关键词 | 确认 `KEYWORD_LIST` 包含触发词 |
| | OneBot 连接断开 | 检查 NapCat/LLOneBot 状态 |
| **回复"AI服务不可用"** | LLM API Key 无效 | 检查 `.env` 中的 `LLM_API_KEY` |
| | LLM API 超时 | 增加 `LLM_TIMEOUT` |
| **OCR 不工作** | API Key 未配置 | 填写 `.env` 中百度 OCR 密钥 |
| | QPS 超限 | 降低 `OCR_CONCURRENCY` |
| **记忆检索无结果** | 长期记忆关闭 | 启用 `ENABLE_LONG_TERM_MEMORY` |
| **WebUI 无法访问** | `webui-frontend/dist/` 缺失或未重建 | 仓库已带构建产物；若缺失或前端有改动，执行 `python scripts/build_webui.py` 一键构建 |
| | `.env` 中显式设置了 `WEBUI_ENABLED=false` | 移除或改为 `true` 后重启 |
| **热重载后行为异常** | 需重启字段未重启 | 修改 `HOST`/`PORT`/`LOG_LEVEL` 等需重启 |
| **微信桥接不工作** | `WECHAT_ENABLE=false` | 设置 `WECHAT_ENABLE=true` 并重启 |

> 完整故障排查（日志关键词定位等）见 [dev-guide.md](dev-guide.md) 中相关模块文档。
