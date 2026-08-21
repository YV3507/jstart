# core/__init__.py
"""
核心引擎包

包含模块：
  application.py     — 应用生命周期管理（8 阶段启动流程）
  config_view.py     — ConfigView 依赖注入中枢
  dispatcher.py      — 事件注册中心
  event_bindings.py  — NoneBot 绑定薄层（唯一依赖 NoneBot 的模块）
  init_modules.py    — 服务初始化注册逻辑
  services/          — 业务服务层（LLM、记忆、Agent、OCR、审核、表情包等）
  tools/             — Agent 工具注册表（8 个内置工具；2026-08 将 oni_rag_search 并入 query_oni_wiki）
"""
