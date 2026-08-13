# utils/infra/__init__.py
"""
基础设施模块 — 缓存管理 / 熔断器 / 装饰器 / 异常体系 / 日志

包含：
  cache_registry   — 缓存清理注册表（热重载入口）
  circuit_breaker  — 熔断器
  decorators       — 命令装饰器与权限检查
  errors           — 统一业务异常层次
  logger           — 全局日志配置
  metrics          — Prometheus 指标
  permissions      — 名单判定纯函数
  savings          — Token 节省量核算
  token_counter    — 本地 token 估算

导入示例：
    from utils.infra.logger import logger
    from utils.infra.errors import RateLimitExceeded
"""
