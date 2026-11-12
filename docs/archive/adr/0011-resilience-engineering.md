# ADR-0011: 弹性工程模式

- **Date**: 2026-06-22
- **Last reviewed**: 2026-07-14
- **Status**: Accepted
- **Deciders**: Jstart Team

> **修订（2026-09-15，[ADR-0019](0019-context-paradigm-and-plugin-tree.md)）**：**状态归属调整**：限流计数、熔断器状态等属于「界内」内存状态，迁移后由组件 effect 承担（`cache_registry` 不再是唯一清理路径，`0011:80` 的表述随之放宽）；`get_or_create_cb()` 式「首次调用隐式创建全局对象」与单源/显式 provide 原则存在张力（推断），迁移时应收敛为显式注册。错误层次、重试与指标口径**不变**。


## Context

Jstart 依赖多个外部服务（LLM API、百度 OCR/审核、ChromaDB、Mermaid 渲染、网页搜索等），这些服务可能因网络波动、配额耗尽、服务故障等原因失败。早期代码在各模块中分散处理错误（有的 try-except 吞异常，有的往外抛），缺少统一的弹性策略：

1. **级联故障**：下游服务超时可能导致上游请求堆积，最终 OOM。
2. **无效重试**：审核失败、参数错误等确定性错误本不应重试，但统一的 retry 装饰器会消耗配额。
3. **错误分类缺失**：调用方无法区分"服务不存在"、"限流了"、"参数错了"——一律 `Exception`。

## Decision

### 一、统一错误层次结构

所有业务异常集中在 `utils/infra/errors.py` 定义：

```
JstartError                     ← 所有业务异常的根
├── ServiceError                ← 服务相关错误
│   └── ServiceNotFoundError    ← 服务未注册（ServiceRegistry 使用）
├── RateLimitError              ← 限流相关
│   └── RateLimitExceeded       ← 全局 API 限流触发
├── CircuitBreakerError         ← 熔断器相关
│   └── CircuitBreakerOpenError ← 熔断器打开，请求被拒绝
├── NonRetryableError           ← 不可重试的错误
│   ├── BaiduAuditFailureError  ← 百度审核失败（282107）
│   ├── BaiduImageInvalidError  ← 图片格式错误（216200-216202）
│   ├── BaiduPermissionError    ← 权限/配额不足（6, 17, ...）
│   └── BaiduParamError         ← 参数错误（3, 216100, ...）
└── ConfigError                 ← 配置相关错误
```

### 二、熔断器

当对外部服务的连续失败次数超过阈值时，打开熔断器快速失败，避免请求堆积。

**状态机**：

```
CLOSED ──(连续失败 ≥ threshold)──→ OPEN
OPEN   ──(冷却期满)──────────────→ HALF_OPEN
HALF_OPEN ──(探测成功)──────────→ CLOSED
HALF_OPEN ──(探测失败)──────────→ OPEN
```

**关键参数**：
- `threshold`: 默认 3 次（滑动窗口）
- `window`: 默认 60 秒（失败计数窗口）
- `cooldown`: 默认 30 秒（熔断后冷却时间）

**共享熔断器策略（Shared Circuit Breaker）**：

同一外部服务的不同端点共享同一熔断器实例，通过 `BAIDU_CB_NAME = "baidu"` 常量标识：

| 服务 | 端点 | 熔断器名 | 实现文件 |
|------|------|----------|----------|
| 百度云 | OCR / 内容审核 / 图像描述 | `baidu`（共享） | `core/services/ocr.py`, `core/services/audit.py`, `utils/media/image_caption/baidu.py` |
| ChromaDB | 添加/检索/统计 | `chromadb`（独立） | `memory/chroma_backend.py` |
| DashScope | 嵌入向量 | `dashscope`（独立） | `memory/chroma_backend.py` |
| DashScope | Rerank 重排序 | `rerank`（独立） | `utils/network/rerank.py` |

共享熔断器原理：当百度 OCR 连续 5 次失败 → 熔断器进入 OPEN 状态 → 审核服务和图像描述服务的下一次调用也会被快速拒绝（无需等待各自的超时），整个百度 API 调用链同步冷却，冷却 60s 后半开探测恢复。

熔断器通过 `@cb` 装饰器（同步）或 `cb.async_call()`（异步）使用。共享熔断器通过 `get_or_create_cb(BAIDU_CB_NAME, ...)` 获取，首次调用自动创建，后续复用已有实例。

### 三、限流

两层级限流，基于内存滑动窗口：

| 层级 | 作用域 | 配置字段 | 豁免 |
|------|--------|----------|------|
| 用户级 | 每个 user_id 独立计数 | `ratelimit_max_requests` / `ratelimit_window` | `admin_ratelimit_exemption` |
| 全局 | 所有请求共享 | `global_ratelimit_requests` / `global_ratelimit_window` | `global_ratelimit_enable` |

限流状态注册在 `cache_registry` 中，热重载时自动清理。

### 四、智能重试

使用 `tenacity` 库，但排除确定性错误：

```python
@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=10),
    retry=retry_if_not_exception_type(NonRetryableError),
)
```

`common_retry` 和 `common_retry_with_5xx` 两个预配置的重试包装器供各模块直接使用。

### 五、请求合并（Deduplication）

在 `pipeline/parser.py` 中，对相同 `message_id` 的并发 `get_msg` 调用进行请求合并——第一个请求发起后，后续相同 ID 的请求等待同一个 Future 完成，避免重复 API 调用。

### 六、Prometheus 指标暴露

提供 Prometheus 格式的运行时指标，供 Prometheus Server 抓取和 Grafana 可视化。

**暴露指标**：

| 指标名 | 类型 | 标签 | 来源 |
|--------|------|------|------|
| `jstart_cb_info` | Gauge | `name` | 熔断器状态（0=CLOSED, 1=HALF_OPEN, 2=OPEN） |
| `jstart_cb_failures_total` | Counter | `name` | 熔断器累计失败次数 |
| `jstart_cb_successes_total` | Counter | `name` | 熔断器累计成功次数 |
| `jstart_cache_hit_rate` | Gauge | 无 | LLM 缓存命中率（0~100%） |
| `jstart_cache_requests_total` | Counter | 无 | LLM 缓存总请求数 |
| `jstart_pipeline_duration_seconds` | Histogram | `step` | 管线各步骤处理耗时 |

**端点**：`GET /api/metrics`（无认证，Prometheus 原生格式）

**设计原则**：
- 熔断器指标通过 `get_all_cb_stats()` 注册表拉取，新增熔断器自动纳入
- 缓存指标从 `cache_usage.tracker` 单例读取
- 管线延迟通过 `_timed_step()` 辅助函数在 `MessageContext` 各步骤方法中自动埋点
- 所有指标在 `/metrics` 响应前通过 `update_metrics()` 刷新，确保反映最新状态

## Consequences

### 正向影响

1. **级联故障防护**：熔断器在外服务故障时快速失败，避免请求堆积。
2. **配额节约**：`NonRetryableError` 避免了对确定性错误的无效重试（如审核失败重试只会再次消耗审核配额）。
3. **错误分类清晰**：调用方可根据异常类型采取不同策略——`CircuitBreakerOpenError` 可提示稍后再试，`NonRetryableError` 可直接展示错误信息。
4. **错误集中管理**：新增外部服务时，只需在 `errors.py` 中添加异常类并选择合适的父类。

### 负向影响

1. **内存开销**：滑动窗口限流和熔断器需要在内存维护时间戳队列，大量用户并发时占用内存。
2. **无法持久化**：熔断器/限流状态在进程重启后丢失，但这对 Jstart 的可接受重启时间来说不是问题。

## Related

- `utils/infra/errors.py` — 统一错误层次
- `utils/infra/circuit_breaker.py` — 熔断器实现（含 `BAIDU_CB_NAME` 共享熔断器常量）
- `utils/infra/metrics.py` — Prometheus 指标定义与生成
- `webui/api/metrics.py` — `/metrics` HTTP 端点
- `pipeline/message_context.py` — 管线步骤计时埋点（`_timed_step()`）
- `utils/throttle/throttle.py` — 限流与重试
- `utils/throttle/__init__.py` — `common_retry`、`common_retry_with_5xx`
- `pipeline/parser.py` — 请求合并示例

## Updates

| Date | Change |
|------|--------|
| 2026-06-22 | 初始采纳 |
| 2026-07-28 | 确认 dashscope/rerank 共享熔断器实现与文档一致 |
