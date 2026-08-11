# core/tools/fetch_url.py
"""
URL 获取与内容提取工具。
根据提供的 URL 获取网页内容并提取结构化可读文本。

使用 curl_cffi 模拟真实浏览器 TLS 指纹以绕过 Cloudflare 等反爬保护，
按 curl_cffi → cloudscraper → httpx 顺序逐级降级。
使用 BeautifulSoup 从 HTML 中提取结构化可读文本（去除脚本、样式等噪音）。
"""

import asyncio
import ipaddress
import socket
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from core.tools.base import BaseTool
from utils.infra.logger import logger
from utils.network.http_client import build_async_client

# ── 尝试导入 curl_cffi（TLS 指纹模拟） ─────────────────────
if TYPE_CHECKING:
    import cloudscraper
    from curl_cffi import CurlHttpVersion
    from curl_cffi.requests import AsyncSession as CurlSession

try:
    from curl_cffi import CurlHttpVersion
    from curl_cffi.requests import AsyncSession as CurlSession
    HAS_CURL_CFFI = True
except ImportError:
    HAS_CURL_CFFI = False
    logger.info("[FetchUrlTool] curl_cffi 未安装，将使用 httpx 降级模式")

# ── 尝试导入 cloudscraper（JS 挑战绕过） ──────────────────
try:
    import cloudscraper
    HAS_CLOUDSCRAPER = True
except ImportError:
    HAS_CLOUDSCRAPER = False
    logger.info("[FetchUrlTool] cloudscraper 未安装，将跳过 cloudscraper 降级")

# ── SSRF 防护 ──────────────────────────────────────────────

# 重定向最大跟随跳数：手动逐跳校验，防止 302 → 内网地址绕过 SSRF
_MAX_REDIRECTS = 5


def _is_restricted_ip(addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """内网/回环/链路本地（含云元数据 169.254.169.254）/保留/组播/未指定地址均不可访问。"""
    return (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_reserved
        or addr.is_multicast
        or addr.is_unspecified
    )


def _resolve_redirect(location: str | None, current_url: str) -> str | None:
    """将 Location 头解析为绝对 URL；缺失/非 http(s) scheme 时返回 None（停止跟随）。"""
    from urllib.parse import urljoin

    if not location:
        return None
    resolved = urljoin(current_url, location.strip())
    if resolved.lower().startswith(("http://", "https://")):
        return resolved
    return None


class _SSRFBlockedError(Exception):
    """SSRF 防护拦截：目标（含重定向后）解析到内网/保留地址。"""


def _assert_public_url(url: str) -> str | None:
    """SSRF 防护：校验 URL 目标必须解析到公网地址。

    返回 None 表示允许访问；否则返回错误描述文本。
    域名解析后检查所有结果，任一命中内网/保留段即拒绝，
    防止 prompt injection 诱导 Agent 访问内网服务/云元数据接口。
    """
    try:
        parsed = urlparse(url)
        host = parsed.hostname
        if not host:
            return "URL 缺少有效的主机名。"
        try:
            addr = ipaddress.ip_address(host)
        except ValueError:
            try:
                infos = socket.getaddrinfo(host, None)
            except OSError:
                return f"无法解析主机名: {host}"
            for info in infos:
                try:
                    ip = ipaddress.ip_address(info[4][0])
                except ValueError:
                    continue
                if _is_restricted_ip(ip):
                    return f"目标 {host} 解析到内网/保留地址（{info[4][0]}），已拒绝访问"
            return None
        else:
            if _is_restricted_ip(addr):
                return f"目标地址 {host} 为内网/保留地址，已拒绝访问"
            return None
    except Exception as e:
        return f"URL 安全校验失败: {e}"


# ── 浏览器级请求头 ────────────────────────────────────────
_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;"
        "q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Accept-Encoding": "gzip, deflate, br",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Sec-Ch-Ua": '"Not_A Brand";v="8", "Chromium";v="120", "Google Chrome";v="120"',
    "Sec-Ch-Ua-Mobile": "?0",
    "Sec-Ch-Ua-Platform": '"Windows"',
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
}

# 备用 User-Agent（httpx 降级模式的 403 重试用）
_FALLBACK_USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36 Edg/120.0.0.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.1 Safari/605.1.15",
]

# TLS 指纹轮询列表（按成功率排序，失败自动换下一个）
_CURL_IMPERSONATE_FALLBACKS = ["chrome124", "chrome120", "safari17_0"]

# MediaWiki 站点（页面通道受 Cloudflare 保护，但 api.php 可直连）
_MEDIAWIKI_HOST_SUFFIXES = ("wiki.gg", "huijiwiki.com")

# Warmup 更短超时（预热失败不关键，快速跳过）
_CURL_WARMUP_TIMEOUT = 5


def _get_curl_proxy() -> str | None:
    """从环境变量读取代理配置（适用于被封 IP 时切换出口）"""
    import os
    return os.environ.get("FETCH_URL_PROXY") or None


def _is_unreachable_error(e: Exception) -> bool:
    """curl_cffi 连接不可达类错误（超时/无法连接/无法解析主机）。

    此类错误与 TLS 指纹无关，继续尝试其余 impersonate 指纹或 HTTP/1.1
    兜底只会重复等待（每指纹一个超时周期），直接跳过即可快速降级。
    """
    try:
        from curl_cffi.requests.exceptions import (
            ConnectionError,
            DNSError,
            Timeout,
        )

        if isinstance(e, (ConnectionError, DNSError, Timeout)):
            return True
    except ImportError:
        pass
    msg = str(e)
    return any(k in msg for k in ("Connection timed out", "(28)", "(7)", "(6)"))


class FetchUrlTool(BaseTool):
    """获取指定 URL 的内容并提取可读文本"""

    name = "fetch_url"
    description = (
        "获取指定 URL 的网页内容并提取可读文本。自动去除 HTML 标签、脚本和样式，"
        "返回结构化文本内容。适用于阅读文章、文档、新闻等网页。"
        "默认返回前 5000 字符的提取文本。仅支持 http:// 和 https:// 协议。"
        "注意：wiki.gg / huijiwiki / bilibili 等 Cloudflare 反爬站点常返回 403；"
        "《缺氧》Wiki 内容请优先使用 query_oni_wiki 工具。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "要获取的完整 URL，必须以 http:// 或 https:// 开头"
            },
            "max_chars": {
                "type": "integer",
                "description": "返回提取文本的最大字符数（100-50000），默认 5000",
                "default": 5000
            },
        },
        "required": ["url"],
    }

    enable_rtk: bool = False

    _ALLOWED_SCHEMES = ("http://", "https://")
    _DEFAULT_TIMEOUT = 10
    _MAX_CHARS_MIN = 100
    _MAX_CHARS_MAX = 50000
    _DEFAULT_MAX_CHARS = 5000
    _MAX_RETRIES = 2

    # ── 文本提取 ──────────────────────────────────────────────

    @staticmethod
    def _detect_encoding(raw_bytes: bytes | None) -> str:
        """检测 HTML 的真实编码并返回解码后的文本"""
        if raw_bytes is None:
            return "utf-8"
        from bs4 import UnicodeDammit
        dammit = UnicodeDammit(raw_bytes)
        if dammit.unicode_markup:
            return dammit.original_encoding or "utf-8"
        return "utf-8"

    @staticmethod
    def _decode_html(raw_bytes: bytes) -> str:
        """使用 UnicodeDammit 智能解码 HTML 原始字节"""
        from bs4 import UnicodeDammit
        dammit = UnicodeDammit(raw_bytes)
        if dammit.unicode_markup:
            return dammit.unicode_markup
        # 保底：UTF-8
        return raw_bytes.decode("utf-8", errors="replace")

    @staticmethod
    def _extract_text(html: str) -> str:
        """从 HTML 中提取结构化可读文本"""
        soup = BeautifulSoup(html, "html.parser")

        # 移除无内容的标签
        for tag in soup(["script", "style", "noscript", "iframe", "svg",
                          "nav", "footer", "header", "aside"]):
            tag.decompose()

        parts = []

        # 提取标题
        title_tag = soup.find("title")
        if title_tag:
            title_text = title_tag.get_text(strip=True)
            if title_text:
                parts.append(f"标题: {title_text}")
                parts.append("")

        # 从主要内容容器提取
        content_tags = ["p", "h1", "h2", "h3", "h4", "h5", "h6",
                        "li", "td", "th", "blockquote", "pre",
                        "article", "section", "main"]
        for element in soup.find_all(content_tags):
            text = element.get_text(strip=True)
            if text:
                # 判断是否为标题，追加空行改善可读性
                if element.name.startswith("h"):
                    parts.append("")
                    parts.append(f"【{text}】")
                elif element.name == "li":
                    parts.append(f"  • {text}")
                else:
                    parts.append(text)

        # 如果上面未提取到任何内容，回退到 body 或全文
        joined = "\n".join(parts).strip()
        if not joined:
            body = soup.find("body")
            if body:
                joined = body.get_text(separator="\n", strip=True)
            else:
                joined = soup.get_text(separator="\n", strip=True)

        # 清理多余空行
        import re
        joined = re.sub(r"\n{3,}", "\n\n", joined)
        return joined.strip()

    # ── 请求头 ────────────────────────────────────────────────

    @staticmethod
    def _get_referer(url: str) -> str:
        """根据 URL 生成合理 Referer"""
        url_lower = url.lower()
        if "wiki.gg" in url_lower or "fandom.com" in url_lower:
            return "https://www.google.com/"
        if "huijiwiki.com" in url_lower:
            return "https://www.google.com/"
        if "bilibili.com" in url_lower or "bwiki" in url_lower:
            return "https://www.bilibili.com/"
        return "https://www.google.com/"

    @staticmethod
    def _build_headers(user_agent: str | None = None) -> dict:
        headers = dict(_BROWSER_HEADERS)
        if user_agent:
            headers["User-Agent"] = user_agent
        return headers

    # ── MediaWiki API 直取（绕开 Cloudflare 页面挑战） ──────────

    async def _fetch_via_mediawiki_api(self, url: str, max_chars: int) -> str | None:
        """对 wiki.gg / huijiwiki 等 MediaWiki 站点，通过 api.php 直取正文。

        这类站点的页面通道受 Cloudflare 反爬保护（curl_cffi / cloudscraper /
        httpx 实测均 403），但 MediaWiki API 通常可直连。复用 bwiki 解析器
        获取 Wikitext + 信息框并转为纯文本。

        Returns:
            格式化文本；非目标站点 / 页面不存在 / API 失败时返回 None
            （交由常规链路继续降级）。
        """
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if not any(host.endswith(s) for s in _MEDIAWIKI_HOST_SUFFIXES):
            return None
        try:
            from urllib.parse import unquote

            from utils.parser.bwiki_api_parser import parse_bwiki_page_by_api

            segments = [s for s in unquote(parsed.path).rstrip("/").split("/") if s]
            if not segments:
                return None
            # 文章路径形如 <语言前缀>/wiki/<标题>（wiki.gg 多语言站为路径式变体，
            # 中文版 API 端点在 /zh/api.php，见 interwiki 映射）。识别 wiki 段：
            #   /zh/wiki/温度  → page_title="温度", site_url 带前缀 /zh
            #   /wiki/温度     → page_title="温度", site_url 为站点根
            # 无 wiki 段时回退取末段（兼容 /index.php/温度 等路径）。
            wiki_idx = next((i for i, s in enumerate(segments) if s == "wiki"), None)
            if wiki_idx is not None and wiki_idx + 1 < len(segments):
                page_title = "/".join(segments[wiki_idx + 1:])
                prefix = segments[:wiki_idx]
            elif wiki_idx is None:
                page_title = segments[-1]
                prefix = []
            else:
                # 形如 /wiki/ 或 /zh/wiki/ 结尾（无页面标题）
                return None
            site_url = f"{parsed.scheme}://{parsed.netloc}"
            if prefix:
                site_url += "/" + "/".join(prefix)
            text = await parse_bwiki_page_by_api(
                page_title, site_url, max_length=max_chars,
            )
            if not text.startswith("【"):  # 成功结果固定以 【标题】 开头
                # Cloudflare 交互式挑战（"Just a moment" / __cf_chl_）需执行 JS，
                # 任何 HTTP 客户端都无法绕过；且同域名页面通道与 API 共享同一
                # CF 策略，常规链路（curl_cffi / cloudscraper / httpx）注定失败。
                # 直接短路并返回错误，避免浪费数秒降级链与日志噪音。
                if ("Just a moment" in text or "__cf_chl" in text
                        or "challenges.cloudflare.com" in text):
                    logger.warning(
                        f"[FetchUrlTool] MediaWiki API 被 Cloudflare 拦截"
                        f"（{page_title}），常规链路同策略也会被拦，短路跳过: {url}"
                    )
                    return (
                        f"错误：无法访问 {url}——该站点启用了 Cloudflare "
                        "交互式 JS 挑战，无法自动绕过。\n"
                        "《缺氧》Wiki 内容请改用 oni_wiki 或 oni_rag_search "
                        "工具（bwiki / wiki.gg 中文版为内容一致的镜像）。"
                    )
                logger.warning(
                    f"[FetchUrlTool] MediaWiki API 未获取到内容（{page_title}），"
                    f"回退常规链路: {url}"
                )
                return None
            logger.info(f"[FetchUrlTool] MediaWiki API 直取成功: {url}")
            return (
                f"URL: {url}\n"
                f"方式: mediawiki_api\n"
                f"提取文本: {len(text)} 字符\n\n{text}"
            )
        except Exception as e:
            logger.warning(f"[FetchUrlTool] MediaWiki API 直取失败: {url} - {e}")
            return None

    # ── curl_cffi 实现（主路径，支持 Cloudflare） ──────────────

    @staticmethod
    def _extract_root_domain(url: str) -> str | None:
        """从 URL 中提取根域名（用于 Cloudflare cookie 预热）"""
        try:
            from urllib.parse import urlparse
            parsed = urlparse(url)
            if not parsed.hostname:
                return None
            return f"{parsed.scheme}://{parsed.hostname}"
        except Exception:
            return None

    async def _curl_get_with_redirects(self, s, url: str, headers: dict,
                                       timeout: float, **kw) -> Any:
        """curl_cffi GET：逐跳 SSRF 校验 + 手动跟随重定向（最多 _MAX_REDIRECTS 跳）。

        关闭自动跟随（allow_redirects=False），每一跳都重新解析目标地址，
        防止公网 URL 302 重定向到内网/云元数据地址绕过顶层 SSRF 校验。
        """
        current = url
        resp = None
        for _ in range(_MAX_REDIRECTS + 1):
            block_reason = await asyncio.to_thread(_assert_public_url, current)
            if block_reason:
                raise _SSRFBlockedError(block_reason)
            resp = await s.get(
                current, headers=headers, timeout=timeout,
                allow_redirects=False, **kw,
            )
            if 300 <= resp.status_code < 400:
                location = resp.headers.get("Location") or resp.headers.get("location")
                next_url = _resolve_redirect(location, current)
                if not next_url:
                    return resp
                current = next_url
                continue
            return resp
        # 重定向次数超限：返回最后一条 3xx 响应（不再继续请求）
        assert resp is not None  # 循环至少执行一次且每轮都绑定 resp
        return resp

    async def _fetch_via_curl(self, url: str, headers: dict,
                              proxy: str | None = None) -> bytes | None:
        """使用 curl_cffi 获取页面原始字节（模拟 TLS 指纹）。

        策略：
        1. 每个指纹使用独立 Session（保持 cookie）
        2. 先请求根域名快速预热（获取 Cloudflare cookies），失败则跳过
        3. 使用原始字节返回而非文本，以便后续编码检测
        """
        if not HAS_CURL_CFFI:
            return None

        curl_headers = {
            "User-Agent": headers.get("User-Agent", _BROWSER_HEADERS["User-Agent"]),
            "Accept": headers.get("Accept", _BROWSER_HEADERS["Accept"]),
            "Accept-Language": headers.get("Accept-Language", _BROWSER_HEADERS["Accept-Language"]),
            "Referer": headers.get("Referer", "https://www.google.com/"),
        }

        root_url = self._extract_root_domain(url)

        for imp in _CURL_IMPERSONATE_FALLBACKS:
            try:
                # 直接用显式参数构造 session，避免 dict 拆包导致 type checker 误报
                if proxy:
                    s = CurlSession(impersonate=imp, proxy=proxy)  # type: ignore[arg-type]
                else:
                    s = CurlSession(impersonate=imp)  # type: ignore[arg-type]
                async with s:
                    # 预热：用相同 session 先请求根域名（获取 Cloudflare cookies）
                    # 超时短，失败不关键；不跟随重定向，避免预热请求落到校验外地址
                    if root_url and root_url.rstrip("/") != url.rstrip("/"):
                        try:
                            warm_resp = await s.get(
                                root_url, headers=curl_headers,
                                timeout=_CURL_WARMUP_TIMEOUT,
                                allow_redirects=False,
                            )
                            if warm_resp.ok:
                                logger.info(
                                    f"[FetchUrlTool] curl_cffi 预热成功 "
                                    f"（impersonate={imp}）: {root_url}"
                                )
                        except Exception:
                            pass

                    # 目标请求 — 获取原始字节用于编码检测（逐跳 SSRF 校验 + 手动跟随重定向）
                    resp = await self._curl_get_with_redirects(
                        s, url, curl_headers, self._DEFAULT_TIMEOUT
                    )
                    if resp.ok:
                        logger.info(
                            f"[FetchUrlTool] curl_cffi 成功（impersonate={imp}）: {url}"
                        )
                        # content 返回原始 bytes
                        return resp.content

                    logger.warning(
                        f"[FetchUrlTool] curl_cffi impersonate={imp} "
                        f"返回 {resp.status_code}: {url}"
                    )
            except Exception as e:
                logger.warning(
                    f"[FetchUrlTool] curl_cffi impersonate={imp} "
                    f"请求异常: {e}"
                )
                if _is_unreachable_error(e):
                    # 连接不可达与 TLS 指纹无关，跳过其余指纹与 HTTP/1.1 兜底
                    logger.warning(
                        f"[FetchUrlTool] 目标不可达（{e}），跳过剩余指纹: {url}"
                    )
                    return None

        # ── HTTP/1.1 兜底（绕过 HTTP/2 指纹检测） ────────────
        try:
            if proxy:
                s = CurlSession(
                    impersonate=_CURL_IMPERSONATE_FALLBACKS[0],  # type: ignore[arg-type]
                    proxy=proxy,
                )
            else:
                s = CurlSession(
                    impersonate=_CURL_IMPERSONATE_FALLBACKS[0],  # type: ignore[arg-type]
                )
            async with s:
                resp = await self._curl_get_with_redirects(
                    s, url, curl_headers, self._DEFAULT_TIMEOUT,
                    http_version=CurlHttpVersion.V1_1,
                )
                if resp.ok:
                    logger.info(
                        f"[FetchUrlTool] curl_cffi HTTP/1.1 成功 "
                        f"（impersonate={_CURL_IMPERSONATE_FALLBACKS[0]}）: {url}"
                    )
                    return resp.content
                logger.warning(
                    f"[FetchUrlTool] curl_cffi HTTP/1.1 "
                    f"返回 {resp.status_code}: {url}"
                )
        except Exception as e:
            logger.warning(
                f"[FetchUrlTool] curl_cffi HTTP/1.1 请求异常: {e}"
            )
            if _is_unreachable_error(e):
                logger.warning(
                    f"[FetchUrlTool] 目标不可达（{e}），跳过 HTTP/1.1 兜底: {url}"
                )
                return None

        # 所有路径失败，返回 None 触发降级
        return None

    # ── cloudscraper 实现（JS 挑战绕过，次降级路径） ──────────

    async def _fetch_via_cloudscraper(self, url: str) -> bytes | None:
        """使用 cloudscraper 获取页面原始字节（绕过 Cloudflare JS 挑战）"""
        if not HAS_CLOUDSCRAPER:
            return None

        try:
            scraper = cloudscraper.create_scraper()
            try:
                loop = asyncio.get_running_loop()
                current = url
                resp = None
                # 逐跳 SSRF 校验 + 手动跟随重定向（关闭自动跟随）
                for _ in range(_MAX_REDIRECTS + 1):
                    block_reason = await asyncio.to_thread(_assert_public_url, current)
                    if block_reason:
                        raise _SSRFBlockedError(block_reason)
                    resp = await loop.run_in_executor(
                        None,
                        lambda _current=current: scraper.get(
                            _current,
                            timeout=self._DEFAULT_TIMEOUT,
                            headers={
                                "User-Agent": _BROWSER_HEADERS["User-Agent"],
                                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                            },
                            allow_redirects=False,
                        ),
                    )
                    if 300 <= resp.status_code < 400:
                        next_url = _resolve_redirect(resp.headers.get("location"), current)
                        if not next_url:
                            break
                        current = next_url
                        continue
                    break
            finally:
                # 关闭 scraper 连接池，避免每次降级调用泄漏 socket/文件描述符
                scraper.close()
            assert resp is not None  # 循环至少执行一次且每轮都绑定 resp
            if resp.status_code == 200:
                logger.info(f"[FetchUrlTool] cloudscraper 成功: {url}")
                return resp.content
            logger.warning(
                f"[FetchUrlTool] cloudscraper 返回 {resp.status_code}: {url}"
            )
            return None
        except Exception as e:
            logger.warning(f"[FetchUrlTool] cloudscraper 请求异常: {e}")
            return None

    # ── httpx 实现（降级路径） ────────────────────────────────

    async def _fetch_via_httpx(self, url: str, headers: dict) -> bytes:
        """使用 httpx 获取页面原始字节（含 403 自动重试 + 逐跳 SSRF 校验）"""
        for attempt in range(1 + self._MAX_RETRIES):
            current_url = url
            resp = None
            # 关闭自动跟随，手动循环跟随重定向并逐跳校验（防 302 → 内网绕过）
            for _ in range(_MAX_REDIRECTS + 1):
                block_reason = await asyncio.to_thread(_assert_public_url, current_url)
                if block_reason:
                    raise _SSRFBlockedError(block_reason)
                async with build_async_client(
                    timeout=self._DEFAULT_TIMEOUT,
                    headers=headers,
                ) as client:
                    resp = await client.get(current_url)
                if 300 <= resp.status_code < 400:
                    next_url = _resolve_redirect(
                        resp.headers.get("location"), current_url
                    )
                    if not next_url:
                        break
                    current_url = next_url
                    continue
                break

            assert resp is not None  # 内层循环至少执行一次且每轮都绑定 resp
            if resp.is_success:
                return resp.content  # 原始字节

            # 403 — 换 User-Agent 重试
            if resp.status_code == 403:
                if attempt < self._MAX_RETRIES:
                    ua = _FALLBACK_USER_AGENTS[attempt]
                    headers = self._build_headers(user_agent=ua)
                    headers["Referer"] = self._get_referer(url)
                    logger.info(
                        f"[FetchUrlTool] httpx 403，第 {attempt+1} 次重试 "
                        f"（UA #{attempt+1}）: {url}"
                    )
                    await asyncio.sleep(0.5)
                    continue
                # 最后一次尝试仍是 403 — 退出循环，抛 CloudflareBlockError
                break

            # 其它 HTTP 错误
            resp.raise_for_status()

        raise _CloudflareBlockError(url)

    # ── 统一逻辑 ──────────────────────────────────────────────

    async def execute(self, url: str, max_chars: int = _DEFAULT_MAX_CHARS, **kwargs) -> str:  # type: ignore[override]
        """
        获取 URL 内容并提取结构化可读文本。

        流程：curl_cffi（TLS 指纹 + HTTP/1.1）→ cloudscraper（JS 挑战绕过）
              → httpx 降级 → 编码检测 → HTML 文本提取 → 截断。

        Args:
            url: 要获取的完整 URL
            max_chars: 返回提取文本的最大字符数

        Returns:
            结构化可读文本，或错误信息
        """
        logger.info(f"[FetchUrlTool] 开始获取 URL: {url}")

        url = url.strip()
        if not url:
            return "错误：URL 不能为空。"
        if not url.lower().startswith(self._ALLOWED_SCHEMES):
            return "错误：仅支持 http:// 和 https:// 协议的 URL。"

        # SSRF 防护：目标必须解析到公网地址（防止访问内网/云元数据接口）
        # getaddrinfo 为同步阻塞调用，放入线程池避免卡住事件循环
        block_reason = await asyncio.to_thread(_assert_public_url, url)
        if block_reason:
            logger.warning(f"[FetchUrlTool] SSRF 防护拦截: {url} → {block_reason}")
            return f"错误：{block_reason}"

        try:
            max_chars = int(max_chars)
        except (TypeError, ValueError):
            # LLM 可能传入非法非数字 max_chars，容错回退默认值，避免工具直接抛错
            max_chars = self._DEFAULT_MAX_CHARS
        max_chars = max(self._MAX_CHARS_MIN, min(self._MAX_CHARS_MAX, max_chars))
        headers = self._build_headers()
        headers["Referer"] = self._get_referer(url)

        # MediaWiki 站点（wiki.gg / huijiwiki 等）直取：页面通道受 Cloudflare 保护，
        # curl/cloudscraper/httpx 均 403，api.php 通常可直连，优先尝试
        mw_text = await self._fetch_via_mediawiki_api(url, max_chars)
        if mw_text is not None:
            return mw_text

        raw_bytes: bytes | None = None
        method = "curl_cffi"

        # 主路径：curl_cffi（TLS 指纹模拟 + HTTP/1.1 兜底）
        if not HAS_CURL_CFFI:
            logger.info("[FetchUrlTool] curl_cffi 未安装，跳过 TLS 指纹模拟，直接使用 httpx 降级")
        else:
            proxy = _get_curl_proxy()
            if proxy:
                logger.info(f"[FetchUrlTool] 使用代理: {proxy}")
            try:
                raw_bytes = await self._fetch_via_curl(url, headers, proxy=proxy)
            except _SSRFBlockedError as e:
                logger.warning(f"[FetchUrlTool] SSRF 防护拦截（curl）: {url} → {e}")
                return f"错误：{e}"
            if raw_bytes is None:
                logger.warning(
                    f"[FetchUrlTool] curl_cffi 未返回结果，"
                    f"降级至 cloudscraper 重试: {url}"
                )

        # 次降级路径：cloudscraper（JS 挑战绕过）
        if raw_bytes is None:
            try:
                raw_bytes = await self._fetch_via_cloudscraper(url)
            except _SSRFBlockedError as e:
                logger.warning(f"[FetchUrlTool] SSRF 防护拦截（cloudscraper）: {url} → {e}")
                return f"错误：{e}"
            if raw_bytes:
                method = "cloudscraper"
            else:
                logger.warning(
                    f"[FetchUrlTool] cloudscraper 未返回结果，"
                    f"降级至 httpx 重试: {url}"
                )

        # 最终降级路径：httpx
        if raw_bytes is None:
            method = "httpx"
            try:
                raw_bytes = await self._fetch_via_httpx(url, headers)
            except _SSRFBlockedError as e:
                logger.warning(f"[FetchUrlTool] SSRF 防护拦截（httpx）: {url} → {e}")
                return f"错误：{e}"
            except _CloudflareBlockError:
                logger.error(f"[FetchUrlTool] Cloudflare 拦截: {url}")
                return (
                    f"错误：无法访问 {url}（HTTP 403），该网站使用了 Cloudflare 反爬保护。\n"
                    "建议使用 oni_wiki 或 oni_rag_search 工具获取缺氧 Wiki 内容。"
                )
            except Exception as e:
                logger.error(f"[FetchUrlTool] {method} 请求失败: {url} - {e}")
                return f"错误：{_fmt_error(e, url)}"

        # 编码检测与解码
        html = self._decode_html(raw_bytes)
        encoding = self._detect_encoding(raw_bytes)
        total_chars = len(html)

        # 文本提取（先提取再截断，保证截断发生在可读内容上）
        text = self._extract_text(html)
        extracted_len = len(text)

        if extracted_len > max_chars:
            text = text[:max_chars]
            truncated = True
        else:
            truncated = False

        info = (
            f"URL: {url}\n"
            f"方式: {method}\n"
            f"编码: {encoding}\n"
            f"原始大小: {total_chars} 字符\n"
            f"提取文本: {extracted_len} 字符"
        )
        if truncated:
            info += f"（已截断至前 {max_chars} 字符）"
        info += f"\n\n{text}"

        logger.info(
            f"[FetchUrlTool] 获取成功（{method}）: {url}, "
            f"原始={total_chars}, 提取={extracted_len}"
        )
        return info


class _CloudflareBlockError(Exception):
    """标识 Cloudflare 反爬拦截"""


def _fmt_error(exc: Exception, url: str) -> str:
    """将异常格式化为用户友好的错误消息"""
    import httpx
    if isinstance(exc, httpx.TimeoutException):
        return f"请求 {url} 超时。"
    if isinstance(exc, httpx.ConnectError):
        return f"无法连接 {url}，{exc}"
    if isinstance(exc, httpx.HTTPStatusError):
        return f"请求 {url} 返回 HTTP 状态码 {exc.response.status_code}。"
    if isinstance(exc, httpx.RequestError):
        return f"无法访问 {url}，{exc}"
    return f"获取 {url} 时发生异常，{exc}"
