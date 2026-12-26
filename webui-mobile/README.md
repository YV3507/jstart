# Jstart 移动端应用（webui-mobile）

> Jstart 的移动端管理前端，最终形态为 **Android APK**（Capacitor 壳 + WebView + React/TS 页面 + Java 平台能力插件）。

## 技术栈

React 19 + TypeScript + Vite 8 + antd-mobile 5 + Capacitor 8.5 + Java 平台插件（CameraX/ZXing、原生 HttpURLConnection HTTP、Android Keystore）

## 开发

```bash
npm install
npm run dev     # 开发服务器 http://localhost:3001，Vite 代理 /api → 本地后端
```

开发环境代理目标默认为 `http://127.0.0.1:8080`，可在 `webui-mobile/.env.local` 中用
`VITE_DEV_PROXY_TARGET=http://<你的后端地址>` 覆盖（该文件已被忽略，不要提交真实生产地址或凭据）。

## 构建 APK

```bash
npm run build                    # 1. 构建前端（输出 dist/，构建时注入版本号 __APP_VERSION__）
npx cap sync android             # 2. 同步 web 资源到 Android 工程
cd android
.\gradlew.bat :app:testDebugUnitTest  # 3. JVM 契约测试（13 个用例）
.\gradlew.bat :app:assembleDebug      # 4. debug APK → app/build/outputs/apk/debug/
.\gradlew.bat :app:assembleRelease    #    release APK（需先配置签名，见 docs/webui-mobile.md）
```

> Vite `build.target` 固定为 `chrome80`，兼容较旧 Android WebView（已验证 WebView 83 可正常登录/渲染）。
> CI：`.github/workflows/android.yml` 自动执行 build + JVM tests + debug APK。

## 版本

- APK 的 `versionName` 与 Jstart 后端版本（`pyproject.toml`）**自动同步**：构建时 gradle
  动态解析，无需手动维护。
- App 内版本检查：Dashboard 顶部比对本地 APK 版本与服务器 `GET /api/app/version`，
  有新版本时提示更新；服务器可配置 `WEBUI_APP_DOWNLOAD_URL` 提供下载直链、
  `WEBUI_APP_VERSION_CHECK=false` 关闭 App 内检查。

## 服务器地址配置

APK 分发后每个用户指向自己的 Jstart 实例：**登录页输入服务器根地址**（如 `http://192.168.1.100:8080`），
自动拼接 `/webui/api` 并保存到 localStorage（`saveServerUrl`）。未配置时回退到 `VITE_API_BASE` / 相对路径。
服务器地址变更时自动清除旧 token。

APK 内 token 存储在 **Android Keystore**（`JstartSecureStore`），localStorage 只保留服务器地址；Web/开发环境仍用 localStorage。

- **扫码配置**：桌面端登录页展示服务器地址二维码，App 登录页点「扫码」调用原生 CameraX + ZXing 扫码页
  （Web/开发环境回退 `getUserMedia` + `jsQR`）。
- **自签 HTTPS**：登录页「自签 HTTPS：配置 CA」粘贴 PEM，证书只保存在本机，按请求传给原生 HTTP。
- **首启引导**：首次配置/变更服务器地址登录成功后，引导进入「连接测试」面板做连通性校验。

## 打磨功能（Phase 5）

- **硬件返回键**：可回退时退栈，否则最小化 App（`@capacitor/app`，`src/hooks/useBackButton.ts`）。
- **原生能力**：扫码、HTTP/multipart/TLS、Keystore 安全存储、APK 下载安装，见 `android/app/src/main/java/com/jstart/mobile/plugins/`。
- **应用图标/启动屏**：从 `public/For_Login.png` 生成，重新生成运行
  `powershell -ExecutionPolicy Bypass -File scripts/generate_icons.ps1`。

## 环境要求

- **Node ≥ 22**（Capacitor CLI 要求，本机经 nvm 使用 22.23.2）
- **JDK 17+**（本机 21）
- **Android SDK**（`ANDROID_HOME` 指向 SDK，本机为 `D:\Android\Sdk`）
- 国内网络：`android/gradle/wrapper/gradle-wrapper.properties` 已改用**腾讯云镜像**（`services.gradle.org` SSL 证书校验失败）

## 详细文档

架构、技术决策、发布流程与路线图见 [`docs/webui-mobile.md`](../docs/webui-mobile.md)。
