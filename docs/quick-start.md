# 快速开始指南

从零部署并运行 Jstart，**核心只需 5 步**。生产环境加固（systemd 守护、日志轮转、Nginx 反向代理等）见 [生产部署与运维](deployment.md)，此处不混入。

> **配置理念**：Jstart 的配置项通过 **WebUI（桌面端 / 移动端）** 在线修改，大部分保存即热重载生效。
> 非二次开发用户**无需编辑 `.env`，也无需知道配置项在哪个代码文件**。
> 每个配置项的默认值与详细注释位于 [`config/fields/`](../config/fields/)（代码即文档），面向二次开发者。

---

## 前提条件

- **Python 3.11.5+** 环境，建议使用虚拟环境。
- 一个已运行并登录 QQ 账号的 **OneBot 实现**（如 [NapCat](https://github.com/NapNeko/NapCatQQ)、[LLOneBot](https://github.com/LLOneBot/LLOneBot)）。
- （可选）**Node.js 20+**：仅在需要本地构建 WebUI 前端时使用（Vite 8 要求 Node ≥ 20.19），已有预构建产物时无需 Node。

---

## 1. 获取代码

```bash
git clone <your-repo-url> jstart
cd jstart
```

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

## 3. 初始化配置（只需 3 项必填）

一键生成 `.env` 并引导填写——自动从模板复制、逐项询问必填项，并按你的服务器场景引导选择**配置预设**：

```bash
python scripts/init_env.py
```

必填项仅 3 项，其余所有配置项都有合理默认值，开箱即可用：

| 配置项 | 说明 |
|---|---|
| `ADMIN_IDS` | 管理员平台 ID（可直接填 QQ 号，或命名空间 ID 如 `qqbot:u:<openid>`、`wechat:u:<wxid>`） |
| `ALLOWED_GROUP_IDS` | 允许机器人响应的群号（也支持命名空间群 ID，如 `qqbot:g:<group_openid>`；私聊响应则填 `ALLOWED_FRIEND_IDS`） |
| `LLM_API_KEY` | LLM API Key |

### 配置预设（init_env 引导，也可手动设置）

预设是"字段默认值之上的默认值层"，一键切换整体功能开合，适配不同服务器配置：

| 预设 | 定位 | 适合 |
|---|---|---|
| `minimal` | 仅核心对话，关闭所有可选功能 | 功能验证 / 最低配 |
| `balanced` | 保留审核/记忆/Agent/WebUI，关闭联网搜索/图像描述/知识库/重排序 | 1C2G 或追求更省 |
| `full`（默认） | 满配置运行全部高级特性 | 2C2G+，生产验证配置 |

配置优先级：**系统环境变量 > `.env` > WebUI 保存的 settings.json > 预设 > 字段默认值**。
切换预设后需重启生效；任一字段仍可被 `.env` 或 WebUI 单独覆盖。

> 启动时若使用 `full` 预设而物理内存偏低，日志会提示切换更省档位（如 `balanced`）。
> 也可 `python scripts/init_env.py --preset balanced` 跳过交互直接指定预设。

## 4. 对接 OneBot 客户端

机器人通过 **WebSocket 反向连接** 与 OneBot 实现通信。以 **NapCat** 为例（LLOneBot 类似），在 NapCat 的 `config.yaml` 或 WebUI 中设置：

```yaml
ws_reverse:
  - enable: true
    post_type: [ message, notice, request ]
    url: ws://127.0.0.1:8080/onebot/v11/ws
    reconnect_interval: 3000
```

> 项目默认监听 `0.0.0.0:8080`，与 NapCat 的反向连接路径 `/onebot/v11/ws` 自动匹配。
> bot 与 NapCat 不在同一台机器时，将 `127.0.0.1` 替换为 bot 所在机器的内网 IP，并确保防火墙放行端口；
> 端口冲突可在 `.env` 中修改 `HOST`/`PORT`（需重启生效）。

## 5. 启动机器人

```bash
python bot.py
```

首次启动会初始化数据库（表情包库、记忆索引），稍等片刻。看到如下日志表示连接成功：

```
MM-DD HH:mm:ss [SUCCESS] jstart | 机器人 123****789 已连接
```

在白名单群 **@机器人 发送"测试"**，机器人回复即核心功能正常；管理员可发送 `#测试` 验证（命令前缀默认为 `#`，由 `COMMAND_START` 配置）。

---

## 6. WebUI 管理后台（主要配置入口）

仓库已包含构建产物 `webui-frontend/dist/`，通常无需构建；仅当修改前端源码后才需重建（脚本自动检查 Node 版本、安装依赖、构建并复制产物，跨平台）：

```bash
python scripts/build_webui.py
```

重启 bot 后访问 `http://<服务器IP>:8080/webui`，使用 `.env` 中 `WEBUI_USERNAME` / `WEBUI_PASSWORD` 配置的 **WebUI 账号与密码** 登录（与 QQ / 微信账号无关）。

登录后即可在 WebUI 中完成**绝大多数配置**：

- **系统配置**：按业务分组在线修改全部可写字段，保存后**热重载即时生效**；需重启的字段会明确提示。
- **API Keys**：单独管理各类密钥（写入后脱敏展示）。
- **来源选择器**：管理员 / 群 / 好友 / 黑名单等 ID 列表字段支持「从最近消息添加」——按 bot 实际收到的来源（含昵称/别名、最近时间、已配置状态）多选写入，无需手工查 ID。
- 状态监控、实时日志、表情包 / 记忆 / 微信管理、文件管理。

> 启动级字段（`HOST`、`PORT`、`LOG_LEVEL`、`WECHAT_ENABLE`、`WEBUI_ENABLED` 等）需在 `.env` 中修改并重启，WebUI 配置页中这类字段会标注"需重启"。
> 开发调试时可 `npm run dev` 启动前端开发服务器（默认 `http://localhost:3000`，代理 `/api` 到后端；`vite.config.ts` 中 proxy target 当前硬编码为远程后端地址，本地调试需按实际后端修改）。

---

## 7. 常见问题

### 机器人不回复
- 确认群号在 `ALLOWED_GROUP_IDS` 中；确认 **@了机器人** 或消息包含触发关键词（`KEYWORD_LIST`）。
- 设置 `LOG_LEVEL=DEBUG`（需重启），观察 `check_permission` 相关输出。

### 百度 OCR 返回错误
- `error_code=17/18/19`：QPS 超限，稍后重试或升级配额；`error_code=6`：未开通接口权限；`error_code=216202`：图片过大。

### WebUI 无法登录
- WebUI 登录凭据由 `WEBUI_USERNAME` / `WEBUI_PASSWORD` 决定，与平台账号（QQ / 微信）完全解耦；两者未配置时登录接口返回 503。

### 修改配置后未生效
- 大部分字段在 WebUI 保存或 `#重载服务` 后即热重载；`HOST`、`PORT`、`LOG_LEVEL` 及 `CONFIG_PRESET` 需**重启进程**。

---

## 8. 生产环境部署

systemd 守护、日志轮转与脱敏、`botctl` 快速操作、Nginx 反向代理、可选 ChromaDB 后端、硬件建议与故障排查速查表，见 **[生产部署与运维](deployment.md)**。

---

## 9. 下一步

| 你想做什么 | 去哪 |
|---|---|
| 配置项完整说明（二次开发者） | [`config/fields/`](../config/fields/)（代码即文档） |
| 命令参考 | [commands.md](commands.md) |
| 架构设计 / 二次开发 | [architecture.md](architecture.md) / [dev-guide.md](dev-guide.md) |
| 文档总览 | [docs/README.md](README.md) |

---

## 10. 微信适配器配置（可选）

Jstart 内置 `adapters/wechat/` 适配器（基于 iLink SDK），可将微信消息接入与 QQ 相同的处理管线。

### 10.1 架构

```
微信用户 → iLink SDK → WeChatBotAdapter (BotProtocol) → base.events.MessageEvent → MessageContext 处理管线
```

微信适配器与 OneBot V11 适配器平级，共享 `base/` 中定义的协议抽象。

### 10.2 启用

在 `.env` 中设置：

```ini
WECHAT_ENABLE=true
WECHAT_FAKE_QQ_BASE=800000000
```

**注意**：微信用户 ID 为命名空间字符串 `wechat:u:<wx_user_id>`，白名单/黑名单统一由 `ALLOWED_FRIEND_IDS` / `BLACKLIST_USER_IDS`（access 配置）控制（填原始 `wx_user_id` 或该命名空间 ID 都会归一化比较）。`WECHAT_FAKE_QQ_BASE` 与伪 QQ 号仅为旧数据展示/诊断兼容保留，不再参与身份判定。

### 10.3 完整配置项

完整配置项（`WECHAT_ENABLE`、`WECHAT_RATE_LIMIT`、`WECHAT_FAKE_QQ_BASE`、`WECHAT_DEGRADE_MODE`、`WECHAT_HEARTBEAT_*` 等）的默认值与说明详见 [`config/fields/wechat.py`](../config/fields/wechat.py) 中的常量及其注释。

### 10.4 降级模式

微信仅支持纯文本消息，发送链路（`adapters/wechat/bot.py` → `onebot_message_to_text()` + `degrade_reply()`）将非文本消息段降级为文字描述，并按 `WECHAT_DEGRADE_MODE` 分支：

| 模式 | 行为 |
|------|------|
| `normal`（默认） | 保留 `[表情:标签]` 标记，非文本段替换为文字描述（发送时查询 memes.db 解析图片表情标签） |
| `text_only` | 所有非文本段统一替换为 `[图片]`、`[语音]`、`[表情]` 等通用文字标记（跳过表情标签解析） |

---

## 11. 官方 QQ Bot 接入（可选）

除 OneBot 外，也可直连 QQ 官方开放平台机器人（WebSocket 或 Webhook 两种接收方式）。在 `.env` 或 WebUI 中设置：

```ini
PROTOCOL_ADAPTER=qqbot
QQBOT_ENABLE=true
QQBOT_APP_ID=<机器人 AppID>
QQBOT_APP_SECRET=<机器人 AppSecret>
QQBOT_RECEIVE_MODE=websocket   # 或 webhook（需在开放平台配置回调地址）
```

- 凭证仅在服务端使用（`.env` 不入库）；建议把 `QQBOT_ENABLE` 放进 `config/settings.json`（WebUI 可改），只把 `QQBOT_APP_ID/APP_SECRET` 放 `.env`。
- 身份为 `qqbot:u:<user_openid>` / `qqbot:g:<group_openid>`；白名单需填对应命名空间 ID，可用 WebUI「从最近消息添加」或先私聊机器人后从来源列表选择。
- 群消息默认只在 @ 机器人时推送；要用关键词触发，需群主在群设置里把「机器人可获取的群聊消息范围」改为「获取群内全部消息」（全量模式）。
- 平台无戳一戳 / 表情回应 / 签到 / 在线状态能力，这 4 条命令会被自动阻断并回复提示；被动回复受同 `msg_id` 5 分钟 / 5 次限制。
