# 命令参考手册

所有命令必须使用配置中定义的命令前缀（默认 `#`，例如 `#重载服务`）。命令前缀由 `config.command_start` 定义。

所有命令的定义和注册详见 [`core/event_bindings.py`](file:///d:/jstart/core/event_bindings.py)（dispatcher 注册），权限工具定义见 [`utils/infra/decorators.py`](file:///d:/jstart/utils/infra/decorators.py)，帮助文本在 [`commands/__init__.py`](file:///d:/jstart/commands/__init__.py) 的 `COMMAND_HELP` 常量中。

---

## 一、管理员命令

需要用户 ID 在 `ADMIN_IDS` 中。Handler 实现见 [`commands/meme_admin.py`](file:///d:/jstart/commands/meme_admin.py)（表情包管理）、[`commands/others_admin.py`](file:///d:/jstart/commands/others_admin.py)（系统管理）。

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

### 热重载说明

`/重载服务` 按蓝绿原子模式执行，事务性保障详见[架构设计 - 配置管理与热重载](architecture.md#24-配置管理与热重载)。

**不会重载**：命令模块、事件处理器（需重启进程）。

---

## 二、普通用户命令

需要在允许的群或私聊范围内。Handler 实现见 [`commands/meme_user.py`](file:///d:/jstart/commands/meme_user.py)。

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

`/发` 命令支持内联 `[表情:标签]` 语法实现文本-表情交替发送。标签解析使用五级回退链（详见[架构设计 - 表情包系统](architecture.md#41-表情包系统)）。

---

## 五、命令帮助

在聊天中发送任意命令（或使用命令帮助）可查看帮助文本。
