# WebUI 前端开发指南

> 前端基于 **React 19 + TypeScript + Vite + Ant Design 6** 构建。

## 快速开始

```bash
cd webui-frontend
npm install
npm run dev    # 开发服务器 http://localhost:3000
npm run build  # 生产构建（输出到 dist/）
```

## 路由与页面

| 路由 | 页面 | 说明 |
|------|------|------|
| `/login` | 登录 | 公开，毛玻璃风格卡片 |
| `/` | 仪表盘 | 系统状态、CPU/内存、记忆条数、一言 |
| `/memes` | 表情包管理 | 分页表格、上传、标签编辑、删除 |
| `/logs` | 实时日志 | 结构化解析、列宽拖拽、正序/倒序 |
| `/memory` | 记忆管理 | 会话列表 + 记忆表格 |
| `/expression` | 表情映射管理 | emoji/mface/face 三层映射表 CRUD |
| `/wechat` | 微信管理 | 微信桥接状态查看与控制 |
| `/settings` | 系统配置 | 后端驱动渲染的配置管理 |
| `/test` | 连接测试 | LLM/Embedding/Rerank/代理/百度服务 |

## 核心架构

### 配置页面：后端驱动渲染

设置页面的 Tab、Card、字段全由 `GET /api/config/` 的 `sections` 数组动态生成。后端新增配置项无需改前端代码。

### visibility 四级可见性

| visibility | 含义 | 前端行为 |
|------------|------|----------|
| `read_write` | 可读写 | 正常编辑，保存到 `PUT /api/config/` |
| `write_only` | 仅写入（API Key） | 独立面板，密码框输入，保存到 `/api/config/apikeys` |
| `read_only` | 只读（需重启） | 禁用输入框，橙色「需重启」标签 |
| `hidden` | 不可见 | ConfigCard 和 ApiKeysPanel 均过滤 |

### 认证体系

- 登录：`POST /api/auth/login` → JWT 存入 `localStorage`
- 自动注入：Axios 拦截器添加 `Authorization: Bearer`
- 过期处理：401 → 清除令牌 → 跳转 `/login`
- 路由守卫：`ProtectedRoute` 组件

> 后端认证细节（HS256 算法、Token 有效期、密码保护等）参见 `webui/api/auth.py` 源码。

### 后端 API 路由一览

所有 API 挂载在 `WEBUI_MOUNT_PATH`（默认 `/webui`）下，需 JWT 鉴权（除 login 外）。

| 文件 | 路由 | 主要端点 |
|------|------|---------|
| [`webui/api/auth.py`](file:///d:/jstart/webui/api/auth.py) | `/api/auth/` | `POST /login`（公开），`GET /verify` |
| [`webui/api/config.py`](file:///d:/jstart/webui/api/config.py) | `/api/config/` | `GET /`（sections 结构），`PUT /`，`PUT /apikeys` |
| [`webui/api/status.py`](file:///d:/jstart/webui/api/status.py) | `/api/status/` | `GET /`（系统 + 服务 + 熔断器状态），`GET /stream`（日志 SSE） |
| [`webui/api/meme.py`](file:///d:/jstart/webui/api/meme.py) | `/api/memes/` | CRUD + 上传、图片预览、上传记录 |
| [`webui/api/memory.py`](file:///d:/jstart/webui/api/memory.py) | `/api/memory/` | 会话列表、记忆分页、搜索、删除、更新 |
| [`webui/api/expression.py`](file:///d:/jstart/webui/api/expression.py) | `/api/expressions/` | emoji / face / mface 三层映射 CRUD |
| [`webui/api/wechat.py`](file:///d:/jstart/webui/api/wechat.py) | `/api/wechat/` | 状态查询、重连 |
| [`webui/api/test_endpoints.py`](file:///d:/jstart/webui/api/test_endpoints.py) | `/api/test/` | LLM / Embedding / Rerank / 代理 / 百度服务连通性测试 |

> 完整 OpenAPI 文档：启动 WebUI 后访问 `{WEBUI_MOUNT_PATH}/docs`（需 `WEBUI_ENABLE_DOCS=true`）。

### 目录结构

```
webui-frontend/src/
├── App.tsx               # 路由 + Ant Design 主题
├── types/index.ts        # TypeScript 类型定义
├── utils/                # request.ts, format.ts, logParser.ts
├── hooks/                # useStatus (轮询), useTableHeight (自适应)
├── services/             # API 服务层 (auth, config, meme, memory 等)
├── components/           # 通用组件 (AppLayout, ProtectedRoute 等)
└── pages/                # 页面组件 (Login, Dashboard, MemeManage, Settings 等)
```
