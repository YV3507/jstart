"""
Prometheus 指标暴露模块

提供统一的 Prometheus 指标注册和更新接口，供各模块埋点。
通过 webui/api/metrics.py 的 /metrics 端点暴露，供 Prometheus 抓取。

暴露的指标：
  - jstart_cb_info{name, state}          — 熔断器当前状态（CLOSED/OPEN/HALF_OPEN）
  - jstart_cb_failures_total{name}       — 熔断器累计失败次数
  - jstart_cb_successes_total{name}      — 熔断器累计成功次数
  - jstart_cache_hit_rate                — LLM 缓存命中率（百分比 0~100）
  - jstart_cache_requests_total          — LLM 缓存总请求数
  - jstart_pipeline_duration_seconds{step} — 管线各步骤处理耗时（直方图）

关联文档：
  - 熔断器实现：utils/infra/circuit_breaker.py
  - LLM 缓存追踪：utils/state/cache_usage.py
  - 指标 HTTP 端点：webui/api/metrics.py
"""

from prometheus_client import Counter, Gauge, Histogram, generate_latest, REGISTRY
from utils.infra.logger import logger

# ═══════════════════════════════════════════════════════════════════
# 1. 熔断器指标
# ═══════════════════════════════════════════════════════════════════

# 状态码映射：CLOSED=0, HALF_OPEN=1, OPEN=2，方便 PromQL 数值运算
_CB_STATE_MAP = {"closed": 0, "half_open": 1, "open": 2}

jstart_cb_info = Gauge(
    "jstart_cb_info",
    "Circuit breaker current state (0=CLOSED, 1=HALF_OPEN, 2=OPEN)",
    ["name"],
)
"""熔断器状态 Gauge：按 name 标签区分，值为数值状态码。"""

jstart_cb_failures_total = Counter(
    "jstart_cb_failures_total",
    "Total number of circuit breaker failures",
    ["name"],
)
"""熔断器累计失败次数 Counter：按 name 标签区分。"""

jstart_cb_successes_total = Counter(
    "jstart_cb_successes_total",
    "Total number of circuit breaker successes",
    ["name"],
)
"""熔断器累计成功次数 Counter：按 name 标签区分。"""

# ═══════════════════════════════════════════════════════════════════
# 2. LLM 缓存指标
# ═══════════════════════════════════════════════════════════════════

jstart_cache_hit_rate = Gauge(
    "jstart_cache_hit_rate",
    "LLM cache hit rate (0.0 ~ 100.0)",
)
"""LLM 缓存命中率（百分比），从 cache_usage.tracker 读取。"""

jstart_cache_requests_total = Counter(
    "jstart_cache_requests_total",
    "Total number of LLM cache requests",
)
"""LLM 缓存总请求数。"""

# ═══════════════════════════════════════════════════════════════════
# 3. 管线延迟指标（供 pipeline/manager.py 埋点）
# ═══════════════════════════════════════════════════════════════════

jstart_pipeline_duration_seconds = Histogram(
    "jstart_pipeline_duration_seconds",
    "Pipeline step processing duration in seconds",
    ["step"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, float("inf")),
)
"""管线各步骤处理耗时直方图。label 'step' 取步骤名称（如 'audit', 'image_processing', 'reply_generation'）。"""


# ═══════════════════════════════════════════════════════════════════
# 4. Prometheus 文本格式序列化
# ═══════════════════════════════════════════════════════════════════

def _update_cache_metrics():
    """从 cache_usage.tracker 读取数据并更新 Prometheus 指标。

    由 metrics_update_loop 周期调用，或由 /metrics 端点响应前调用。
    """
    from utils.state.cache_usage import tracker
    jstart_cache_hit_rate.set(tracker.hit_rate)


def _update_cb_metrics():
    """从熔断器全局注册表读取数据并更新 Prometheus 指标。

    由 metrics_update_loop 周期调用，或由 /metrics 端点响应前调用。
    """
    from utils.infra.circuit_breaker import get_breakers
    breakers = get_breakers()
    for name, cb in breakers.items():
        stats = cb.get_stats()
        jstart_cb_info.labels(name=name).set(_CB_STATE_MAP.get(stats["state"], -1))
        # Counter 只增不减，每次更新时补偿到当前值
        diff_fail = stats["total_failures"] - _get_counter_value(jstart_cb_failures_total, name)
        if diff_fail > 0:
            jstart_cb_failures_total.labels(name=name).inc(diff_fail)
        diff_succ = stats["total_successes"] - _get_counter_value(jstart_cb_successes_total, name)
        if diff_succ > 0:
            jstart_cb_successes_total.labels(name=name).inc(diff_succ)


def _get_counter_value(counter: Counter, label_value: str) -> int:
    """获取 Counter 的当前值（通过遍历 REGISTRY 样本）。"""
    for metric_family in REGISTRY.collect():
        if metric_family.name == counter._name:
            for sample in metric_family.samples:
                # Counter 样本后缀 _total
                if sample.labels.get("name") == label_value:
                    return int(sample.value)
    return 0


def update_metrics():
    """更新所有 Prometheus 指标到最新状态。

    在 /metrics 端点响应前调用，确保指标反映当前最新值。
    """
    try:
        _update_cache_metrics()
        _update_cb_metrics()
    except Exception as e:
        logger.warning(f"更新 Prometheus 指标失败: {e}")


def generate_metrics() -> str:
    """生成 Prometheus 文本格式的指标输出。

    先刷新指标数据，再序列化。
    """
    update_metrics()
    return generate_latest(REGISTRY).decode("utf-8")
