# ADR-0002: 伪 QQ 映射（微信桥接）

- **Date**: 2026-03-01
- **Last reviewed**: 2026-07-14
- **Status**: Superseded（2026-11-13 起身份统一为命名空间字符串 `wechat:u:<wxid>`，伪 QQ 仅保留展示/兼容）
- **Deciders**: Jstart Team

## Context

微信用户 ID 格式与 QQ 号不同，但核心业务代码基于 QQ 号设计。

## Decision

微信 user_id → hash(wechat_fake_qq_base + hash_offset)。

> **已被取代（2026-11-13）**：平台前缀身份层落地后，业务层身份统一为 `wechat:u:<wx_user_id>`（见 `base/identity.py`），伪 QQ 映射仅保留展示与旧数据兼容。

- **零改动**：无需修改权限、记忆、限流等业务代码
- **可逆**：映射稳定且可追溯
- **冲突避免**：使用 800000000 开始的号段远离真实 QQ 号

## Consequences

- 映射后的伪 QQ 号需手动加入 `ALLOWED_FRIEND_IDS`，增加了一步配置工作
- 核心业务层无需感知微信适配器的存在，保持协议透明
- 同一微信用户在不同会话中的身份一致，不影响记忆和权限系统
