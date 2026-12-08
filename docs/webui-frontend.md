# WebUI 前端开发指南

> 前端基于 **React 19 + TypeScript + Vite + Ant Design 6** 构建。
> 双端（桌面 `webui-frontend` / 移动 `webui-mobile`）共享后端 API 与 `webui-shared` 共享代码层，移动端差异见 [webui-mobile.md](webui-mobile.md)。

## 目录

- [一、快速开始](#一快速开始)
- [二、路由与页面](#二路由与页面)
- [三、核心架构](#三核心架构)
  - [3.1 认证体系](#31-认证体系)
  - [3.2 全局错误边界](#32-全局错误边界)
  - [3.3 路由懒加载与过渡动画](#33-路由懒加载与过渡动画)
  - [3.4 命令面板（Ctrl/Cmd+K）](#34-命令面板ctrlcmdk)
- [四、配置页：后端驱动渲染](#四配置页后端驱动渲染)
  - [4.1 数据驱动渲染](#41-数据驱动渲染)
  - [4.2 保存事务化（useConfig）](#42-保存事务化useconfig)
  - [4.3 visibility 与 needs_restart 元数据](#43-visibility-与-needs_restart-元数据)
- [五、共享代码层（webui-shared）](#五共享代码层webui-shared)
- [六、特色功能](#六特色功能)
  - [6.1 实时日志终端（Logs 页终端视图）](#61-实时日志终端logs-页终端视图)
  - [6.2 文件在线编辑（Files 页 EditorModal）](#62-文件在线编辑files-页-editormodal)
- [七、构建优化](#七构建优化)
- [八、后端 API 路由一览](#八后端-api-路由一览)
- [九、目录结构](#九目录结构)

---

## 一、快速开始

```bash
cd webui-frontend
npm install
npm run dev    # 开发服务器 http://localhost:3000
npm run build  # 生产构建（输出到 webui-frontend/dist/）
# 生产由 nginx 直接托管 webui-frontend/dist/（已入仓）；构建脚本会额外复制副本到 ../webui/static/（gitignored，仅供直连后端端口时使用）
```

## 二、路由与页面

| 路由 | 页面 | 说明 |
|------|------|------|
| `/login` | 登录 | 公开，WebUI 账号 + 密码（`WEBUI_USERNAME` / `WEBUI_PASSWORD`，与平台账号无关） |
| `/` | 仪表盘 | 多协议在线状态（OneBot / 微信 / 官方 QQ Bot 分别显示）、CPU/内存、记忆条数、一言 |
| `/observe` | 运行观测 | 聚合 `logs/agent.log`：会话/回复/沉默/兜底/异常、平均与 P95 延迟、token 用量、工具使用、会话排行与最近会话（1h/24h/7d 窗口） |
| `/memes` | 表情包管理 | 分页表格、上传、标签编辑、删除 |
| `/logs` | 实时日志 | 结构化解析、列宽拖拽、正序/倒序；**表格 / xterm 终端双视图**（终端为 SSE 实时流） |
| `/memory` | 记忆管理 | 会话列表 + 记忆表格 |
| `/expressions` | 表情映射管理 | emoji/mface/face 三层映射表 CRUD |
| `/wechat` | 协议监测 | 三协议层在线状态（OneBot / 微信 / 官方 QQ Bot，轮询 `/api/status/protocols`）+ 微信桥接状态查看与控制 |
| `/settings` | 系统配置 | 后端驱动渲染的配置管理；ID 列表字段支持「从最近消息添加」（来源选择器） |
| `/test` | 连接测试 | LLM/Embedding/Rerank/代理/WebSocket/百度服务 |
| `/files` | 文件管理 | 配置备份（导出/导入）+ 项目根目录浏览/上传/下载/删除 + 白名单文本在线编辑（CodeMirror，懒加载） |

## 三、核心架构

### 3.1 认证体系

- 登录：`POST /api/auth/login` → JWT 存入 `localStorage`
- 自动注入：Axios 拦截器添加 `Authorization: Bearer`
- 过期处理：401 → 清除令牌 → 跳转 `/login`
- 路由守卫：`ProtectedRoute` 组件
- 来源选择器：`GET /api/peers` 列出最近入站来源（含平台/类型/名称/别名/最近时间/已配置列表），配合别名、删除、从记忆库导入接口使用

> 后端认证细节（HS256 算法、Token 有效期、密码保护等）参见 `webui/api/auth.py` 源码。

### 3.2 全局错误边界

`main.tsx` 内层包裹 `<AppErrorBoundary>`（react-error-boundary），捕获子树渲染异常防白屏，错误页展示 `error.message`（React 19 中 error 为 `unknown`，需 `instanceof Error` 判断）+ 重试按钮。移动端以 antd-mobile `ErrorBlock` 同构实现。

### 3.3 路由懒加载与过渡动画

- 全部 11 个页面经 `React.lazy(() => import(...))` 分包，外层 `Suspense` 兜底。
  构建收益：桌面主包从 1.39MB 降至 ~282KB，各页面独立 chunk 按需加载。
- 路由切换动画：`AnimatedOutlet`（`AnimatePresence mode="wait"` + `motion.div`，按 `location.pathname` 淡入上移 0.2s），布局（AppLayout）不参与动画。

### 3.4 命令面板（Ctrl/Cmd+K）

`AppLayout` 全局监听 `Ctrl/Cmd+K` 呼出 `CommandPalette`（AntD 复刻 NapCat 交互）：9 个页面导航命令（id 为路由 path），模糊匹配 + path 前缀优先排序，`↑↓` 键盘导航、`Enter` 执行、`Esc` 关闭。移动端命令面板列为二期。

## 四、配置页：后端驱动渲染

### 4.1 数据驱动渲染

设置页面的 Tab、Card、字段全由 `GET /api/config/` 的 `sections` 数组动态生成。后端新增配置项无需改前端代码。

### 4.2 保存事务化（useConfig）

设置页保存采用"快照回滚"事务模式（借鉴 NapCat `use-config.ts`，见 `src/hooks/useConfig.ts`）：

1. 加载/保存成功后记录全量表单快照（`savedSnapshot`）
2. 保存时仅提交 `changedKeys` 差异项到 `PUT /api/config/`
3. 成功后重新拉取配置；**失败则回滚到快照**，表单不残留脏状态
4. `warnings` / `restart_needed` 与后端 `update_config` 返回联动提示

桌面端抽为 `useConfig` 钩子；移动端为内联实现（同模式，见 [webui-mobile.md](webui-mobile.md)）。

### 4.3 visibility 与 needs_restart 元数据

每个配置项包含 `visibility` 和 `needs_restart` 两个**独立**的元数据字段：

| visibility | 含义 | 前端行为 |
|------------|------|----------|
| `read_write` | 可读写 | 正常编辑，保存到 `PUT /api/config/` |
| `write_only` | 仅写入（API Key） | 独立面板，密码框输入，保存到 `/api/config/apikeys` |
| `read_only` | 只读（需重启） | 禁用输入框，橙色「需重启」标签 |
| `hidden` | 不可见 | ConfigCard 和 ApiKeysPanel 均过滤 |

`needs_restart` 字段独立于 `visibility`——一个 `read_write` 的字段也可能 `needs_restart=True`（如修改 `LLM_API_BASE` 后建议重启）。前端渲染逻辑：

- `visibility='read_only'` → 禁用 + 橙色「需重启」标签
- `needs_restart=True`（不论 visibility） → 橙色「需重启」标签
- `visibility='read_write'` + `needs_restart=True` → 可编辑 + 橙色标签 + 提示"修改后需重启"

详见 [`fieldRenderer.tsx`](../webui-frontend/src/pages/Settings/fieldRenderer.tsx) 的 `getLabel()` 实现。

## 五、共享代码层（webui-shared）

双端（frontend/mobile）复用单一代码源：`webui-shared/src` 提供 services（8 个 API 封装）、types、utils（`request` / `format` / `logParser` / `stringify` / `connectionTestUtils` / `connectionTestTemplates`）、hooks（`useBaiduToken`）、config 元数据（`fieldConfig` / `configTransform`），共 18 文件。双端通过 `@shared/*` 别名（vite alias + tsconfig paths）引用源码，消除同路径文件分叉（frontend / mobile 分别有 37 / 22 个文件引用共享层）。

- [`request.ts`](../webui-shared/src/utils/request.ts)：共享 Axios 实例，支持运行时服务器地址（localStorage，移动端专用）、401 自动登出、429/413/502/504 错误提示；`configureApiClient({ notifyError, tokenProvider, tokenClearer })` 由各端注入 UI 无关的错误通知与 token 存储（桌面 localStorage；APK 为 Android Keystore）；移动端原生平台还通过 `setHttpAdapter` 注入 `JstartHttp` 原生 HTTP 适配器。
- `import.meta.env` 的完整类型由各端 vite/client 提供，shared 自身不依赖 vite。

## 六、特色功能

### 6.1 实时日志终端（Logs 页终端视图）

- 后端 `GET /api/status/logs/stream`（SSE，verify_admin 保护）：初始 tail 回放 + 每秒增量推送 + 心跳，文件轮转自动从头重读。
- 前端 `components/log/TerminalLogViewer.tsx`：xterm.js 只读终端（`disableStdin`），深色主题，ResizeObserver 自适应，滚动跟随（用户上翻时暂停跟随）；`utils/sse.ts` 用 fetch + ReadableStream 解析 SSE 帧（EventSource 无法携带 JWT Authorization 头）。
- 终端视图下暂停 useStatus 轮询（`useStatus` 新增 `enabled` 选项）。

### 6.2 文件在线编辑（Files 页 EditorModal）
- 后端 `GET /api/files/read` + `PUT /api/files/write`（verify_admin 保护）：仅白名单文本扩展名、≤256KB、UTF-8/GBK 编码嗅探（写回用同一编码防乱码）、保存前自动生成 `.bak` 备份、settings.json 拒绝文件级直写（改配置走设置页或导入）。
- **刻意不可编辑**：`.log`（进程实时追加的运行日志，编辑会篡改运行记录且易被覆盖，查看走日志页/下载/删除）；`.jsonl`（`data/raw_logs` 机器生成数据，手改会造成与派生索引不一致，修正走数据管理 API）。
- 前端 `pages/Files/EditorModal.tsx`：`React.lazy` 懒加载 CodeMirror + 动态 `import` 语言包（json/markdown/yaml/python），仅打开编辑器才加载，不进主 bundle（服务器内存受限，主包不增重）；按钮显隐用与后端一致的前端白名单（`isEditable`），最终校验仍在后端。

### 6.3 Agent 运行观测面板（Observe 页）

- 数据源：`GET /api/agent/stats`（[`webui/api/agent_stats.py`](../webui/api/agent_stats.py)），只读聚合 `logs/agent.log`（`core/agent_trace.py` 写入的 JSONL：`session_start / llm_call / tool_call / reply / reply_fallback / finish`）。
- 聚合内容：窗口内会话数、已回复 / 沉默 / 兜底 / 异常、平均与 P50/P95 运行耗时、LLM 调用耗时、token 用量（llm `usage`）、工具调用与失败、会话排行、时间分桶趋势、最近 20 次会话（含 `aborted` 未完成标记）。
- 参数：`window_minutes`（5–10080，默认 1440）、`conversations`（1–50）、`recent`（1–100）；`GET /api/agent/health` 返回日志存在性/大小/最后修改/行数，便于排查「无数据」。
- 性能：文件按 `(mtime_ns, size)` 缓存解析结果并放入线程池；单次最多解析 5 万行，半行/损坏行跳过。
- 前端：桌面 `pages/Observe/`（窗口切换 + 30s 自动刷新 + CSS 柱状趋势，项目未引入图表库）；移动端 `webui-mobile/src/pages/Observe/` 为统计卡 + 最近会话精简版。

## 七、构建优化

`vite.config.ts` 桌面端（移动端不启用压缩，见 [webui-mobile.md](webui-mobile.md)）：

- `vite-plugin-image-optimizer`：PNG/JPEG/WebP 质量 80（依赖 `svgo` + `sharp`），图片总体积缩减约 2/3（mobile 69% / frontend 64%）。
- `vite-plugin-compression`（brotli，threshold 10KB）：产物 `.br` 预压缩落盘 `dist/assets/`（比 gzip 再小约 15%），配合 Nginx `brotli_static` 直接下发。
  **部署提示**：`.br` 为可选冗余——仅需上传 `index.html + assets/*.js/css + 图片`（约 2.6MB），托管组件开动态压缩或 `brotli_static` 时才需要 `.br`。

## 八、后端 API 路由一览

所有 API 挂载在 `WEBUI_MOUNT_PATH`（默认 `/webui`）下，需 JWT 鉴权（除 login 外）。

| 文件 | 路由 | 主要端点 |
|------|------|---------|
| [`webui/api/auth.py`](../webui/api/auth.py) | `/api/auth/` | `POST /login`（公开），`verify_admin` 依赖 |
| [`webui/api/config.py`](../webui/api/config.py) | `/api/config/` | `GET /`（sections 结构），`PUT /`，`PUT /apikeys` |
| [`webui/api/status.py`](../webui/api/status.py) | `/api/status/` | `GET /`（系统 + 服务 + 熔断器状态 + 日志 + `protocols` 各协议在线状态）；`GET /protocols`（仅协议在线状态快照，供协议监测页轮询）；`GET /logs/stream`（SSE 实时日志流，verify_admin 保护） |
| [`webui/api/agent_stats.py`](../webui/api/agent_stats.py) | `/api/agent/` | `GET /stats`（聚合 `logs/agent.log`：会话/回复/沉默/兜底/异常、延迟分位、token、工具、会话排行、时间分桶、最近会话；`window_minutes`/`conversations`/`recent` 参数）；`GET /health`（日志存在性/大小/最后修改/行数） |
| [`webui/api/meme.py`](../webui/api/meme.py) | `/api/meme/` | CRUD + 上传、图片预览 |
| [`webui/api/files.py`](../webui/api/files.py) | `/api/files/` | 目录浏览（list）/ 下载 / 删除 / 上传（严格路径校验防目录穿越）；`GET /read` + `PUT /write`（在线编辑：扩展名白名单 + ≤256KB + UTF-8/GBK 嗅探 + 保存前 `.bak` 备份 + settings.json 拒绝直写）；`GET /config/export` + `POST /config/import`（配置备份，白名单校验 + 热重载回滚） |
| [`webui/api/memory.py`](../webui/api/memory.py) | `/api/memory/` | 会话列表、记忆分页、搜索、删除、更新 |
| [`webui/api/expression.py`](../webui/api/expression.py) | `/api/expression/` | emoji / face / mface 三层映射 CRUD |
| [`webui/api/wechat.py`](../webui/api/wechat.py) | `/api/wechat/` | 状态查询、断开、重连、重新登录、二维码 |
| [`webui/api/test_endpoints.py`](../webui/api/test_endpoints.py) | `/api/config/` | LLM / Embedding / Rerank / 代理 / 百度服务连通性测试 |
| [`webui/api/metrics.py`](../webui/api/metrics.py) | `/api/` | Prometheus 指标端点（`/metrics`，受 `verify_admin` JWT 鉴权保护，外部采集需代理层绕过） |

> 完整 OpenAPI 文档：启动 WebUI 后访问 `{WEBUI_MOUNT_PATH}/docs`（需 `WEBUI_ENABLE_DOCS=true`）。

## 九、目录结构

```text
webui-frontend/src/
├── main.tsx               # 入口（配置共享请求客户端 + 全局错误边界）
├── App.tsx                # 路由（页面懒加载）+ Ant Design 主题 + Suspense 兜底
├── utils/sse.ts           # fetch 版 SSE 客户端（EventSource 无法携带 JWT Authorization）
├── hooks/                 # useStatus (轮询, 支持 enabled), useTableHeight (自适应), useConfig (配置事务化)
├── components/           # 通用组件
│   ├── AppLayout.tsx      # 应用布局（含 Ctrl/Cmd+K 命令面板注册）
│   ├── ProtectedRoute.tsx # JWT 路由守卫
│   ├── AppErrorBoundary.tsx # 全局错误边界（React 19 unknown error 适配）
│   ├── AnimatedOutlet.tsx # 路由过渡动画载体（懒加载 + 淡入上移）
│   ├── CommandPalette.tsx # 命令面板（Ctrl/Cmd+K 全局呼出）
│   ├── Hitokoto.tsx      # 仪表盘一言展示
│   ├── TestPanelLayout.tsx # 连接测试面板布局
│   ├── log/TerminalLogViewer.tsx  # xterm.js 只读终端（Logs 页终端视图，SSE 订阅）
│   └── common/           # 通用业务组件
│       ├── GenericResultCard.tsx  # 测试结果通用卡片
│       ├── MemoryRankWeights.tsx  # 记忆评分权重滑块
│       ├── RoleBonusSlider.tsx    # 角色加成滑块
│       └── ResizableHeader.tsx    # 可调宽表头（表格列宽拖动）
└── pages/                # 11 个页面，均懒加载
    ├── ConnectionTest/   # 连接测试页（LLM/Embedding/Rerank/IQS/代理/百度/WebSocket 子面板）
    │   └── panels/       # WebSocketTestPanel（浏览器直连 WS 调试）
    ├── Dashboard/        # 仪表盘
    ├── ExpressionManage/ # 表情映射管理
    ├── Files/            # 文件管理 / 配置备份（配置导出/导入 + 目录浏览 + 在线编辑 EditorModal）
    ├── Login/            # 登录
    ├── Logs/             # 实时日志（表格 / xterm 终端双视图）
    ├── MemeManage/       # 表情包管理
    ├── MemoryManage/     # 记忆管理
    ├── Observe/          # Agent 运行观测（聚合 logs/agent.log：会话/回复/兜底/延迟/token/工具）
    ├── Settings/         # 系统配置（fields/ 组件 + ApiKeysPanel + ConfigCard，useConfig 事务化）
    └── WeChatManage/     # 协议监测（三协议在线状态 + 微信桥接管理）
```

> API 服务层、类型与通用 utils（request/format/logParser/stringify）已迁至 `webui-shared/` 并经 `@shared/*` 别名引用，frontend 本地不再维护（见上文 [五、共享代码层](#五共享代码层webui-shared)）。
