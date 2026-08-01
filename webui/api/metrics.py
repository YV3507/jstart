"""
Prometheus 指标暴露端点

在 GET /api/metrics 提供 Prometheus 文本格式的指标数据，供 Prometheus
Server 抓取。受 verify_admin 认证保护（指标不含敏感信息，但仍需防止外部扫描）。

暴露的指标清单详见 utils/infra/metrics.py。

关联文档：
  - 指标定义与埋点：utils/infra/metrics.py
  - 架构说明：docs/archive/adr/0011-resilience-engineering.md
"""

from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse

from utils.infra.metrics import generate_metrics
from webui.api.auth import verify_admin

router = APIRouter()

# 注意：/metrics 端点被 verify_admin 保护以防止外部扫描。
# 如果需要在 Prometheus Server 环境中使用，请确保 Prometheus 内网访问或
# 在反向代理层配置 basic auth 绕过此认证。

@router.get("/metrics", response_class=PlainTextResponse, dependencies=[Depends(verify_admin)])
async def get_metrics():
    """返回 Prometheus 文本格式的指标数据。"""
    return generate_metrics()
