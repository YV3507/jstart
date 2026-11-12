# utils/wiki_http.py
"""Wiki HTTP 客户端工厂 —— 站点无关，按需启用 TLS 指纹模拟。

背景：wiki.gg 等站点对**普通 HTTP 客户端**（httpx）返回 Cloudflare 拦截页
（HTTP 403 + "Blocked - wiki.gg"），但对 *某些* TLS 指纹放行——实测
`curl_cffi` 的 `impersonate="chrome"` / `"safari17_0"` 可拿到 200，而
`"chrome124"` / `"chrome120"` 仍被拦截。指纹是否放行由站点策略决定且会变化，
因此这里做**指纹轮询**而不是写死一个。

设计约束：
  - 同一站点可能出现"api.php 可直连、页面通道被拦"（见 core/tools/fetch_url.py
    的 _MEDIAWIKI_HOST_SUFFIXES 注释），所以指纹是**按站点**声明的能力，
    不是全局开关；
  - 未声明 impersonate 的站点（如 bwiki）走原有 httpx 路径，行为与历史一致，
    也保证既有测试对 ``httpx.AsyncClient`` 的 patch 继续有效；
  - curl_cffi 缺失时静默降级为 httpx：能连就连，不能连由调用方按"不确定"处理。

指纹有效性由**预热请求**判定：预热被拦（403/503）即换下一个指纹，全部失败才
降级为普通客户端。预热同时为后续请求取得 Cloudflare cookie。
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any

from utils.infra.logger import logger

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Iterable

try:  # pragma: no cover - 取决于运行环境是否装了 curl_cffi
    from curl_cffi.requests import AsyncSession as CurlSession

    HAS_CURL_CFFI = True
except ImportError:  # pragma: no cover
    CurlSession = None  # type: ignore[assignment]
    HAS_CURL_CFFI = False

# TLS 指纹轮询列表（按实测放行概率排序）
#
# 顺序有讲究：`chrome`（curl_cffi 默认最新 chrome 指纹）实测对 wiki.gg 放行，
# 而 `chrome124` / `chrome120` 会被 Cloudflare 拦截。带版本号的指纹保留在后，
# 供其它站点命中。
IMPERSONATE_FALLBACKS: tuple[str, ...] = (
    "chrome",
    "safari17_0",
    "chrome124",
    "chrome120",
)

# 预热被拦时的判定：这些状态码说明指纹未被站点接受
_BLOCKED_STATUS = frozenset({401, 403, 405, 406, 429, 503})

_WARMUP_TIMEOUT = 8.0

_BROWSER_HEADERS: dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}


def impersonate_supported() -> bool:
    """当前环境是否具备 TLS 指纹模拟能力（curl_cffi 可用）。"""
    return HAS_CURL_CFFI


async def _fingerprint_passes(
    session: Any, warmup_url: str, headers: dict[str, str], timeout: float
) -> bool:
    """指纹预热：先取站点根以取得 Cloudflare cookie，并判定该指纹是否被拦。

    预热的**状态码**是判断指纹是否可用的证据（403/503 = 被前置防线拦下）；
    探测本身抛异常（网络抖动/DNS）则不作结论，倾向于放行该指纹——避免因为
    一次探测失败而跳过本可用的指纹。

    Returns:
        True 表示该指纹未被拦（可以继续用它发主请求）。
    """
    if not warmup_url:
        return True
    try:
        resp = await session.get(
            warmup_url, headers=headers, timeout=timeout, allow_redirects=False
        )
    except Exception as e:  # 探测失败不作为"被拦"证据
        logger.debug(f"[WikiHTTP] 预热异常（不据此判定）: {e}")
        return True
    status = getattr(resp, "status_code", 0)
    if status in _BLOCKED_STATUS:
        logger.debug(f"[WikiHTTP] 预热被拦 (HTTP {status}): {warmup_url}")
        return False
    return True


@contextlib.asynccontextmanager
async def wiki_client(
    *,
    impersonate: Iterable[str] | None = None,
    warmup_url: str = "",
    timeout: float = 20.0,
    follow_redirects: bool = True,
    headers: dict[str, str] | None = None,
    extra: dict[str, Any] | None = None,
    attempts_per_fingerprint: int = 2,
) -> AsyncIterator[Any]:
    """产出可用的 HTTP 客户端（``.get(url, params=..., headers=...)`` 接口）。

    Args:
        impersonate: 需要 TLS 指纹模拟时给出候选指纹（按序尝试）；None/空 表示
            使用普通 httpx 客户端（历史行为）。
        warmup_url: 预热地址（站点根）。预热被拦则该指纹判定为不可用，换下一个。
        timeout: 单次请求超时（秒）。
        follow_redirects: 是否自动跟随重定向。
        headers: 覆盖默认浏览器头。
        extra: 透传给 curl_cffi 会话的额外关键字参数（如 proxy）。
        attempts_per_fingerprint: 每个指纹的尝试次数。Cloudflare 的放行带随机性
            （同一指纹时通时拦），重试能提高实际可用率。

    Yields:
        httpx.AsyncClient 或 curl_cffi AsyncSession；两者的 ``get`` 在
        ``status_code`` / ``text`` / ``json()`` 上接口一致，调用方无需分支。
    """
    candidates = [c for c in (impersonate or ()) if c]
    merged = {**_BROWSER_HEADERS, **(headers or {})}

    if candidates and HAS_CURL_CFFI:
        for imp in candidates:
            for attempt in range(max(1, attempts_per_fingerprint)):
                session = None
                try:
                    session = CurlSession(impersonate=imp, **(extra or {}))  # type: ignore[misc]
                except Exception as e:  # 构造失败即换下一个指纹
                    logger.debug(f"[WikiHTTP] 构造会话失败 impersonate={imp}: {e}")
                    break
                try:
                    if not await _fingerprint_passes(
                        session, warmup_url, merged, _WARMUP_TIMEOUT
                    ):
                        break  # 该指纹被拦，无需重试同一指纹
                    logger.debug(
                        f"[WikiHTTP] 使用 TLS 指纹 impersonate={imp}（第 {attempt + 1} 次尝试）"
                    )
                    yield session
                    return
                finally:
                    with contextlib.suppress(Exception):
                        await session.close()
        logger.warning(
            f"[WikiHTTP] TLS 指纹全部不可用 {list(candidates)}，降级为普通客户端"
        )

    # 普通路径（无指纹需求，或 curl_cffi 不可用，或指纹全被拦）
    from utils.network.http_client import build_async_client

    async with build_async_client(
        timeout=timeout, follow_redirects=follow_redirects
    ) as client:
        yield client
