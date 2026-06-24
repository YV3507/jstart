"""
Prometheus 指标暴露端点

在 GET /api/metrics 提供 Prometheus 文本格式的指标数据，供 Prometheus
Server 抓取。无认证要求（指标不包含敏感信息）。

暴露的指标清单详见 utils/infra/metrics.py。

关联文档：
  - 指标定义与埋点：utils/infra/metrics.py
  - 架构说明：docs/archive/adr/0011-resilience-engineering.md
"""

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

from utils.infra.metrics import generate_metrics

router = APIRouter()


@router.get("/metrics", response_class=PlainTextResponse)
async def get_metrics():
    """返回 Prometheus 文本格式的指标数据。"""
    return generate_metrics()
