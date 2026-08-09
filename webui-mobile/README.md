# Jstart 移动端应用（webui-mobile）

> Jstart 的移动端管理前端。当前以 React Web 形式开发，最终形态为 **Android APK**（经 Capacitor 打包分发，非网站形式）。

## 技术栈

React 19 + TypeScript + Vite 8 + antd-mobile 5 + Capacitor

## 开发

```bash
npm install
npm run dev     # 开发服务器 http://localhost:3001，Vite 代理 /api → 远程后端
```

开发环境代理目标在 `vite.config.ts` 中配置（当前为 `http://127.0.0.1:8080`）。

## 构建 APK

```bash
npm run build                    # 1. 构建前端（输出 dist/，构建时注入版本号 __APP_VERSION__）
npx cap sync android             # 2. 同步 web 资源到 Android 工程
cd android
.\gradlew.bat assembleDebug      # 3. debug APK → app/build/outputs/apk/debug/
.\gradlew.bat assembleRelease    #    release APK（需先配置签名，见 docs/webui-mobile.md）
```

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

- **扫码配置**：桌面端登录页展示服务器地址二维码，App 登录页点「扫码」对准二维码即可
  自动填入地址（`getUserMedia` + `jsQR`，首次使用会申请相机权限）。
- **首启引导**：首次配置/变更服务器地址登录成功后，引导进入「连接测试」面板做连通性校验。

## 打磨功能（Phase 5）

- **硬件返回键**：可回退时退栈，否则最小化 App（`@capacitor/app`，`src/hooks/useBackButton.ts`）。
- **应用图标/启动屏**：从 `public/For_Login.png` 生成，重新生成运行
  `powershell -ExecutionPolicy Bypass -File scripts/generate_icons.ps1`。

## 环境要求

- **Node ≥ 22**（Capacitor CLI 要求，本机经 nvm 使用 22.23.2）
- **JDK 17+**（本机 21）
- **Android SDK**（`ANDROID_HOME` 指向 SDK，本机为 `D:\Android\Sdk`）
- 国内网络：`android/gradle/wrapper/gradle-wrapper.properties` 已改用**腾讯云镜像**（`services.gradle.org` SSL 证书校验失败）

## 详细文档

架构、技术决策、发布流程与路线图见 [`docs/webui-mobile.md`](../docs/webui-mobile.md)。
