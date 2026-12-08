# 移动端应用（webui-mobile）架构与开发指南

> Jstart 的移动端管理前端，最终形态为 **Android APK**。当前以 React Web 形式开发，经 Capacitor 壳打包分发。

## 目录

- [一、概述与目标](#一概述与目标)
- [二、关键技术决策](#二关键技术决策)
  - [2.1 壳技术：Capacitor（零重写）](#21-壳技术capacitor零重写)
  - [2.2 OTA 方案已废弃（关键约束）](#22-ota-方案已废弃关键约束)
  - [2.3 运行时服务器地址](#23-运行时服务器地址)
  - [2.4 登录与连接体验](#24-登录与连接体验)
  - [2.5 健壮性](#25-健壮性)
- [三、目录结构](#三目录结构)
- [四、构建与发布流程](#四构建与发布流程)
  - [4.1 环境要求](#41-环境要求)
  - [4.2 构建命令](#42-构建命令)
  - [4.3 版本与分发](#43-版本与分发)
  - [4.4 应用图标与启动屏](#44-应用图标与启动屏)
- [五、已知限制与注意事项](#五已知限制与注意事项)

---

## 一、概述与目标

`webui-mobile/` 与桌面端 `webui-frontend/` 共享同一套后端 API（FastAPI + JWT），页面集合一致，但使用 antd-mobile 组件适配窄屏，并针对 APK 场景做了差异化设计：

| 维度 | 桌面端 webui-frontend | 移动端 webui-mobile |
|------|----------------------|--------------------|
| 形态 | 网站（Nginx 托管） | **Android APK**（Capacitor 打包，非网站） |
| 组件库 | Ant Design 6 | antd-mobile 5 |
| 服务器地址 | 同源相对路径 `/webui/api` | **运行时用户配置**（localStorage，登录页输入） |
| 分发 | 随服务器部署 | APK 分发，用户指向自己的 Jstart 实例 |

核心目标：**与 Jstart 本体完全同步**——后端 `/api/config/` 数据驱动配置渲染（后端加配置项前端零改动），APK 作为分发制品面向其他 Jstart 使用者，用户自主配置服务器地址并在 app 内管理本体配置项。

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

远程加载服务器托管资源会使低配服务器存在 **OOM 风险**（每次启动拉取整套构建产物 + 常驻解析），故采用**纯离线 APK**：前端资源构建期内联，运行时仅 API JSON 往返（服务器开销可忽略）；更新靠新版本 APK 重装 + 轻量版本检查（单 JSON 接口，见 [4.3 版本与分发](#43-版本与分发)）。

### 2.3 运行时服务器地址

```
登录页输入服务器根地址（http://IP:8080，提交前校验格式：`http://`/`https://` + 合法主机名，
`http;//` 等手误会明确提示而非静默回退）
        │  saveServerUrl()（localStorage: serverUrl，变更时清 token）
        ▼
request.ts 每次请求动态计算 baseURL：
  用户配置根地址 + /webui/api  >  VITE_API_BASE  >  相对路径（同源回退）
```

依赖的移动端平台配置：

| 配置 | 位置 | 说明 |
|------|------|------|
| 原生网络传输 | `src/main.tsx` → `JstartHttp`（经共享层 `setHttpAdapter` 注入） | WebView 跨源 XHR 受 CORS 限制；原生 `HttpURLConnection` 不受约束，且支持 multipart、blob、非 2xx 抛错与按请求 CA |
| cleartext | `android/.../AndroidManifest.xml` → `usesCleartextTraffic="true"` | Android 9+ 默认禁明文 HTTP，自建服务器多为 `http://IP` |
| JWT 无 cookie | `webui/api/auth.py` → HTTPBearer | 认证走 `Authorization` 头，不依赖 cookie |

### 2.4 登录与连接体验

- **扫码配置**：桌面端登录页展示服务器地址二维码（`qrcode.react`）；App 登录页「扫码」按钮经 `getUserMedia` + `jsQR` 解码填入服务器地址（AndroidManifest 已声明 `CAMERA`，运行时权限由 Capacitor 自动申请）。
- **首启引导**：首次配置/变更服务器地址登录成功后，Dialog 引导进入 ConnectionTest 面板做连通性校验（复用现有测试面板，不重复实现）。
- **登录页打磨**：深色玻璃拟态卡片；输入框深色凹陷背景 + 边框提亮、密码框内右侧眼睛图标明文/密文切换、输入框与登录按钮等宽；`utils/flexible.ts` 替代 amfe-flexible（大视口固定 375 基准字号，防组件等比放大）；提交前校验服务器地址格式；网络失败与业务错误分别提示。
- **密码管理器兼容**：QQ 号框 `type="text"` + `inputMode="numeric"` + `autoComplete="username"`（保留数字键盘且可被识别为用户名）、密码框 `autoComplete="current-password"`、服务器地址 `autoComplete="url"`；antd-mobile `Form` 渲染原生 `<form>`。WebView 中**自动填充**一般可用（Android 8+ Autofill Framework），**自动保存**提示因厂商密码保险箱而异。

### 2.5 健壮性

- **全局错误边界**：`main.tsx` 包裹 `AppErrorBoundary`（react-error-boundary），组件渲染异常展示 antd-mobile `ErrorBlock` + 重试按钮，防白屏。
- **配置保存事务化**：Settings 页 `savedSnapshot` 快照模式——保存失败自动回滚表单到最近一次成功快照并清空变更标记（与桌面端 `useConfig` 同模式，移动端内联实现）。

## 三、目录结构

```text
webui-mobile/
├── src/                      # React 前端（与 webui-frontend 同构）
│   ├── main.tsx              # 入口：全局错误边界 + 原生平台 JstartHttp adapter 注入
│   ├── components/           # AppErrorBoundary（antd-mobile ErrorBlock）、ProtectedRoute、TabBarLayout、PageLayout、ScanQrModal 等
│   ├── pages/                # Login / Dashboard / MemeManage / Logs / MemoryManage /
│   │                         # WeChatManage（协议监测）/ Observe（运行观测）/
│   │                         # ExpressionManage / ConnectionTest / Settings
│   ├── utils/                # flexible.ts（视口 rem 适配，替代 amfe-flexible）
│   ├── hooks/ types/         # 共享工具与类型
├── android/                  # Capacitor 生成的 Android 工程（需提交版本控制，build/ 除外）
├── capacitor.config.ts       # appId=com.jstart.mobile / appName=Jstart / webDir=dist
└── vite.config.ts            # dev 代理 + pxtorem rem 适配 + 图片压缩 + @shared 别名
```

> 注：`services/`、`utils/request.ts` 及 ConnectionTest 的 `templates` / `utils` / `hooks/useBaiduToken` 已迁至 `webui-shared/`（共享层），双端经 `@shared` 别名引用单一代码源。

## 四、构建与发布流程

### 4.1 环境要求

| 依赖 | 要求 | 备注 |
|------|------|------|
| Node | ≥ 22（Capacitor CLI 要求） | 本机经 nvm 使用 22.23.2 |
| JDK | 17+ | 本机 OpenJDK 21 |
| Android SDK | platform 36 + build-tools | 本机 `D:\Android\Sdk`，经 `android/local.properties` 的 `sdk.dir` 指定（未设置 `ANDROID_HOME` 亦可） |
| Gradle | wrapper 自动下载 | 国内已改腾讯云镜像（`services.gradle.org` SSL 校验失败） |

### 4.2 构建命令

```bash
npm run build                 # 前端构建（dist/，含图片压缩）
npx cap sync android          # 同步资源到 Android 工程
cd android
.\gradlew.bat assembleDebug   # debug APK
.\gradlew.bat assembleRelease # release APK（R8 代码裁剪 + 资源收缩，体积更小）
```

> 构建优化（与桌面端一致）：`vite-plugin-image-optimizer`（PNG/JPEG/WebP 质量 80，图标/启动图总体积缩减约 2/3）。APK 为纯离线资源内联，图片优化直接反映为 APK 体积下降。
>
> 注意：**移动端不启用 vite-plugin-compression**——Android 的 AAPT 打包时会故意剥掉 assets 中 `.gz` 扩展名并解压还原（[Capacitor issue #5844](https://github.com/ionic-team/capacitor/issues/5844)），gzip 预压缩对 APK 体积无效，APK 自身的 deflate 已对 web 资源压缩。
>
> APK 体积优化：`build.gradle` 的 release 构建已启用 `minifyEnabled true`（R8 代码裁剪，dex 从 ~8.6MB 降至 ~0.8MB）+ `shrinkResources true`（资源收缩）；Capacitor 桥 keep 规则由 capacitor-android 的 consumerProguardFiles 自动合并，无需手写。

### 4.3 版本与分发

**版本同步**：`android/app/build.gradle` 构建时从 Jstart 根目录 `pyproject.toml` 动态解析版本号——`versionName` 与后端一致（如 `0.1.0`），`versionCode` 数字编码（`0.1.0 → 100`）；前端 `__APP_VERSION__` 由 `vite.config.ts` 构建时从同一文件注入。三处（gradle / vite / pyproject）同源，改版本号不漂移。

**版本检查**：后端公开接口 `GET /api/app/version`（无需认证，单 JSON，不构成 OOM 风险），返回 `{name, version, download_url, check_enabled}`；`download_url` 可经环境变量 `WEBUI_APP_DOWNLOAD_URL` 配置，`check_enabled` 由配置项 `WEBUI_APP_VERSION_CHECK`（默认开）控制。App 内 Dashboard 顶部 `VersionCheck` 组件比对本地 APK 版本与服务器版本，服务器关闭检查时不渲染。

**release 签名**：`python scripts/generate_release_keystore.py`（跨平台）一键生成 keystore（RSA 2048 + 随机密码）与 `keystore.properties`；`android/app/build.gradle` 读取该文件配置 `signingConfigs.release`，缺失时 release 构建退化为 debug 签名（开发/CI 验证），正式分发前执行脚本并妥善备份私钥。私钥不入库（`*.jks` / `keystore.properties` 均被 `.gitignore` 忽略）。

**分发渠道**：GitHub Releases / 直链，服务器零参与（避免 OOM 风险）。发布时将 APK 上传 Releases，并把直链填入 `WEBUI_APP_DOWNLOAD_URL`（App 内 `VersionCheck` 组件在检测到新版本时直接展示下载链接）。

### 4.4 应用图标与启动屏

`scripts/generate_icons.ps1` 从 `public/For_Login.png` 生成各密度启动图标（方形/圆形/自适应前景）与启动屏（logo + 品牌渐变），变更资源后本机执行 `powershell -ExecutionPolicy Bypass -File scripts/generate_icons.ps1` 重新生成。

## 五、已知限制与注意事项

- **BrowserRouter 深链**：Capacitor 内刷新/深链无特殊处理；硬件返回键已由 `useBackButton`（`src/hooks/useBackButton.ts`）处理（可回退退栈，否则最小化 App——登录页/根路径退出），深链直达（deep link 拉起指定页面）未实现，影响低
- **Token 存储**：APK 内已迁移到 `JstartSecureStore`（Android Keystore AES/GCM），`request.ts` 通过注入的 token provider 读取；老版本 localStorage token 首次读取时懒迁移并删除。Web/开发环境仍用 localStorage。
- **WebView 兼容**：`vite.config.ts` 的 `build.target` 固定为 `chrome80`，避免输出 `||=` 等 Chrome 85+ 语法；已在 API 30 模拟器自带 WebView 83 上验证登录页/仪表盘可正常渲染。更老的 WebView 仍可能因 antd-mobile/React 19 API 缺失而降级。
- **cleartext 全局放行**：`usesCleartextTraffic="true"` 为全局策略，如后续仅需局域网 HTTP 可改用 network security config 按域名放行（更安全）
- **桌面/移动端双端分叉**：fieldConfig/fieldRenderer 等当前为独立拷贝，改动需双端同步——共享层收敛见 [三、目录结构](#三目录结构) 注

## 六、Java 平台能力层（方案 A）

> 目标：保留 Capacitor + React/TS 页面，Java 只承担“平台能力”，不承载 UI/业务规则；桥接契约集中在 `src/native/`，带版本号与 Web fallback。

### 6.1 插件清单

| 插件 | 方法 | 说明 |
|---|---|---|
| `JstartNative` | `getInfo` / `scanQr` / `openExternal` / `downloadAndInstall` | 版本信息、CameraX + ZXing 原生扫码、系统浏览器、DownloadManager 下载 APK 并拉起安装器 |
| `JstartHttp` | `request` | JSON/文本/二进制/multipart；支持 `caPem` 按请求指定 CA（自签 HTTPS）；插件层 4xx/5xx resolve，Axios adapter 转成 AxiosError 以触发 401/429 拦截器 |
| `JstartSecureStore` | `set` / `get` / `remove` / `clear` | Android Keystore AES/GCM + SharedPreferences 密文；密钥不可导出 |

Java 源码位于 `android/app/src/main/java/com/jstart/mobile/plugins/`，在 `MainActivity.onCreate` 中注册；`proguard-rules.pro` 已整体 keep。

### 6.2 TS 契约

入口：`src/native/index.ts`

- `NATIVE_API_VERSION = 1`；`getInfo()` 返回同名 `apiVersion`，Java/TS 两侧需同步递增。
- 所有方法带 Web fallback：扫码回退 `getUserMedia + jsQR`，下载回退新标签页，HTTP 回退 `fetch`，安全存储回退 localStorage（仅开发）。
- 原生环境判断统一用 `isNativePlatform()`；避免在 Web 端直接调用未实现的插件。
- 已接入：
  - `ScanQrModal`：APK 内走 `ScannerActivity`；
  - `VersionCheck`：APK 内走 `downloadAndInstall`；
  - `main.tsx`：APK 内 Axios adapter 统一走 `JstartHttp`（非 2xx 抛 AxiosError、multipart、blob、`jstart.serverCaPem` 可选 CA）；
  - `MemeManage`：APK 内走 `JstartHttp` 的 multipart 上传；
  - `tokenStore`：登录、401 清理、路由守卫、退出登录统一走安全存储（APK）或 localStorage（Web）。

### 6.3 构建与测试

```bash
cd webui-mobile
npm run build
npx cap sync android
cd android
.\gradlew.bat :app:testDebugUnitTest :app:assembleDebug
```

- JVM 单测：`MultipartBodyTest`（multipart/头注入）、`NativeArgsTest`（URL/文件名）、`NativeHttpClientTest`（本地 HTTP 服务验证 JSON/POST/401/gzip/URL 校验）、`NativeHttpClientTlsTest`（keytool 现场生成自签证书 + SSLServerSocket，验证 caPem 信任/不信任），共 13 个用例，不依赖设备。
- 构建验证：`assembleDebug` 与 `assembleRelease` 均通过；release 经 R8 后仍保留三个插件类（`JstartNativePlugin` / `JstartHttpPlugin` / `JstartSecureStorePlugin`），APK 约 2.9 MB。
- 原生集成测试（扫码、DownloadManager、Keystore）需要真机或可授权 adb 的模拟器；`app/src/androidTest/.../MainActivityPluginsTest` 验证三个本地插件注册，可用 `:app:connectedDebugAndroidTest` 执行。
- CI：`.github/workflows/android.yml` 在 path 变更时执行 `npm ci` → `npm run build` → `cap sync` → `:app:testDebugUnitTest` → `:app:assembleDebug`，并上传 debug APK。
- debug 构建产物：`android/app/build/outputs/apk/debug/app-debug.apk`。

### 6.4 安全与限制

- `android:allowBackup="false"`：避免 WebView localStorage 中的 token 进入系统备份。
- Token 默认写入 Android Keystore；只有 Keystore 不可用时才回退 localStorage（保证可登录，但失去加密收益）。
- `JstartHttp` 的 `caPem` 只对单次请求生效；Axios adapter 从 `localStorage['jstart.serverCaPem']` 读取可选 CA（自签 HTTPS），登录页“自签 HTTPS：配置 CA”可粘贴 PEM，保存后下一次请求生效；未设置时使用系统信任链，不全局信任用户 CA。
- 当前 release 仍可能在缺少 keystore 时退化为 debug 签名；正式分发前需生成 release keystore 并回归 `assembleRelease`。
- 已在 API 30 `google_apis` 模拟器（WebView 83）验证登录/仪表盘、插件注册、Keystore、原生 HTTP、Bearer 注入与 CA 弹窗；**真机复测确认扫码、下载安装、自签 HTTPS、Keystore/token 四项均正常**。

### 6.5 设备验证记录（API 30 / WebView 83 + 真机）

在 `system-images;android-30;google_apis;x86_64` 的 AVD 上完成：

| 项 | 结果 |
|---|---|
| 登录页 / 仪表盘 / TabBar | ✅ 正常渲染 |
| 三个 Java 插件注册 | ✅ `MainActivityPluginsTest` 通过 |
| `JstartSecureStore` set/get/remove | ✅ 设备端往返成功 |
| token 存储 | ✅ 登录后 localStorage 为 null，Keystore 中存在 token；重载后仍可鉴权 |
| `JstartHttp` GET/POST | ✅ 设备端请求本地测试服务成功 |
| Bearer 注入 | ✅ 假服务器日志收到 `Authorization: Bearer ...` |
| CA 配置弹窗 | ✅ 正常打开/渲染 |
| 扫码 Activity / 真机扫码 | ✅ 界面打开；真机复测扫码、权限、实际解码正常 |

> 兼容性修复：API 30 镜像自带 WebView 83 不支持 `||=`，导致白屏。已在 `vite.config.ts` 设置 `build.target: 'chrome80'` 并移除源码中的逻辑赋值运算符，随后登录/仪表盘恢复正常。
