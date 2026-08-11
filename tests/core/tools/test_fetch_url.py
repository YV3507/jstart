#!/usr/bin/env python3
# tests/core/test_fetch_url.py
"""
测试 FetchUrlTool（URL 原始 HTML 获取工具）

覆盖：
  - URL 校验（空、非法协议）
  - curl_cffi 主路径（Cloudflare 绕过）
  - httpx 降级路径（含 403 重试）
  - 各类 HTTP 错误处理
  - max_chars 参数边界
  - 请求头构建
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.tools.fetch_url import FetchUrlTool

SAMPLE_HTML = """<!DOCTYPE html>
<html><head><title>Test</title></head><body><h1>OK</h1></body></html>"""


# ── 辅助函数：创建模拟的 curl_cffi response ────────────────

def _mock_curl_ok(text=SAMPLE_HTML, status=200):
    resp = MagicMock()
    resp.ok = status < 400
    resp.status_code = status
    resp.text = text
    resp.content = text.encode("utf-8")
    return resp


# ── 辅助函数：创建模拟的 httpx response ────────────────────

def _mock_httpx_resp(status_code=200, text=SAMPLE_HTML, headers=None):
    resp = MagicMock()
    resp.status_code = status_code
    resp.text = text
    resp.content = text.encode("utf-8")
    resp.headers = headers or {"content-type": "text/html"}
    resp.is_success = status_code < 400
    if status_code >= 400:
        resp.raise_for_status.side_effect = __import__("httpx").HTTPStatusError(
            f"{status_code}", request=MagicMock(), response=resp
        )
    else:
        resp.raise_for_status = MagicMock()
    return resp


# ═══════════════════════════════════════════════════════════
# 校验
# ═══════════════════════════════════════════════════════════

class TestFetchUrlToolValidation(unittest.TestCase):
    def setUp(self):
        self.tool = FetchUrlTool()

    def test_tool_name(self):
        self.assertEqual(self.tool.name, "fetch_url")

    def test_tool_parameters(self):
        self.assertIn("url", self.tool.parameters["required"])
        self.assertIn("max_chars", self.tool.parameters["properties"])

    def test_enable_rtk_false(self):
        self.assertFalse(self.tool.enable_rtk)


# ═══════════════════════════════════════════════════════════
# curl_cffi 主路径
# ═══════════════════════════════════════════════════════════

@patch("core.tools.fetch_url.HAS_CURL_CFFI", True)
class TestFetchUrlToolCurl(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tool = FetchUrlTool()

    @patch("core.tools.fetch_url.CurlSession")
    async def test_curl_success(self, MockSession):
        mock_ctx = MagicMock()
        mock_ctx.__aenter__ = AsyncMock(return_value=MockSession.return_value)
        mock_ctx.__aexit__ = AsyncMock(return_value=None)
        MockSession.return_value.__aenter__ = AsyncMock(return_value=MockSession.return_value)
        MockSession.return_value.__aexit__ = AsyncMock(return_value=None)
        MockSession.return_value.get = AsyncMock(return_value=_mock_curl_ok())

        result = await self.tool.execute(url="http://example.com")
        self.assertIn("Test", result)
        self.assertIn("方式: curl_cffi", result)

    @patch("core.tools.fetch_url.HAS_CLOUDSCRAPER", False)
    @patch("core.tools.fetch_url.CurlSession")
    @patch("core.tools.fetch_url.FetchUrlTool._fetch_via_httpx")
    async def test_curl_fails_falls_to_httpx(self, mock_httpx, MockSession):
        """curl_cffi 失败后自动降级到 httpx"""
        mock_ctx = MagicMock()
        mock_ctx.__aenter__ = AsyncMock(return_value=MockSession.return_value)
        mock_ctx.__aexit__ = AsyncMock(return_value=None)
        MockSession.return_value.__aenter__ = AsyncMock(return_value=MockSession.return_value)
        MockSession.return_value.__aexit__ = AsyncMock(return_value=None)
        # curl_cffi returns 403
        MockSession.return_value.get = AsyncMock(return_value=_mock_curl_ok(status=403))

        mock_httpx.return_value = b"<html>httpx fallback</html>"

        result = await self.tool.execute(url="http://example.com")
        self.assertIn("httpx fallback", result)
        mock_httpx.assert_awaited_once()

    @patch("core.tools.fetch_url.HAS_CLOUDSCRAPER", False)
    @patch("core.tools.fetch_url.CurlSession")
    @patch("core.tools.fetch_url.FetchUrlTool._fetch_via_httpx")
    async def test_curl_exception_falls_to_httpx(self, mock_httpx, MockSession):
        """curl_cffi 抛异常后降级到 httpx"""
        mock_ctx = MagicMock()
        mock_ctx.__aenter__ = AsyncMock(return_value=MockSession.return_value)
        mock_ctx.__aexit__ = AsyncMock(return_value=None)
        MockSession.return_value.__aenter__ = AsyncMock(return_value=MockSession.return_value)
        MockSession.return_value.__aexit__ = AsyncMock(return_value=None)
        MockSession.return_value.get = AsyncMock(side_effect=RuntimeError("curl error"))

        mock_httpx.return_value = b"<html>fallback ok</html>"

        result = await self.tool.execute(url="http://example.com")
        self.assertIn("fallback ok", result)
        mock_httpx.assert_awaited_once()

    @patch("core.tools.fetch_url.HAS_CLOUDSCRAPER", False)
    @patch("core.tools.fetch_url.CurlSession")
    @patch("core.tools.fetch_url.FetchUrlTool._fetch_via_httpx")
    async def test_curl_unreachable_skips_remaining_impersonates(self, mock_httpx, MockSession):
        """连接超时（不可达）时跳过剩余指纹，只试一次即降级，避免逐指纹空等超时周期"""
        mock_ctx = MagicMock()
        mock_ctx.__aenter__ = AsyncMock(return_value=MockSession.return_value)
        mock_ctx.__aexit__ = AsyncMock(return_value=None)
        MockSession.return_value.__aenter__ = AsyncMock(return_value=MockSession.return_value)
        MockSession.return_value.__aexit__ = AsyncMock(return_value=None)
        MockSession.return_value.get = AsyncMock(
            side_effect=Exception("curl: (28) Connection timed out after 10001 milliseconds")
        )

        mock_httpx.return_value = b"<html>unreachable fallback</html>"

        result = await self.tool.execute(url="http://example.com")
        self.assertIn("unreachable fallback", result)
        # 只尝试了第一个指纹（不可达与指纹无关），未试其余 impersonate 与 HTTP/1.1
        self.assertEqual(MockSession.return_value.get.await_count, 1)
        mock_httpx.assert_awaited_once()


# ═══════════════════════════════════════════════════════════
# httpx 降级路径（curl_cffi 不可用或失败）
# ═══════════════════════════════════════════════════════════

@patch("core.tools.fetch_url.HAS_CURL_CFFI", False)
@patch("core.tools.fetch_url.HAS_CLOUDSCRAPER", False)
class TestFetchUrlToolHttpx(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tool = FetchUrlTool()

    async def test_empty_url(self):
        result = await self.tool.execute(url="")
        self.assertIn("不能为空", result)

    async def test_empty_url_whitespace(self):
        result = await self.tool.execute(url="   ")
        self.assertIn("不能为空", result)

    async def test_invalid_protocol_ftp(self):
        result = await self.tool.execute(url="ftp://example.com")
        self.assertIn("仅支持 http", result)

    async def test_invalid_protocol_file(self):
        result = await self.tool.execute(url="file:///etc/passwd")
        self.assertIn("仅支持 http", result)

    async def test_no_protocol(self):
        result = await self.tool.execute(url="example.com")
        self.assertIn("仅支持 http", result)

    @patch("httpx.AsyncClient")
    async def test_fetch_simple_html(self, mock_client_class):
        mock_client = MagicMock()
        mock_client.get = AsyncMock(return_value=_mock_httpx_resp(200))
        mock_ctx = MagicMock()
        mock_ctx.__aenter__ = AsyncMock(return_value=mock_client)
        mock_ctx.__aexit__ = AsyncMock(return_value=None)
        mock_client_class.return_value = mock_ctx

        result = await self.tool.execute(url="http://example.com")
        self.assertIn("方式: httpx", result)
        self.assertIn("OK", result)

    @patch("httpx.AsyncClient")
    async def test_fetch_truncates_large_content(self, mock_client_class):
        long_html = "<html>" + "A" * 20000 + "</html>"
        mock_client = MagicMock()
        mock_client.get = AsyncMock(return_value=_mock_httpx_resp(200, text=long_html))
        mock_ctx = MagicMock()
        mock_ctx.__aenter__ = AsyncMock(return_value=mock_client)
        mock_ctx.__aexit__ = AsyncMock(return_value=None)
        mock_client_class.return_value = mock_ctx

        result = await self.tool.execute(url="http://example.com/large", max_chars=500)
        self.assertIn("已截断", result)

    @patch("httpx.AsyncClient")
    async def test_fetch_no_truncation(self, mock_client_class):
        short = "<html>Short</html>"
        mock_client = MagicMock()
        mock_client.get = AsyncMock(return_value=_mock_httpx_resp(200, text=short))
        mock_ctx = MagicMock()
        mock_ctx.__aenter__ = AsyncMock(return_value=mock_client)
        mock_ctx.__aexit__ = AsyncMock(return_value=None)
        mock_client_class.return_value = mock_ctx

        result = await self.tool.execute(url="http://example.com")
        self.assertNotIn("已截断", result)
        self.assertIn("Short", result)

    @patch("httpx.AsyncClient")
    async def test_max_chars_clamped_low(self, mock_client_class):
        """max_chars < 100 时自动修正"""
        long_html = "<html>" + "C" * 10000 + "</html>"
        mock_client = MagicMock()
        mock_client.get = AsyncMock(return_value=_mock_httpx_resp(200, text=long_html))
        mock_ctx = MagicMock()
        mock_ctx.__aenter__ = AsyncMock(return_value=mock_client)
        mock_ctx.__aexit__ = AsyncMock(return_value=None)
        mock_client_class.return_value = mock_ctx

        result = await self.tool.execute(url="http://example.com", max_chars=1)
        self.assertIn("已截断", result)

    @patch("httpx.AsyncClient")
    async def test_http_404_error(self, mock_client_class):
        """非 403 的 HTTP 错误直接返回"""
        mock_client = MagicMock()
        mock_client.get = AsyncMock(return_value=_mock_httpx_resp(404))
        mock_ctx = MagicMock()
        mock_ctx.__aenter__ = AsyncMock(return_value=mock_client)
        mock_ctx.__aexit__ = AsyncMock(return_value=None)
        mock_client_class.return_value = mock_ctx

        result = await self.tool.execute(url="http://example.com/notfound")
        self.assertIn("404", result)

    @patch("httpx.AsyncClient")
    async def test_http_500_error(self, mock_client_class):
        mock_client = MagicMock()
        mock_client.get = AsyncMock(return_value=_mock_httpx_resp(500))
        mock_ctx = MagicMock()
        mock_ctx.__aenter__ = AsyncMock(return_value=mock_client)
        mock_ctx.__aexit__ = AsyncMock(return_value=None)
        mock_client_class.return_value = mock_ctx

        result = await self.tool.execute(url="http://example.com/error")
        self.assertIn("500", result)

    @patch("httpx.AsyncClient")
    async def test_timeout_error(self, mock_client_class):
        import httpx
        mock_client = MagicMock()
        mock_client.get = AsyncMock(side_effect=httpx.TimeoutException("timeout"))
        mock_ctx = MagicMock()
        mock_ctx.__aenter__ = AsyncMock(return_value=mock_client)
        mock_ctx.__aexit__ = AsyncMock(return_value=None)
        mock_client_class.return_value = mock_ctx

        result = await self.tool.execute(url="http://example.com/slow")
        self.assertIn("超时", result)

    @patch("httpx.AsyncClient")
    async def test_connection_error(self, mock_client_class):
        import httpx
        mock_client = MagicMock()
        mock_client.get = AsyncMock(side_effect=httpx.ConnectError("refused"))
        mock_ctx = MagicMock()
        mock_ctx.__aenter__ = AsyncMock(return_value=mock_client)
        mock_ctx.__aexit__ = AsyncMock(return_value=None)
        mock_client_class.return_value = mock_ctx

        result = await self.tool.execute(url="http://example.com/refused")
        self.assertIn("无法连接", result)

    @patch("httpx.AsyncClient")
    async def test_output_contains_total_size(self, mock_client_class):
        text = "<html>Size</html>"
        mock_client = MagicMock()
        mock_client.get = AsyncMock(return_value=_mock_httpx_resp(200, text=text))
        mock_ctx = MagicMock()
        mock_ctx.__aenter__ = AsyncMock(return_value=mock_client)
        mock_ctx.__aexit__ = AsyncMock(return_value=None)
        mock_client_class.return_value = mock_ctx

        result = await self.tool.execute(url="http://example.com")
        self.assertIn("原始大小", result)


# ═══════════════════════════════════════════════════════════
# 403 重试 / Cloudflare 拦截
# ═══════════════════════════════════════════════════════════

@patch("core.tools.fetch_url.HAS_CURL_CFFI", False)
class TestFetchUrlToolRetry(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tool = FetchUrlTool()

    @patch("httpx.AsyncClient")
    async def test_403_then_200(self, mock_client_class):
        """403 → 换 UA → 200"""
        mock_client = MagicMock()
        # 第1次返回 403
        mock_client.get = AsyncMock()
        mock_client.get.side_effect = [
            _mock_httpx_resp(403),
            _mock_httpx_resp(200, text="<html>Success</html>"),
        ]
        mock_ctx = MagicMock()
        mock_ctx.__aenter__ = AsyncMock(return_value=mock_client)
        mock_ctx.__aexit__ = AsyncMock(return_value=None)
        mock_client_class.return_value = mock_ctx

        result = await self.tool.execute(url="http://example.com/wiki")
        self.assertIn("Success", result)
        self.assertEqual(mock_client.get.call_count, 2)

    @patch("httpx.AsyncClient")
    async def test_403_always_fails_shows_cloudflare_msg(self, mock_client_class):
        """连续 403 → Cloudflare 拦截提示"""
        mock_client = MagicMock()
        mock_client.get = AsyncMock(return_value=_mock_httpx_resp(403))
        mock_ctx = MagicMock()
        mock_ctx.__aenter__ = AsyncMock(return_value=mock_client)
        mock_ctx.__aexit__ = AsyncMock(return_value=None)
        mock_client_class.return_value = mock_ctx

        result = await self.tool.execute(url="http://example.com/wiki")
        self.assertIn("Cloudflare", result)
        self.assertIn("oni_rag_search", result)

    @patch("httpx.AsyncClient")
    async def test_403_three_tries_then_200(self, mock_client_class):
        """403, 403, 200 — 重试耗尽后成功"""
        mock_client = MagicMock()
        mock_client.get = AsyncMock()
        mock_client.get.side_effect = [
            _mock_httpx_resp(403),
            _mock_httpx_resp(403),
            _mock_httpx_resp(200, text="<html>Finally</html>"),
        ]
        mock_ctx = MagicMock()
        mock_ctx.__aenter__ = AsyncMock(return_value=mock_client)
        mock_ctx.__aexit__ = AsyncMock(return_value=None)
        mock_client_class.return_value = mock_ctx

        result = await self.tool.execute(url="http://example.com/wiki")
        self.assertIn("Finally", result)
        self.assertEqual(mock_client.get.call_count, 3)


# ═══════════════════════════════════════════════════════════
# SSRF 重定向防护
# ═══════════════════════════════════════════════════════════

@patch("core.tools.fetch_url.HAS_CURL_CFFI", False)
@patch("core.tools.fetch_url.HAS_CLOUDSCRAPER", False)
class TestFetchUrlRedirectProtection(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tool = FetchUrlTool()

    def test_resolve_redirect_rejects_non_http_scheme(self):
        from core.tools.fetch_url import _resolve_redirect
        # file:// scheme 跳变必须被拒绝
        self.assertIsNone(_resolve_redirect("file:///etc/passwd", "https://a.com/x"))
        # 相对/绝对 http URL 正常解析
        self.assertEqual(
            _resolve_redirect("/wiki/Test", "https://a.com/path"),
            "https://a.com/wiki/Test",
        )
        self.assertEqual(
            _resolve_redirect("https://b.com/x", "https://a.com/path"),
            "https://b.com/x",
        )
        # 缺失 Location 返回 None
        self.assertIsNone(_resolve_redirect(None, "https://a.com/x"))

    @patch("httpx.AsyncClient")
    async def test_redirect_to_internal_ip_blocked(self, mock_client_class):
        """公网 URL 302 重定向到内网地址 → 逐跳校验拦截，不跟随"""
        def fake_assert(url):
            if "169.254" in url or "10.0.0" in url:
                return "目标地址为内网/保留地址，已拒绝访问"
            return None

        mock_client = MagicMock()
        # 第一跳返回 302 → Location 指向云元数据内网地址
        resp302 = _mock_httpx_resp(302)
        resp302.headers = {"location": "http://169.254.169.254/latest/meta-data/"}
        mock_client.get = AsyncMock(return_value=resp302)
        mock_ctx = MagicMock()
        mock_ctx.__aenter__ = AsyncMock(return_value=mock_client)
        mock_ctx.__aexit__ = AsyncMock(return_value=None)
        mock_client_class.return_value = mock_ctx

        with patch("core.tools.fetch_url._assert_public_url", side_effect=fake_assert):
            result = await self.tool.execute(url="http://example.com/redirect")
        # 未跟随到内网；返回拦截提示
        self.assertIn("内网/保留地址", result)
        self.assertNotIn("latest/meta-data", result)

    @patch("httpx.AsyncClient")
    async def test_redirect_chain_to_public_followed(self, mock_client_class):
        """公网 → 公网重定向正常跟随"""
        mock_client = MagicMock()
        resp302 = _mock_httpx_resp(302)
        resp302.headers = {"location": "http://example.com/final"}
        mock_client.get = AsyncMock(
            side_effect=[resp302, _mock_httpx_resp(200, text="<html>Final</html>")]
        )
        mock_ctx = MagicMock()
        mock_ctx.__aenter__ = AsyncMock(return_value=mock_client)
        mock_ctx.__aexit__ = AsyncMock(return_value=None)
        mock_client_class.return_value = mock_ctx

        result = await self.tool.execute(url="http://example.com/start")
        self.assertIn("Final", result)
        self.assertEqual(mock_client.get.call_count, 2)



class TestFetchUrlToolHeaders(unittest.TestCase):
    def setUp(self):
        self.tool = FetchUrlTool()

    def test_build_headers_default(self):
        headers = self.tool._build_headers()
        self.assertIn("Chrome/120", headers["User-Agent"])
        self.assertIn("Accept", headers)
        self.assertIn("Sec-Fetch-Dest", headers)

    def test_build_headers_custom_ua(self):
        headers = self.tool._build_headers(user_agent="CustomUA/1.0")
        self.assertEqual(headers["User-Agent"], "CustomUA/1.0")

    def test_referer_wiki_gg(self):
        self.assertEqual(
            self.tool._get_referer("https://oxygennotincluded.wiki.gg/wiki/Test"),
            "https://www.google.com/",
        )

    def test_referer_fandom(self):
        self.assertEqual(
            self.tool._get_referer("https://oxygennotincluded.fandom.com/zh/wiki/Test"),
            "https://www.google.com/",
        )

    def test_referer_bilibili(self):
        self.assertEqual(
            self.tool._get_referer("https://wiki.bilibili.com/test"),
            "https://www.bilibili.com/",
        )

    def test_referer_huijiwiki(self):
        self.assertEqual(
            self.tool._get_referer("https://oni.huijiwiki.com/wiki/分类:食物"),
            "https://www.google.com/",
        )

    def test_referer_default(self):
        self.assertEqual(
            self.tool._get_referer("https://example.com/page"),
            "https://www.google.com/",
        )

    def test_extract_root_domain_normal(self):
        self.assertEqual(
            self.tool._extract_root_domain("https://oxygennotincluded.wiki.gg/zh/wiki/食物"),
            "https://oxygennotincluded.wiki.gg",
        )

    def test_extract_root_domain_root_itself(self):
        self.assertEqual(
            self.tool._extract_root_domain("https://example.com"),
            "https://example.com",
        )

    def test_extract_root_domain_invalid(self):
        self.assertIsNone(self.tool._extract_root_domain(""))


# ═══════════════════════════════════════════════════════════
# MediaWiki API 直取（wiki.gg / huijiwiki，绕开 Cloudflare 页面挑战）
# ═══════════════════════════════════════════════════════════

@patch("core.tools.fetch_url._assert_public_url", return_value=None)
class TestFetchUrlToolMediaWiki(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tool = FetchUrlTool()

    @patch("utils.parser.bwiki_api_parser.parse_bwiki_page_by_api")
    async def test_mediawiki_site_uses_api(self, mock_parse, mock_ssrf):
        """wiki.gg 页面经 MediaWiki API 直取，成功时不再进入 curl 链路"""
        mock_parse.return_value = "【间歇泉】\n间歇泉相关内容"
        result = await self.tool.execute(
            "https://oxygennotincluded.wiki.gg/zh/wiki/%E9%97%B4%E6%AD%87%E6%B3%89"
        )
        mock_parse.assert_awaited_once()
        # 语言路径变体：site_url 必须带上 /zh 前缀（中文版 API 在 /zh/api.php）
        mock_parse.assert_awaited_once_with(
            "间歇泉", "https://oxygennotincluded.wiki.gg/zh", max_length=5000
        )
        self.assertIn("mediawiki_api", result)
        self.assertIn("间歇泉", result)

    @patch("utils.parser.bwiki_api_parser.parse_bwiki_page_by_api")
    async def test_mediawiki_english_url_no_lang_prefix(self, mock_parse, mock_ssrf):
        """无语言前缀的 /wiki/ 路径 → site_url 为站点根"""
        mock_parse.return_value = "【Temperature】\ncontent"
        await self.tool.execute(
            "https://oxygennotincluded.wiki.gg/wiki/Temperature"
        )
        mock_parse.assert_awaited_once_with(
            "Temperature", "https://oxygennotincluded.wiki.gg", max_length=5000
        )

    @patch("utils.parser.bwiki_api_parser.parse_bwiki_page_by_api")
    async def test_mediawiki_subpage_title_keeps_slashes(self, mock_parse, mock_ssrf):
        """子页面路径保留斜杠：/zh/wiki/A/B → page_title='A/B'"""
        mock_parse.return_value = "【A/B】\ncontent"
        await self.tool.execute(
            "https://oxygennotincluded.wiki.gg/zh/wiki/A/B"
        )
        mock_parse.assert_awaited_once_with(
            "A/B", "https://oxygennotincluded.wiki.gg/zh", max_length=5000
        )

    @patch("utils.parser.bwiki_api_parser.parse_bwiki_page_by_api")
    async def test_mediawiki_cf_challenge_short_circuits(self, mock_parse, mock_ssrf):
        """MediaWiki API 被 Cloudflare 交互式挑战拦截时，短路常规链路直接返回错误"""
        mock_parse.return_value = (
            "Wiki API 查询失败: API 请求失败: HTTP 403: "
            "<!DOCTYPE html><html><title>Just a moment...</title>"
        )
        result = await self.tool.execute(
            "https://oni.huijiwiki.com/wiki/%E8%BE%90%E5%B0%84"
        )
        self.assertIn("Cloudflare", result)
        self.assertIn("oni_wiki", result)
        # 未进入 curl / httpx 常规链路
        self.assertNotIn("方式:", result)

    @patch("core.tools.fetch_url.HAS_CURL_CFFI", False)
    @patch("core.tools.fetch_url.HAS_CLOUDSCRAPER", False)
    @patch("utils.parser.bwiki_api_parser.parse_bwiki_page_by_api",
           return_value="页面「X」不存在")
    @patch("httpx.AsyncClient")
    async def test_mediawiki_api_failure_falls_to_httpx(self, mock_client_class,
                                                        mock_parse, mock_ssrf):
        """MediaWiki API 未取到内容时，回退常规链路"""
        mock_client = MagicMock()
        mock_client.get = AsyncMock(return_value=_mock_httpx_resp(
            200, text="<html><body>常规链路内容</body></html>"))
        mock_ctx = MagicMock()
        mock_ctx.__aenter__ = AsyncMock(return_value=mock_client)
        mock_ctx.__aexit__ = AsyncMock(return_value=None)
        mock_client_class.return_value = mock_ctx

        result = await self.tool.execute(
            "https://oni.huijiwiki.com/wiki/%E7%9B%90%E6%B0%B4%E6%B3%89"
        )
        self.assertIn("常规链路内容", result)
        self.assertIn("方式: httpx", result)

    async def test_non_mediawiki_host_returns_none(self, mock_ssrf):
        """非 MediaWiki 站点跳过 API 分支"""
        result = await self.tool._fetch_via_mediawiki_api(
            "http://example.com/article", 5000,
        )
        self.assertIsNone(result)

    async def test_mediawiki_host_without_title_returns_none(self, mock_ssrf):
        """URL 无页面标题时返回 None"""
        result = await self.tool._fetch_via_mediawiki_api(
            "https://oxygennotincluded.wiki.gg/", 5000,
        )
        self.assertIsNone(result)

    async def test_mediawiki_lang_prefix_without_title_returns_none(self, mock_ssrf):
        """/zh/wiki/ 结尾（无标题）返回 None，而非把 wiki 当标题"""
        result = await self.tool._fetch_via_mediawiki_api(
            "https://oxygennotincluded.wiki.gg/zh/wiki/", 5000,
        )
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
