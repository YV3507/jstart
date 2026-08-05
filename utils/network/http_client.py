# utils/network/http_client.py
"""
HTTP 客户端统一封装（P2 ⑤）。

收敛全项目散落的裸 `httpx.AsyncClient` 构造（24 处），统一：
- 默认超时：语义化常量替代散落魔数（5/10/15/30）
- 连接池限制（limits）与请求头注入的统一入口
- 客户端创建日志

重试不在此层重复实现：各调用方已通过
`utils.throttle::common_retry_with_5xx` / 熔断器统一处理，
客户端层保持单一职责（构造 + 日志）。
"""

from typing import Any

import httpx

from utils.infra.logger import logger

# ── 语义化超时常量（统一散落的魔数 5/10/15/30） ──────────────
FAST_TIMEOUT: float = 5.0      # 轻量探测/鉴权（百度 token、审核）
DEFAULT_TIMEOUT: float = 10.0  # 一般 API 请求
MEDIUM_TIMEOUT: float = 15.0   # 带重定向的 BWiki API 请求
SLOW_TIMEOUT: float = 30.0     # 重负载（向量嵌入等）


def build_async_client(
    *,
    timeout: float | httpx.Timeout | None = None,
    follow_redirects: bool = False,
    limits: httpx.Limits | None = None,
    headers: dict[str, str] | None = None,
    **kwargs: Any,
) -> httpx.AsyncClient:
    """构造统一配置的 `httpx.AsyncClient`。

    Args:
        timeout: 请求超时秒数，默认 `DEFAULT_TIMEOUT`（10s）
        follow_redirects: 是否跟随重定向，默认 False（与 httpx 一致）
        limits: 连接池限制（`httpx.Limits`）
        headers: 附加默认请求头
        **kwargs: 透传给 `httpx.AsyncClient` 的其余参数

    Returns:
        配置完毕的 `httpx.AsyncClient`。调用方通过
        `async with build_async_client(...) as client:` 管理生命周期。
    """
    if timeout is None:
        timeout = DEFAULT_TIMEOUT
    logger.debug(
        f"创建 HTTP 客户端 (timeout={timeout!r}, "
        f"follow_redirects={follow_redirects})"
    )
    client_kwargs: dict[str, Any] = {
        "timeout": timeout,
        "follow_redirects": follow_redirects,
        "headers": headers,
    }
    # httpx 0.28 的 limits 形参非可选：仅当调用方显式传入时才透传，
    # 否则省略让 httpx 使用默认连接池限制（类型检查器无法接受 None）
    if limits is not None:
        client_kwargs["limits"] = limits
    return httpx.AsyncClient(**client_kwargs, **kwargs)
