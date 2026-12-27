# 参与贡献

感谢你愿意改进 Jstart。提交 Issue 或 Pull Request 前，请先阅读本说明和[社区行为准则](CODE_OF_CONDUCT.md)。

## 开发环境

- Python 3.11.5–3.13，推荐使用 [uv](https://docs.astral.sh/uv/) 管理依赖；
- 修改 WebUI 时需要 Node.js 22+；
- 修改 Android 端时需要 JDK 21 和 Android SDK（与 `.github/workflows/android.yml` 一致）。

首次准备后端的开发和测试依赖：

```bash
uv sync --extra test --extra dev
```

如需在本地运行机器人，请复制 `.env.example` 为 `.env`，或执行 `python scripts/init_env.py`，然后按需填写自己的测试凭据。`.env`、`keystore.properties`、`*.jks` 及其他本地配置均不应提交。

## 提交前检查

后端：

```bash
uv run ruff check .
uv run python -m pytest tests/ --benchmark-skip -v --tb=short
```

桌面 WebUI：

```bash
cd webui-frontend
npm ci
npm run build
```

移动 WebUI / Android：

```bash
cd webui-mobile
npm ci
npm run build
npx cap sync android
cd android
./gradlew :app:testDebugUnitTest :app:assembleDebug
```

Windows 下将 `./gradlew` 换成 `gradlew.bat`。如果完整测试在当前平台或环境中需要额外依赖，请在 Pull Request 中说明你实际执行的测试及结果。

## Pull Request 约定

1. 从最新 `main` 创建分支，每个 PR 聚焦一个明确的问题，避免把无关重构和功能改动混在一起。
2. 修复缺陷时补充能复现原问题的回归测试；新增功能时补充相应测试，并在行为或配置发生变化时更新文档。
3. 保持现有代码风格，并确保新增代码通过 `ruff check` 与相关测试；不要为了让检查通过而关闭或弱化已有测试。
4. 在 PR 描述中说明变更内容、验证方式和关联的 Issue。
5. 合并前请保持提交历史清晰；审阅意见处理后请重新请求审阅。

## 隐私与密钥

公开仓库中的 Issue、PR、测试、文档和截图都可能被所有人长期看到。提交前请务必确认：

- 不包含真实 API Key、token、密码、cookie、私钥或签名文件；
- 不包含真实 QQ 号、群号、微信 `wxid`/openid、QQBot openid、聊天记录、日志原文或其他个人数据；
- 测试中请使用明显的假值，例如 `123456789`、`wx_test_user`、`TEST_USER_OPENID_0000000000000000000001`，并在粘贴日志前进行脱敏。

发现安全问题**不要**公开提交 Issue，请按照 [SECURITY.md](SECURITY.md) 私下报告。

## 第三方许可清单

修改前后端生产依赖或 Android 原生依赖后，请重新生成并提交第三方许可清单。完整命令见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)；核心步骤是先在 `webui-frontend`、`webui-mobile` 执行 `npm ci`，再运行 `python scripts/generate_third_party_notices.py`。Android 原生依赖发生变化时，先运行 `python scripts/refresh_android_third_party_dependencies.py`（需要 JDK 21、Android SDK 和 Gradle 缓存）。前端 `dist/` 为入仓构建产物，更新依赖或清单后请重新构建。

## 依赖更新

Dependabot 配置位于 [.github/dependabot.yml](.github/dependabot.yml)：当前对 UV、桌面端/移动端/共享 npm 工作区、Android Gradle 与 GitHub Actions 启用安全更新分组，并通过 `open-pull-requests-limit: 0` 关闭常规版本更新 PR。依赖版本变化后，请按上一节刷新许可清单；涉及生产依赖的前端更新还需要重建并提交 `webui-frontend/dist/`。

## 许可证

本项目采用 [Apache License 2.0](LICENSE)。你提交到本项目的贡献将按同一许可证授权（遵循 Apache License 2.0 第 5 条）；本项目不要求单独签署贡献者许可协议。提交前请确认你有权按该许可证提供你的贡献。
