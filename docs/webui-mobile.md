# 移动端应用（webui-mobile）架构与开发指南

> Jstart 的移动端管理前端，最终形态为 **Android APK**。当前以 React Web 形式开发，经 Capacitor 壳打包分发。

## 一、概述与目标

`webui-mobile/` 与桌面端 `webui-frontend/` 共享同一套后端 API（FastAPI + JWT），页面集合一致，
但使用 antd-mobile 组件适配窄屏，并针对 APK 场景做了差异化设计：

| 维度 | 桌面端 webui-frontend | 移动端 webui-mobile |
|------|----------------------|--------------------|
| 形态 | 网站（Nginx 托管） | **Android APK**（Capacitor 打包，非网站） |
| 组件库 | Ant Design 6 | antd-mobile 5 |
| 服务器地址 | 同源相对路径 `/webui/api` | **运行时用户配置**（localStorage，登录页输入） |
| 分发 | 随服务器部署 | APK 分发，用户指向自己的 Jstart 实例 |

核心目标：**与 Jstart 本体完全同步**——后端 `/api/config/` 数据驱动配置渲染（后端加配置项前端零改动），
APK 作为分发制品面向其他 Jstart 使用者，用户自主配置服务器地址并在 app 内管理本体配置项。

## 二、关键技术决策

### 2.1 壳技术：Capacitor（零重写）

React 代码原样打包进 Android WebView，无重写成本。替代方案对比：

| 方案 | 结论 |
|------|------|
| Capacitor | ✅ 采用。工具链成熟，插件生态好 |
| Cordova | 生态老旧，不采用 |
| TWA / Bubblewrap | 要求公网 HTTPS，自建 LAN 服务器不适用 |
| React Native / Flutter | 全重写，antd-mobile 组件不兼容，成本过高 |

### 2.2 OTA 方案已废弃（关键约束）

**废弃原因**：壳内远程加载服务器托管的前端资源，会使静态资源服务压力转移到运行 Jstart 的机器上，
低配服务器（如 `127.0.0.1`）存在 **OOM 风险**（每次启动拉取整套构建产物 + 常驻解析）。

**采用方案**：**纯离线 APK**——前端资源构建期内联，运行时仅 API JSON 往返（服务器开销可忽略）。
更新策略：新版本 APK 重装 + app 内轻量版本检查（一个 JSON 接口，不构成 OOM 风险）。

### 2.3 运行时服务器地址

```
登录页输入服务器根地址（http://IP:8080）
        │  saveServerUrl()（localStorage: serverUrl，变更时清 token）
        ▼
request.ts 每次请求动态计算 baseURL：
  用户配置根地址 + /webui/api  >  VITE_API_BASE  >  相对路径（同源回退）
```

依赖的三处后端/平台配置（均已落地）：

| 配置 | 位置 | 说明 |
|------|------|------|
| CORS 放行 | `WEBUI_CORS_ORIGINS` 默认 `["https://localhost", "capacitor://localhost"]` | Capacitor WebView origin（Android 为 `https://localhost`） |
| cleartext | `android/.../AndroidManifest.xml` → `usesCleartextTraffic="true"` | Android 9+ 默认禁明文 HTTP，自建服务器多为 `http://IP` |
| JWT 无 cookie | `webui/api/auth.py` → HTTPBearer | CORS 无需 credentials，白名单即可 |

## 三、目录结构

```
webui-mobile/
├── src/                      # React 前端（与 webui-frontend 同构）
│   ├── pages/                # Login / Dashboard / MemeManage / Logs / MemoryManage /
│   │                         # WeChatManage / ExpressionManage / ConnectionTest / Settings
│   ├── services/             # API 层（auth/config/status/meme/memory/...）
│   ├── utils/request.ts      # Axios 实例 + 动态 baseURL + token 注入 + 401 处理
│   ├── types/ utils/ hooks/  # 共享类型与工具
├── android/                  # Capacitor 生成的 Android 工程（需提交版本控制，build/ 除外）
├── capacitor.config.ts       # appId=com.jstart.mobile / appName=Jstart / webDir=dist
└── vite.config.ts            # dev 代理 + postcss-pxtorem rem 适配
```

## 四、构建与发布流程

### 4.1 环境要求

| 依赖 | 要求 | 备注 |
|------|------|------|
| Node | ≥ 22（Capacitor CLI 要求） | 本机经 nvm 使用 22.23.2 |
| JDK | 17+ | 本机 OpenJDK 21 |
| Android SDK | platform 36 + build-tools | 本机 `D:\Android\Sdk`，需设 `ANDROID_HOME` |
| Gradle | wrapper 自动下载 | 国内已改腾讯云镜像（`services.gradle.org` SSL 校验失败） |

### 4.2 构建命令

```bash
npm run build                 # 前端构建（dist/）
npx cap sync android          # 同步资源到 Android 工程
cd android
.\gradlew.bat assembleDebug   # debug APK（4.27 MB @ 2026-08-05）
```

### 4.3 发布就绪（Phase 4，未实现）

- [ ] **release 签名**：生成 keystore（`keytool -genkey ...`），配置 `android/app/build.gradle` 的
      `signingConfigs`；私钥不入库
- [ ] **版本同步**：APK `versionCode/versionName` 与 Jstart 版本（`pyproject.toml`）对齐，脚本自动写入
- [ ] **轻量版本检查**：后端新增一个 JSON 接口（如 `GET /api/app/version`），app 内比对并提示更新
- [ ] **分发渠道**：GitHub Releases / 直链，服务器零参与（避免 OOM 风险）

## 五、路线图（剩余工作）

| 阶段 | 内容 | 优先级 |
|------|------|--------|
| Phase 4 分发就绪 | release 签名、版本同步、版本检查接口、分发渠道 | P0 |
| Phase 2 共享层收敛 | 抽 `webui-shared`（services/types/fieldConfig/request）单一代码源，消除双端 40 个同路径文件（5364 LOC）分叉，保障"与本体完全同步" | P1 |
| Phase 5 打磨 | 应用图标/启动屏定制；back 键行为（`@capacitor/app`）；桌面端扫码配置（`qrcode.react` 已在依赖）；首启引导复用 ConnectionTest 面板 | P2 |

进度跟踪见 [`TODO.md`](TODO.md) 第四节。

## 六、已知限制与注意事项

- **BrowserRouter 深链**：Capacitor 内刷新/深链需 `@capacitor/app` 处理（当前单页无深链依赖，影响低）
- **Token 存储**：localStorage 在 WebView 中可持久（origin 稳定为 `https://localhost`），暂不迁移
- **WebView 兼容**：antd-mobile 需要较新 WebView；老设备（Android 5-7）体验降级，自用/分发场景可接受
- **cleartext 全局放行**：`usesCleartextTraffic="true"` 为全局策略，如后续仅需局域网 HTTP 可改用
  network security config 按域名放行（更安全）
- **桌面/移动端双端分叉**：fieldConfig/fieldRenderer 等当前为独立拷贝，改动需双端同步——见 Phase 2
