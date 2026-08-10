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
│   ├── main.tsx              # 入口（包裹全局错误边界 AppErrorBoundary）
│   ├── components/           # AppErrorBoundary（antd-mobile ErrorBlock）、ProtectedRoute、TabBarLayout、PageLayout 等
│   ├── pages/                # Login / Dashboard / MemeManage / Logs / MemoryManage /
│   │                         # WeChatManage / ExpressionManage / ConnectionTest / Settings
│   ├── services/             # API 层（auth/config/status/meme/memory/...）
│   ├── utils/request.ts      # Axios 实例 + 动态 baseURL + token 注入 + 401 处理
│   ├── types/ utils/ hooks/  # 共享类型与工具
├── android/                  # Capacitor 生成的 Android 工程（需提交版本控制，build/ 除外）
├── capacitor.config.ts       # appId=com.jstart.mobile / appName=Jstart / webDir=dist
└── vite.config.ts            # dev 代理 + postcss-pxtorem rem 适配
```

### 健壮性（2026-08-08，与桌面端对齐）

- **全局错误边界**：`main.tsx` 包裹 `AppErrorBoundary`（react-error-boundary），
  组件渲染异常展示 antd-mobile `ErrorBlock` + 重试按钮，防白屏。
- **配置保存事务化**：Settings 页 `savedSnapshot` 快照模式——保存失败自动回滚表单到最近一次
  成功快照并清空变更标记（与桌面端 `useConfig` 同模式，移动端内联实现）。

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
npm run build                 # 前端构建（dist/，含图片压缩 + gzip 预压缩）
npx cap sync android          # 同步资源到 Android 工程
cd android
.\gradlew.bat assembleDebug   # debug APK（4.27 MB @ 2026-08-05）
```

> 构建优化（与桌面端一致）：`vite-plugin-image-optimizer`（PNG/JPEG/WebP 质量 80，图标/启动图
> 总体积缩减约 2/3）+ `vite-plugin-compression`（gzip 预压缩）。APK 为纯离线资源内联，
> 图片优化直接反映为 APK 体积下降。

### 4.3 发布就绪（Phase 4，2026-08-05 部分完成）

- [x] **版本同步**：`android/app/build.gradle` 构建时从 Jstart 根目录 `pyproject.toml`
      动态解析版本号——`versionName` 与后端一致（如 `0.1.0`），`versionCode` 数字编码
      （`0.1.0 → 100`）；前端 `__APP_VERSION__` 由 `vite.config.ts` 构建时从同一文件注入。
      三处（gradle / vite / pyproject）同源，改版本号不漂移。
- [x] **轻量版本检查**：后端公开接口 `GET /api/app/version`（无需认证，单 JSON，不构成
      OOM 风险），返回 `{name, version, download_url, check_enabled}`；`download_url` 可经
      环境变量 `WEBUI_APP_DOWNLOAD_URL` 配置，`check_enabled` 由配置项
      `WEBUI_APP_VERSION_CHECK`（默认开）控制。App 内 Dashboard 顶部 `VersionCheck`
      组件比对本地 APK 版本与服务器版本，服务器关闭检查时不渲染。
- [x] **release 签名**：`python scripts/generate_release_keystore.py`（跨平台）一键生成
      keystore（RSA 2048 + 随机密码）与 `keystore.properties`；`android/app/build.gradle`
      读取该文件配置 `signingConfigs.release`，缺失时 release 构建退化为 debug 签名
      （开发/CI 验证），正式分发前执行脚本并妥善备份私钥。私钥不入库
      （`*.jks` / `keystore.properties` 均被 `.gitignore` 忽略）。
- [x] **分发渠道**：GitHub Releases / 直链，服务器零参与（避免 OOM 风险）。
      发布时将 APK 上传 Releases，并把直链填入 `WEBUI_APP_DOWNLOAD_URL`
      （App 内 `VersionCheck` 组件在检测到新版本时直接展示下载链接）。

### 4.4 打磨完成（Phase 5，2026-08-05）

- [x] **应用图标/启动屏**：`scripts/generate_icons.ps1` 从 `public/For_Login.png` 生成
      各密度启动图标（方形/圆形/自适应前景）与启动屏（logo + 品牌渐变），本机
      `powershell -ExecutionPolicy Bypass -File scripts/generate_icons.ps1` 重新生成。
- [x] **back 键行为**：`@capacitor/app` 监听 `backButton`（`src/hooks/useBackButton.ts`），
      可回退时 `history.back()`，否则最小化 App（登录页/根路径退出）。
- [x] **扫码配置**：桌面端登录页展示服务器地址二维码（`qrcode.react`）；App 登录页
      「扫码」按钮经 `getUserMedia` + `jsQR` 解码填入服务器地址（AndroidManifest 已声明
      `CAMERA`，运行时权限由 Capacitor 自动申请）。**需真机验证摄像头**。
- [x] **首启引导**：首次配置/变更服务器地址登录成功后，Dialog 引导进入 ConnectionTest
      面板做连通性校验（复用现有测试面板，不重复实现）。

## 五、路线图（剩余工作）

| 阶段 | 内容 | 优先级 |
|------|------|--------|
| Phase 4 分发就绪 | 版本同步 ✅、版本检查接口 ✅、release 签名 ✅（脚本+signingConfigs）、分发渠道 ✅（Releases 直链，发布时填 `WEBUI_APP_DOWNLOAD_URL`） | P0 |
| Phase 2 共享层收敛 | 已抽 `webui-shared/`（types / services 8 个 / utils：format·logParser·stringify·request / fieldConfig·configTransform，共 15 文件），双端经 `@shared` 别名引用单一代码源；本地重复副本已删除（frontend 40→25、mobile 26→11 文件引用共享层），双端构建通过 | P1 |
| Phase 5 打磨 | 图标/启动屏 ✅、back 键 ✅、扫码配置 ✅（待真机验证）、首启引导 ✅ | P2 |

进度跟踪见 [`TODO.md`](TODO.md) 第四节。

## 六、已知限制与注意事项

- **BrowserRouter 深链**：Capacitor 内刷新/深链无特殊处理；硬件返回键已由 `useBackButton`
  处理（可回退退栈 / 否则最小化），深链直达（deep link 拉起指定页面）未实现，影响低
- **Token 存储**：localStorage 在 WebView 中可持久（origin 稳定为 `https://localhost`），暂不迁移
- **WebView 兼容**：antd-mobile 需要较新 WebView；老设备（Android 5-7）体验降级，自用/分发场景可接受
- **cleartext 全局放行**：`usesCleartextTraffic="true"` 为全局策略，如后续仅需局域网 HTTP 可改用
  network security config 按域名放行（更安全）
- **桌面/移动端双端分叉**：fieldConfig/fieldRenderer 等当前为独立拷贝，改动需双端同步——见 Phase 2
