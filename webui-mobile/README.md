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
npm run build                    # 1. 构建前端（输出 dist/）
npx cap sync android             # 2. 同步 web 资源到 Android 工程
cd android
.\gradlew.bat assembleDebug      # 3. debug APK → app/build/outputs/apk/debug/
.\gradlew.bat assembleRelease    #    release APK（需先配置签名，见 docs/webui-mobile.md）
```

## 服务器地址配置

APK 分发后每个用户指向自己的 Jstart 实例：**登录页输入服务器根地址**（如 `http://192.168.1.100:8080`），
自动拼接 `/webui/api` 并保存到 localStorage（`saveServerUrl`）。未配置时回退到 `VITE_API_BASE` / 相对路径。
服务器地址变更时自动清除旧 token。

## 环境要求

- **Node ≥ 22**（Capacitor CLI 要求，本机经 nvm 使用 22.23.2）
- **JDK 17+**（本机 21）
- **Android SDK**（`ANDROID_HOME` 指向 SDK，本机为 `D:\Android\Sdk`）
- 国内网络：`android/gradle/wrapper/gradle-wrapper.properties` 已改用**腾讯云镜像**（`services.gradle.org` SSL 证书校验失败）

## 详细文档

架构、技术决策、发布流程与路线图见 [`docs/webui-mobile.md`](../docs/webui-mobile.md)。
