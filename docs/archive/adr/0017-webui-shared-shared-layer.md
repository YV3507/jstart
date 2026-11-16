# ADR-0017: 双端共享代码层（webui-shared）

- **Date**: 2026-08-10
- **Last reviewed**: 2026-08-10
- **Status**: Accepted
- **Deciders**: Jstart Team

## Context

桌面端（`webui-frontend/`）与移动端（`webui-mobile/`）在演进中形成了同路径文件分叉：
services API 层、types、utils（request/format/logParser/stringify）、config 元数据
（fieldConfig/configTransform）等 40 个文件在双端各存一份（合计 5364 LOC），存在以下问题：

1. **重复维护**：后端 API 变更需同时改两份服务层，易漏改、易分叉。
2. **行为不一致**：请求拦截（401 登出、429/413/502/504 提示）与错误提示逻辑在双端各自实现。
3. **配置渲染逻辑分叉**：`fieldConfig`（字段可见性/分组元数据）与 `configTransform`（配置值转换）
   在后端数据驱动渲染的关键路径上，双端实现漂移会直接导致同一配置页渲染不一致。

## Decision

抽取 `webui-shared/` 为独立 npm 包（`private: true`，仅依赖 axios），作为双端共享的单一代码源：

- **引用方式**：双端通过 vite alias + tsconfig paths 的 `@shared/*` 别名直接引用
  `webui-shared/src/*` 源码（非构建产物，构建时由各端 Vite 打包），避免发布/版本管理负担。
- **共享范围**：services（8 个 API 封装：auth/config/connectionTest/expression/meme/memory/status/wechat）、
  types、utils（`request` / `format` / `logParser` / `stringify`）、config 元数据
  （`fieldConfig` / `configTransform`），共 15 文件。
- **依赖声明**：shared 自带 `package.json` 声明 `axios` 依赖并独立 `npm install`；
  双端 node_modules 向上查找解析，无需 shared 复制依赖。
- **UI 无关的通知注入**：`request.ts` 提供 `configureApiClient({ notifyError })`，
  由各端在入口注入错误通知实现（前端 antd `message`、移动端 antd-mobile `Toast`），
  共享层不依赖任何 UI 框架。
- **传输适配器可注入**：`request.ts` 提供 `setHttpAdapter(adapter)`。移动端原生平台注入
  CapacitorHttp 原生网络请求——WebView 跨源 XHR 受 CORS 限制（服务器未下发
  `Access-Control-Allow-Origin` 时被拦截，2026-08-10 实测），原生请求不受 CORS 约束，
  可连接任意配置的 Jstart 实例；共享层不感知平台差异，桌面端保持浏览器默认传输。
- **环境变量访问**：`import.meta.env` 的完整类型由各端 vite/client 提供，
  shared 通过类型断言访问（`VITE_API_BASE` / `PROD`），自身不依赖 vite。

## Consequences

### 正向影响

1. **消除分叉**：双端同路径文件分叉归零（frontend 40→25、mobile 26→11 文件引用共享层）。
2. **行为一致性**：请求错误提示、401 自动登出、运行时服务器地址（localStorage，移动端专用）
   等逻辑双端天然一致，单一修复点。
3. **后端变更收敛**：API 层只在 shared 维护一处。

### 负向影响

1. **依赖心智**：新增共享依赖需在 shared 声明并独立安装。
2. **跨端回归面**：shared 代码变更影响双端，需双端各自构建验证。
3. **别名配置重复**：vite alias 与 tsconfig paths 需在双端各配置一份，新端接入需复制配置。

## Related

- `webui-shared/` — 共享代码层（`@shared/*` 别名源码引用）
- `webui-frontend/`、`webui-mobile/` — 双端消费方（vite.config.ts + tsconfig paths）
- [docs/webui-frontend.md](../../webui-frontend.md) — 共享层小节
- [docs/webui-mobile.md](../../webui-mobile.md) — Phase 2 共享层收敛

## Updates

| Date | Change |
|------|--------|
| 2026-08-10 | 初始采纳 |
| 2026-08-10 | 新增传输适配器注入点 `setHttpAdapter`：移动端原生平台经 CapacitorHttp 发起请求，绕过 WebView CORS 限制 |
