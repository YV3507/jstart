# 快速开始指南

本指南将引导你从零开始部署 Jstart，包括环境配置、OneBot 客户端对接、WebUI 构建以及守护进程配置。

---

## 前提条件

- **Python 3.10+** 环境，建议使用虚拟环境。
- **Node.js 20+** (如需本地构建前端，Vite 8 要求 Node ≥ 20.19)。
- 一个已运行的 **OneBot 实现**（如 [NapCat](https://github.com/NapNeko/NapCatQQ)、[LLOneBot](https://github.com/LLOneBot/LLOneBot)），并且已经登录你的 QQ 账号。
- （可选）**systemd** 系统（用于生产环境自动重启）。

---

## 1. 获取代码

```bash
git clone <your-repo-url> jstart
cd jstart
```

---

## 2. 安装 Python 依赖

```bash
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
```

推荐使用 **uv**（快速依赖管理）：

```bash
pip install uv
uv sync
```

或使用传统 pip：

```bash
pip install -e .
```

---

## 3. 配置环境变量

### 3.1 创建 `.env` 文件

项目根目录提供 `.env.example` 模板，复制并编辑：

```bash
cp .env.example .env
nano .env        # 或其他编辑器
```

### 3.2 必填配置项

最小可用配置至少需要你修改以下内容（请按实际信息填充）：

```ini
# ---------- 管理员 ----------
ADMIN_IDS=123456789                  # 你的QQ号

# ---------- 群/好友白名单 ----------
ALLOWED_GROUP_IDS=987654321,123456789
# ALLOWED_FRIEND_IDS=123456789      # 若需私聊响应

# ---------- LLM 服务 ----------
LLM_API_BASE=https://api.deepseek.com/v1
LLM_API_KEY=sk-xxxxxxxxxxxxxxxxxxxxxxxx
LLM_MODEL=deepseek-v4-flash           # 与 config/fields/llm.py 默认值一致

# ---------- 长期记忆（文件方案无需部署额外服务如 ChromaDB，但仍需配置嵌入模型密钥）----------
ENABLE_LONG_TERM_MEMORY=true

# ---------- 百度 OCR（可选，但推荐）----------
BAIDU_OCR_API_KEY=your_ocr_api_key
BAIDU_OCR_SECRET_KEY=your_ocr_secret_key

# ---------- 图像描述（可选）----------
IMAGE_CAPTION_PROVIDER=baidu
BAIDU_IMAGE_CAPTION_API_KEY=xxx
BAIDU_IMAGE_CAPTION_SECRET_KEY=xxx
```

> 完整配置说明请参阅 [config/fields/](../config/fields/) 中的注释，或通过 WebUI 的"系统配置"页面在线修改（大部分支持热重载）。

---

## 4. 对接 OneBot 客户端

机器人通过 **WebSocket 反向连接** 或 **HTTP 正向连接** 与 OneBot 实现通信。下面的配置以 **NapCat** 为例，其他实现（如 LLOneBot）类似。

### 4.1 配置 OneBot 实现（以 NapCat 为例）

在 NapCat 的 `config.yaml` 或 WebUI 中设置：

```yaml
ws_reverse:
  - enable: true
    post_type: [ message, notice, request ]
    url: ws://127.0.0.1:8080/onebot/v11/ws
    reconnect_interval: 3000
```

> 如果你的 bot 和 NapCat 不在同一台机器，请将 `127.0.0.1` 替换为 bot 所在服务器的内网 IP，并确保防火墙放行相应端口。

### 4.2 确认 bot 监听地址和端口

项目默认监听 `0.0.0.0:8080`，与 NapCat 的反向连接路径 `/onebot/v11/ws` 自动匹配。如果你的环境端口冲突，可在 `.env` 中修改 `HOST` 和 `PORT`（此类修改需重启生效）。

---

## 5. 启动机器人

```bash
python bot.py
```

首次启动会初始化数据库（表情包库、记忆索引），稍等片刻。当你看到类似日志时，表示连接成功：

```
MM-DD HH:mm:ss [SUCCESS] jstart | 机器人 123****789 已连接
```

如果出现错误，请检查 `.env` 中的密钥是否正确，以及 OneBot 实现（如 NapCat）是否正常运行并可访问 bot 的端口。

---

## 6. 构建 WebUI 前端（可选）

如果你希望使用完整的图形化管理界面，需要先构建前端静态文件。

```bash
# 进入前端源码目录
cd webui-frontend

# 安装依赖
npm install

# 构建（输出到 webui-frontend/dist/）
npm run build

# 将构建产物复制到后端托管的静态目录
cp -r dist/* ../webui/static/
```

构建完成后重启 bot，访问 `http://<服务器IP>:8080/webui` 即可看到登录页。使用 **管理员QQ号** 和（如果设置了）**WebUI 密码** 登录。

> 开发调试时也可 `npm run dev` 启动前端开发服务器（默认 `http://localhost:3000`），它会代理 `/api` 到后端。注意 `vite.config.ts` 中 proxy target 当前硬编码为远程后端地址，本地调试需按实际后端修改。

---

## 7. 配置 systemd 服务（生产环境推荐）

为防止进程意外退出，建议使用 systemd 守护。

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

请根据你的实际路径替换 `User`、`Group`、`WorkingDirectory`、`ExecStart` 中的 Python 解释器路径。

加载并启动：

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now jstart
```

可通过 `sudo systemctl status jstart` 查看运行状态，`journalctl -u jstart -f` 跟踪日志。

> 若使用微信桥接，需在 `.env` 中设置 `WECHAT_ENABLE=true`（微信桥接已整合为进程内适配器 `adapters/wechat/`）。
> 若使用 ChromaDB 后端，需设置 `MEMORY_BACKEND=chromadb` 并参考 `bot.py` 末尾注释部署 `jstart-chromadb.service`。
> 详见下方 [§8](#8-运维文件速查)。

---

## 8. 运维文件速查

以下列出生产环境部署涉及的**全部系统文件**，所有模板均可从项目源文件中找到。

### 8.1 systemd 服务单元

| 文件 | 作用 | 模板来源 |
|------|------|----------|
| `/etc/systemd/system/jstart.service` | 主机器人进程守护，崩溃自动重启 | `bot.py` 末尾注释 |

### 8.2 日志轮转（每日重启）

配置 `/etc/logrotate.d/jstart` 实现 **每日日志轮转**，并在轮转后自动重启服务（通过 `postrotate` 触发）：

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

**效果**：服务每天随日志轮转自动重启一次，释放内存碎片，同时脱敏轮转后的旧日志。

### 8.3 快速操作脚本

项目根目录下的 [`botctl`](botctl) 脚本封装了常用操作：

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

> 默认使用文件记忆方案（JSONL + SQLite FTS5），无需独立容器服务。
> 如需切换回 ChromaDB 后端，设置 `MEMORY_BACKEND=chromadb` 并部署 ChromaDB 容器，
> 参考 `bot.py` 末尾注释中的 `jstart-chromadb.service` 模板。
> `chroma-*` 命令仅在 `MEMORY_BACKEND=chromadb` 时使用，需手动管理容器。

### 8.4 数据目录结构

使用默认文件记忆方案时，`data/` 目录的结构详见[架构设计 - 长期记忆系统](architecture.md#41-长期记忆门面模式-双后端)。使用 ChromaDB 后端时，持久化目录为 `data/long_term_memory/`，与文件方案互斥。

### 8.5 Nginx 反向代理（前端）

若通过 Nginx 托管前端静态文件并代理 API 请求：

| 文件 | 作用 |
|------|------|
| `/etc/nginx/sites-available/jstart-webui` | Nginx 站点配置（静态文件 + API 代理 + SPA fallback） |
| `/etc/nginx/sites-enabled/jstart-webui` | 指向 `sites-available/jstart-webui` 的软链接 |

> 配置模板暂未随仓库提供（`webui-frontend/` 与 `docs/` 中均无 Nginx 站点配置），需按上表自行编写：静态托管 `webui-frontend/dist/` 构建产物 + `/webui/api` 反向代理到后端 + SPA fallback 到 `index.html`。

启用：

```bash
sudo ln -s /etc/nginx/sites-available/jstart-webui /etc/nginx/sites-enabled/jstart-webui
sudo nginx -t && sudo systemctl reload nginx
```

> 前端构建产物需放入 `webui-frontend/dist/`，执行 `cd webui-frontend && npm run build` 即可生成。

---

## 9. 验证

在 **白名单群** 中发送 `@机器人 测试`，若机器人回复消息，说明核心功能正常。

尝试 `/测试` 命令（需是管理员），应返回“测试成功”。

---

## 10. 常见问题

### 1. 机器人不回复
- 确认群号是否在 `ALLOWED_GROUP_IDS` 中。
- 确认是否 **@了机器人** 或消息包含触发关键词（`KEYWORD_LIST`）。
- 查看日志：设置 `LOG_LEVEL=DEBUG`，观察 `check_permission` 相关输出。

### 2. 百度 OCR 返回错误
- `error_code=17/18/19`：QPS 超限，稍后重试或升级百度配额。
- `error_code=6`：无接口权限，请在百度控制台开通对应服务。
- `error_code=216202`：图片过大（base64 超过 4M），请压缩图片。

### 3. WebUI 无法登录
- 确保登录的 QQ 号在 `ADMIN_IDS` 列表中。
- 如果设置了 `WEBUI_PASSWORD`，必须输入正确的密码。

### 4. 长期记忆没有效果
- 确认 `ENABLE_LONG_TERM_MEMORY=true` 且 `DASHSCOPE_API_KEY` 有效。
- 初次使用需积累一定量的对话，之后提问相关历史才会被检索。

### 5. 修改配置后未生效
- 使用 `/重载服务` 进行热重载。如果修改了 `HOST`、`PORT`、`LOG_LEVEL` 等底层字段，则需要**重启进程**。热重载后会有提示哪些字段需要重启。

---



---

## 11. 微信适配器配置

Jstart 内置 `adapters/wechat/` 适配器（基于 iLink SDK），可将微信消息接入与 QQ 相同的处理管线。

### 11.1 架构

```
微信用户 → iLink SDK → WeChatBotAdapter (BotProtocol) → base.events.MessageEvent → MessageContext 处理管线
```

微信适配器与 OneBot V11 适配器平级，共享 `base/` 中定义的协议抽象。

### 11.2 启用

在 `.env` 中设置：

```ini
WECHAT_ENABLE=true
WECHAT_FAKE_QQ_BASE=800000000
WECHAT_ALLOW_USERS=user_abc123,user_def456
```

**注意**：映射后的伪 QQ 号需加入 `ALLOWED_FRIEND_IDS` 才能被机器人响应。伪 QQ 号由 `wechat_fake_qq_base + MD5(wx_user_id)[:8] % 100000`（MD5 十六进制摘要前 8 位）计算得出，确定性映射。

### 11.3 完整配置项

完整配置项（`WECHAT_ENABLE`、`WECHAT_ALLOW_USERS`、`WECHAT_RATE_LIMIT`、`WECHAT_FAKE_QQ_BASE`、`WECHAT_DEGRADE_MODE`、`WECHAT_HEARTBEAT_*` 等）的默认值与说明详见 [`config/fields/wechat.py`](../config/fields/wechat.py) 中的常量及其注释。

### 11.4 降级模式

微信仅支持纯文本消息，发送链路（`adapters/wechat/bot.py` → `onebot_message_to_text()` + `degrade_reply()`）将非文本消息段降级为文字描述，并按 `WECHAT_DEGRADE_MODE` 分支：

| 模式 | 行为 |
|------|------|
| `normal`（默认） | 保留 `[表情:标签]` 标记，非文本段替换为文字描述（发送时查询 memes.db 解析图片表情标签） |
| `text_only` | 所有非文本段统一替换为 `[图片]`、`[语音]`、`[表情]` 等通用文字标记（跳过表情标签解析） |

---

## 12. 故障排查

### 常见症状速查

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
| **WebUI 无法访问** | WebUI 未启用 | 设置 `WEBUI_ENABLED=true` 并重启 |
| | 静态文件未构建 | 执行 `cd webui-frontend && npm run build` 并将 `dist/` 复制到 `webui/static/` |
| **热重载后行为异常** | 需重启字段未重启 | 修改 `HOST`/`PORT`/`LOG_LEVEL` 等需重启 |
| **微信桥接不工作** | `WECHAT_ENABLE=false` | 设置 `WECHAT_ENABLE=true` 并重启 |

> 完整故障排查（日志关键词定位、硬件建议、容量规划）见 [docs/](README.md) 中相关模块文档。

---

现在你的机器人已经可以稳定工作了。更多高级设置请参考 `config/fields/`、[架构设计](architecture.md) 或使用 WebUI 在线调整。
