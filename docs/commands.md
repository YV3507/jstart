# 命令参考手册

所有命令必须使用配置中定义的命令前缀（默认 `#`，例如 `#重载服务`）。命令前缀由 `config.command_start` 定义。以下表格中的示例前缀统一写作 `/`，仅为展示。

所有命令的定义和注册详见 [`core/event_bindings.py`](../core/event_bindings.py)（dispatcher 注册），权限工具定义见 [`utils/infra/decorators.py`](../utils/infra/decorators.py)，帮助文本在 [`commands/__init__.py`](../commands/__init__.py) 的 `COMMAND_HELP` 常量中。

---

## 一、管理员命令

需要用户 ID 在 `ADMIN_IDS` 中。Handler 实现见 [`commands/meme_admin.py`](../commands/meme_admin.py)（表情包管理）、[`commands/others_admin.py`](../commands/others_admin.py)（系统管理）、[`commands/napcat_admin.py`](../commands/napcat_admin.py)（NapCat 私有 API 命令）。

> **NapCat 命令的协议特殊性**：`/贴表情`、`/签到`、`/在线状态` 依赖 NapCat 私有 API（非标准 OneBot V11 协议）。在标准 OneBot 实现或微信桥接下会返回友好提示而非静默失败。详见 [`commands/napcat_admin.py`](../commands/napcat_admin.py) 源码中的 `is_api_error()` 降级逻辑。

| 命令 | 说明 |
|------|------|
| `/查看标签 [ID]` | 查看/随机显示表情包及其标签 |
| `/修改标签 [ID] [标签列表]` | 覆盖更新表情包标签 |
| `/添加表情包 [标签列表]` | 需同时发送图片，添加为表情包 |
| `/列出表情 [页码]` | 分页显示表情包 |
| `/删除表情 [ID]` | 删除图片及数据库记录 |
| `/重载服务` | 热重载配置与服务（蓝绿原子切换） |
| `/重启` | 完全退出进程（需守护进程拉起） |
| `/测试` | 返回"测试成功"，验证机器人响应 |
| `/发 [内容]` | 管理员发送任意文本或表情包 |
| `/贴表情 [消息ID] [表情ID]` | 对指定消息发表情回应（NapCat 私有 API） |
| `/签到 [群号]` | 模拟群签到（NapCat 私有 API） |
| `/在线状态 [状态值]` | 设置机器人在线状态（NapCat 私有 API） |

### 热重载说明

`/重载服务` 按蓝绿原子模式执行，事务性保障详见[架构设计 - 配置管理与热重载](architecture.md#24-配置管理与热重载)。

**不会重载**：命令模块、事件处理器（需重启进程）。

> **迁移中（[ADR-0019](archive/adr/0019-context-paradigm-and-plugin-tree.md)）**：热重载将从「整树蓝绿替换」
> 演进为「**单组件重载 + 模块级 HMR**」——改一个组件的配置只重启该组件，改其源码只重导入该组件，
> 且失败时**旧版本继续服务**（整体回滚）。命令入口与语义保持不变。

---

## 二、普通用户命令

需要在允许的群或私聊范围内。Handler 实现见 [`commands/meme_user.py`](../commands/meme_user.py)。

| 命令 | 说明 |
|------|------|
| `/发 [标签]` | 随机/指定标签发送表情包；支持 `[表情:标签]` 多标签交替 |
| `/戳 [QQ号] [@某人] ...` | 戳一戳指定用户，支持多人、自动去重；无目标时戳自己 |

---

## 三、权限机制

权限检查使用纯函数，在 handler 函数内部调用：

| 函数 | 适用范围 | 说明 |
|------|----------|------|
| `check_admin(user_id, send_func=None) → bool` | 管理员命令 | 检查 `user_id` 是否在 `admin_ids` 中 |
| `check_whitelist(user_id, group_id, is_group, send_func=None) → bool` | 用户命令 | 群聊检查群白名单，私聊检查好友名单模式 |

**私聊名单模式**由 `private_chat_list_mode` 配置项决定：

| 模式 | 行为 |
|------|------|
| `whitelist` | 仅 `allowed_friend_ids` 中的用户可用 |
| `blacklist` | 禁止 `allowed_friend_ids` 中的用户，其他用户可用 |

---

## 四、内联表情语法

`/发` 命令支持内联 `[表情:标签]` 语法实现文本-表情交替发送。标签解析使用五级回退链（详见[架构设计 - 表情包系统](architecture.md#42-表情包-sqlite)）。

---

## 五、命令帮助

帮助文本集中维护在 [`commands/__init__.py`](../commands/__init__.py) 的 `COMMAND_HELP` 常量中，当前未接入任何命令入口（发送"帮助/help"暂无响应），后续可经命令或 WebUI 展示。
