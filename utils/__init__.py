# utils/__init__.py
"""
基础设施工具包

子模块划分：
  infra/       — 基础设施：缓存注册表、熔断器、装饰器、错误层次、日志、token 估算
  media/       — 媒体处理：图片下载、OCR/图像描述封装
  network/     — 网络工具：百度认证、Rerank、联网搜索（IQS）
  parser/      — 外部 API 解析器：bwiki MediaWiki API
  state/       — 全局可变状态域：会话上下文、缓存清理、去重、压缩历史
  text/        — 文本工具：自动黑名单、表情工具、Mermaid 渲染、文本格式化
  throttle/    — 限流与重试
"""
