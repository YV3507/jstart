# TODO

> **维护说明**：已完成事项已从本文档移除（历史见 git 提交历史与 `docs/archive/`）。

## 一、Numen Proxy — Minecraft AI 代理入口（未实施）

为 Minecraft Numen Mod 提供 OpenAI 兼容的 LLM 代理端点，Jstart 作为中间层完成**认证 → 限流 → 记忆注入 → 上游透传**。
完整设计方案（配置字段 / TokenBucket 限流 / Session 级记忆去重 / SSE 流式透传 / 文件清单与实施步骤）已归档至
[docs/archive/numen-proxy-design.md](archive/numen-proxy-design.md)，排期实施时从归档提取。

---

## 二、NapCat WebUI 借鉴 — P4 待办与决策记录

> **结论先行**：不迁移 HeroUI / Redux / Tailwind，仅借鉴"可独立抽取的组件 + 工程化模式"，
> 全部与现有 Ant Design + 后端驱动配置（`/api/config/` sections/items）体系兼容。

### 2.1 P4 — 其他可借鉴（按需，暂不排期）

| 要素 | 参考 | 说明 |
|------|------|------|
| 镜像源选择器 | [mirror_selector_modal.tsx](https://github.com/NapNeko/NapCatQQ/blob/main/packages/napcat-webui-frontend/src/components/mirror_selector_modal.tsx) | APK 分发 / 依赖下载 / LLM provider 切换场景 |
| 富文本聊天输入 | [chat_input/](https://github.com/NapNeko/NapCatQQ/tree/main/packages/napcat-webui-frontend/src/components/chat_input)（Quill + 9 种插入组件 + 自定义 blot） | 仅当需要聊天消息管理界面时再考虑 |

### 2.2 明确不借鉴（决策记录）

| 特性 | 排除原因 |
|------|----------|
| HeroUI 整套组件库 | 与 AntD 体系重复，迁移成本 > 收益 |
| Redux Toolkit | 仅设置页做事务化钩子即可，不引入全局状态管理 |
| QQ 扫码登录全流程 | NapCat 扫腾讯 QQ 码（机器人账号体系），本项目是"扫桌面端 WebUI 二维码"，仅参考其轮询状态机 / 二维码过期刷新 |
| typebox / zod 双轨校验 | 本项目后端 pydantic 已承担运行时校验 |
| @dnd-kit 拖拽排序 | 无强需求场景（表情包排序当前用普通列表即可） |
