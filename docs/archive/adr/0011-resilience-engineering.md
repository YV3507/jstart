# ADR-0011: 弹性工程模式

- **Date**: 2026-06-22
- **Status**: Accepted
- **Deciders**: Jstart Team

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

熔断器通过 `@cb` 装饰器使用，对应外部服务各一个实例（`chromadb_cb`、`dashscope_cb` 等）。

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

## Consequences

### 正向影响

1. **级联故障防护**：熔断器在外服务故障时快速失败，避免请求堆积。
2. **配额节约**：`NonRetryableError` 避免了对确定性错误的无效重试（如审核失败重试只会再次消耗审核配额）。
3. **错误分类清晰**：调用方可根据异常类型采取不同策略——`CircuitBreakerOpenError` 可提示稍后再试，`NonRetryableError` 可直接展示错误信息。
4. **错误集中管理**：新增外部服务时，只需在 `errors.py` 中添加异常类并选择合适的父类。

### 负向影响

1. **内存开销**：滑动窗口限流和熔断器需要在内存维护时间戳队列，大量用户并发时占用内存。
2. **熔断粒度**：每个外部服务一个熔断器实例，但同一个 API 的不同端点（如百度 OCR 和百度审核）共享同一网络出口，理论上一个端点故障应影响另一个——当前未做共享熔断。
3. **无法持久化**：熔断器/限流状态在进程重启后丢失，但这对 Jstart 的可接受重启时间来说不是问题。

## Related

- `utils/infra/errors.py` — 统一错误层次
- `utils/infra/circuit_breaker.py` — 熔断器实现
- `utils/throttle/throttle.py` — 限流与重试
- `utils/throttle/__init__.py` — `common_retry`、`common_retry_with_5xx`
- `pipeline/parser.py` — 请求合并示例
