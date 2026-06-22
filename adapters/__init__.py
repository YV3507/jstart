# adapters/__init__.py
"""
适配器层 — 各协议平台的实现集合。

职责：
  将外部平台（QQ、微信等）的原生事件/消息/API
  转换为基础协议抽象（base/ 包定义），使业务层与平台解耦。

当前内置适配器：
  - onebot_v11/    — QQ 机器人（OneBot V11 协议）
  - wechat/        — 微信桥接（基于 iLink SDK）

添加新平台适配器指南见 docs/dev-guide.md §四。
"""
