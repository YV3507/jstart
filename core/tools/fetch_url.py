# core/tools/fetch_url.py
"""
URL 获取与内容提取工具。
根据提供的 URL 获取网页内容并提取结构化可读文本。

使用 curl_cffi 模拟真实浏览器 TLS 指纹以绕过 Cloudflare 等反爬保护，
按 curl_cffi → cloudscraper → httpx 顺序逐级降级。
使用 BeautifulSoup 从 HTML 中提取结构化可读文本（去除脚本、样式等噪音）。
"""

import asyncio
from typing import TYPE_CHECKING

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

# Warmup 更短超时（预热失败不关键，快速跳过）
_CURL_WARMUP_TIMEOUT = 5


def _get_curl_proxy() -> str | None:
    """从环境变量读取代理配置（适用于被封 IP 时切换出口）"""
    import os
    return os.environ.get("FETCH_URL_PROXY") or None


class FetchUrlTool(BaseTool):
    """获取指定 URL 的内容并提取可读文本"""

    name = "fetch_url"
    description = (
        "获取指定 URL 的网页内容并提取可读文本。自动去除 HTML 标签、脚本和样式，"
        "返回结构化文本内容。适用于阅读文章、文档、新闻等网页。"
        "默认返回前 5000 字符的提取文本。仅支持 http:// 和 https:// 协议。"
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
                    # 超时短，失败不关键
                    if root_url and root_url.rstrip("/") != url.rstrip("/"):
                        try:
                            warm_resp = await s.get(
                                root_url, headers=curl_headers,
                                timeout=_CURL_WARMUP_TIMEOUT,
                            )
                            if warm_resp.ok:
                                logger.info(
                                    f"[FetchUrlTool] curl_cffi 预热成功 "
                                    f"（impersonate={imp}）: {root_url}"
                                )
                        except Exception:
                            pass

                    # 目标请求 — 获取原始字节用于编码检测
                    resp = await s.get(
                        url, headers=curl_headers,
                        timeout=self._DEFAULT_TIMEOUT,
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
                resp = await s.get(
                    url, headers=curl_headers,
                    timeout=self._DEFAULT_TIMEOUT,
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
                resp = await loop.run_in_executor(
                    None,
                    lambda: scraper.get(
                        url,
                        timeout=self._DEFAULT_TIMEOUT,
                        headers={
                            "User-Agent": _BROWSER_HEADERS["User-Agent"],
                            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                        },
                    ),
                )
            finally:
                # 关闭 scraper 连接池，避免每次降级调用泄漏 socket/文件描述符
                scraper.close()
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
        """使用 httpx 获取页面原始字节（含 403 自动重试）"""
        import httpx

        for attempt in range(1 + self._MAX_RETRIES):
            try:
                async with build_async_client(
                    follow_redirects=True,
                    timeout=self._DEFAULT_TIMEOUT,
                    headers=headers,
                ) as client:
                    resp = await client.get(url)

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

            except httpx.TimeoutException:
                raise
            except httpx.HTTPStatusError:
                raise
            except httpx.RequestError:
                raise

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

        max_chars = max(self._MAX_CHARS_MIN, min(self._MAX_CHARS_MAX, int(max_chars)))
        headers = self._build_headers()
        headers["Referer"] = self._get_referer(url)

        raw_bytes: bytes | None = None
        method = "curl_cffi"

        # 主路径：curl_cffi（TLS 指纹模拟 + HTTP/1.1 兜底）
        if not HAS_CURL_CFFI:
            logger.info("[FetchUrlTool] curl_cffi 未安装，跳过 TLS 指纹模拟，直接使用 httpx 降级")
        else:
            proxy = _get_curl_proxy()
            if proxy:
                logger.info(f"[FetchUrlTool] 使用代理: {proxy}")
            raw_bytes = await self._fetch_via_curl(url, headers, proxy=proxy)
            if raw_bytes is None:
                logger.warning(
                    f"[FetchUrlTool] curl_cffi 未返回结果，"
                    f"降级至 cloudscraper 重试: {url}"
                )

        # 次降级路径：cloudscraper（JS 挑战绕过）
        if raw_bytes is None:
            raw_bytes = await self._fetch_via_cloudscraper(url)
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
