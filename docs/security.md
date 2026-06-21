# 安全体系

Jstart 采用多层安全防护过滤用户消息，保护系统免受恶意输入和滥用。

---

## 一、安全架构总览

```
用户消息
  │
  ├─ 1️⃣ 本地黑名单过滤 (content_blacklist)
  ├─ 2️⃣ PII 检测 (正则脱敏/拦截)
  ├─ 3️⃣ 百度文本审核 (云端)
  ├─ 4️⃣ 注入检测 (adaptive_router 输出 is_injection=True)
  ├─ 5️⃣ 上下文安全扫描 (定期分析多轮对话)
  └─ 6️⃣ 自动黑名单 (累计触发阈值后自动拉黑)
```

---

## 二、各层详解

### 2.1 本地黑名单过滤

- 基于关键词列表 `content_blacklist` 进行本地匹配
- 命中时直接替换或拦截，不触发 API 调用
- 低延迟，适用于常见敏感词

### 2.2 PII 检测

内置正则模式匹配以下敏感信息：

| 类型 | 示例 | 可配置动作 |
|------|------|-----------|
| 邮箱 | `user@example.com` | 脱敏 / 模糊化 / 拦截 |
| 手机号 | `13800138000` | 脱敏 / 模糊化 / 拦截 |
| 身份证 | `110101199001011234` | 脱敏 / 模糊化 / 拦截 |
| API Key | `sk-xxxxxxxx` | 拦截 |

### 2.3 百度文本审核（云端）

- 支持**输入审核**和**输出审核**双向
- 使用百度内容审核 API，检测政治敏感、色情、暴力等
- 熔断时**放行**（返回通过），不影响对话
- Token 获取失败也放行

### 2.4 注入检测

- 将用户消息交给轻量 LLM（通过 adaptive_router）判断
- 检测是否包含恶意指令（如忽略系统提示、角色扮演越狱、提示词泄露等）
- 输出 `is_injection=True` 时拦截并发送警告消息（可选）

### 2.5 上下文安全扫描

- 定义在 `pipeline/security.py`
- 每隔 N 轮将历史用户消息汇总后调用 LLM
- 检测渐进式诱导攻击（多轮逐步突破安全边界）
- 可配置动作：
  | 动作 | 行为 |
  |------|------|
  | `reset` | 清空相关上下文历史 |
  | `block` | 拦截当前轮次回复 |
  | `warn` | 仅记录告警日志，不干预对话 |

### 2.6 自动黑名单

- 定义在 `utils/text/auto_blacklist.py`
- 当用户触发**注入检测**或**上下文安全扫描**时累计计数，写入 `data/user_trigger_counts.json` 持久化
- 同一用户累计触发次数 >= `auto_blacklist_threshold` 时，自动将该用户加入 `blacklist_user_ids` 并通过热重载即时生效
- 可配置通知消息，留空则静默添加
- 加入黑名单后自动清零该用户的触发计数，防止重复追加

**数据流**：
```
注入检测命中 / 上下文扫描危险
          │
          ▼
increment_user_trigger(user_id)
          │
          ▼
check_and_blacklist(user_id)
          │
          ├─ 累计 < threshold → 静默放行
          │
          └─ 累计 >= threshold
               ├─ 写入 settings.json (blacklist_user_ids)
               ├─ 热重载配置 (即时生效)
               ├─ 清零该用户计数
               └─ 返回 notify_message
                    ├─ 非空 → 发送通知消息后关闭
                    └─ 空   → 静默关闭
```

---

## 三、配置项

安全相关配置分布在多个 ConfigView 中：

| 参数 | 所属 ConfigView | 说明 |
|------|----------------|------|
| `content_blacklist` | `HandlerConfig` | 本地关键词黑名单 |
| `enable_pii_detection` | `SecurityScanConfig` | 启用 PII 检测 |
| `pii_action` | `SecurityScanConfig` | PII 动作：mask / fuzzy / block |
| `enable_input_audit` | `AuditServiceConfig` | 启用输入审核 |
| `enable_output_audit` | `AuditServiceConfig` | 启用输出审核 |
| `enable_injection_detection` | `MessageContextConfig` | 启用注入检测 |
| `security_scan_interval` | `SecurityScanConfig` | 上下文安全扫描间隔（轮次） |
| `security_scan_action` | `SecurityScanConfig` | 扫描到危险时的动作 |
| `enable_auto_blacklist` | `HandlerConfig` | 启用自动黑名单 |
| `auto_blacklist_threshold` | `HandlerConfig` | 自动拉黑阈值（累计触发次数） |
| `auto_blacklist_notify_message` | `HandlerConfig` | 拉黑通知消息，留空静默 |

## 四、审核服务降级

| 熔断器 | threshold | window | cooldown | 熔断时行为 |
|--------|-----------|--------|----------|-----------|
| `baidu_audit` | 5 | 60s | 60s | **放行**（返回通过），不影响对话 |

---

## 五、WebUI API 安全（零信任响应）

WebUI 后端（FastAPI）在未认证状态下遵循**零信任原则**，不泄露任何系统信息。

### 5.1 信息泄露防线

| 防护措施 | 说明 | 配置项 |
|----------|------|--------|
| API 文档页关闭 | Swagger UI (`/docs`) 和 ReDoc (`/redoc`) 默认关闭，防止泄露完整 API 端点结构 | `WEBUI_ENABLE_DOCS=False` |
| 错误响应泛化 | 所有错误响应统一返回无区别的泛化消息，不区分具体错误类型 | 内置 |
| 403 → 401 合并 | 权限不足（403）统一返回 401，攻击者无法区分"未登录"和"无权访问" | 内置 |
| 405 → 404 伪装 | 方法不允许（405）返回 404，隐藏端点是否存在 | 内置 |
| 请求体大小限制 | 超过 10MB 的请求被直接拒绝，防止恶意大请求耗尽内存 | 内置 |
| 安全响应头 | 添加 `X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`，移除 `Server` 头 | 内置 |
| JWT 认证 + 管理员校验 | 所有业务端点均注入 `verify_admin` 依赖 | `WEBUI_SECRET_KEY` |
| 暴力破解防护 | 基于 `(user_id + IP)` 的失败计数器，达到阈值后记录告警 | `WEBUI_MAX_LOGIN_ATTEMPTS` |

### 5.2 错误响应映射表

| 原始状态码 | 原始 detail 示例 | 返回给客户端 |
|------------|-----------------|-------------|
| 401 | `Token expired` / `Invalid token` / `Invalid user` | `401 {"detail": "认证失败"}` |
| 403 | `Not admin` | `401 {"detail": "认证失败"}` |
| 404 | `Not Found` | `404 {"detail": "请求的资源不存在"}` |
| 405 | `Method Not Allowed` | `404 {"detail": "请求的资源不存在"}` |
| 413 | 请求体超限 | `413 {"detail": ...}` |
| 429 | 全局 API 限流 | `429 {"detail": "请求过于频繁，请稍后再试"}` |
| 500 | 服务器内部错误 | `500 {"detail": "服务器内部错误"}` |
| 其他 | — | `{status} {"detail": "请求失败"}` |
