# Jstart WebUI API

> 基础路径：`{webui_mount_path}`（默认 `/webui`）
> **详细 API 文档请通过 OpenAPI 查看**：启动 WebUI 后访问 `{mount_path}/docs`（需要设置 `WEBUI_ENABLE_DOCS=true`）。

---

## 架构概览

WebUI 基于 **FastAPI** 构建，作为 NoneBot2 ASGI 应用的子应用挂载。8 组 API 路由注册在 `/api` 前缀下：

```
/webui/api/
  ├─ /auth/         ← 认证（JWT 登录）
  ├─ /status/       ← 系统状态与日志
  ├─ /config/       ← 配置管理（查看/编辑/热重载/连通性测试）
  ├─ /meme/         ← 表情包 CRUD
  ├─ /memory/       ← 长期记忆管理
  ├─ /wechat/       ← 微信桥接状态控制
  └─ /expression/   ← 表情映射管理（emoji/mface/face）
```

## 认证体系

| 机制 | 说明 |
|------|------|
| 算法 | HS256 |
| 密钥 | `webui_secret_key` |
| 有效期 | `webui_token_expire_hours`（默认 24h） |
| 请求头 | `Authorization: Bearer <access_token>` |
| 密码保护 | 若配置 `webui_password`，登录时必须提供 |

安全层：
- 所有业务端点注入 `verify_admin` 依赖，验证 JWT + 核验管理员身份
- 暴力破解防护：基于 `(user_id + IP)` 的失败计数器，超限记录告警
- 零信任异常响应：403→401 合并、405→404 伪装、错误响应泛化
- 安全响应头：`X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`

---

> 各端点的请求/响应格式请通过 OpenAPI 文档查看，或阅读 `webui/api/` 目录下的源码。
