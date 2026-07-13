# ADR-0002: 伪 QQ 映射（微信桥接）

- **Date**: 2024-09-01
- **Last reviewed**: 2026-07-14
- **Status**: Accepted
- **Deciders**: Jstart Team

## Context

微信用户 ID 格式与 QQ 号不同，但核心业务代码基于 QQ 号设计。

## Decision

微信 user_id → hash(wechat_fake_qq_base + hash_offset)。

- **零改动**：无需修改权限、记忆、限流等业务代码
- **可逆**：映射稳定且可追溯
- **冲突避免**：使用 800000000 开始的号段远离真实 QQ 号

## Consequences

- 映射后的伪 QQ 号需手动加入 `ALLOWED_FRIEND_IDS`，增加了一步配置工作
- 核心业务层无需感知微信适配器的存在，保持协议透明
- 同一微信用户在不同会话中的身份一致，不影响记忆和权限系统
