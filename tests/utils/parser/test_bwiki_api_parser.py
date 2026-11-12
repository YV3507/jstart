#!/usr/bin/env python3
# tests/utils/test_bwiki_api_parser.py
"""
测试 bwiki_api_parser.py 中的函数
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from utils.parser.bwiki_api_parser import (
    BWikiAPIError,
    BWikiPageUnavailableError,
    extract_description,
    extract_infobox_from_html,
    extract_title_from_wikitext,
    fetch_page_categories,
    fetch_wikitext,
    fetch_wikitext_with_meta,
    parse_bwiki_page_by_api,
    parse_bwiki_page_from_url,
    search_bwiki_page,
    strip_wiki_markup,
    wikitext_to_plain_text,
)

SAMPLE_WIKITEXT = """{{Version|QLM3}}
{{Resource infobox
| name = 钨
| image = Tungsten.png
| caption = 钨是一种高熔点的[[金属]]。
}}

'''钨'''是一种[[精炼金属]]，由[[钨华]]在[[熔炼炉]]中提炼而来。

== 用途 ==
* [[钨]]可作为[[固燃推进器]]的燃料，每周期消耗 1.5 千克。

== 生产 ==
* [[熔炼炉]]：100 千克 [[钨华]] → 25 千克 [[钨]]
"""

SAMPLE_HTML = """
<table class="infobox">
<tr><th class="infobox-th">名称</th><td class="infobox-td">钨</td></tr>
<tr><th class="infobox-th">熔点</th><td class="infobox-td">3422.0°C</td></tr>
</table>
"""


class TestBWikiApiParserCore(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        pass

    async def asyncTearDown(self):
        pass

    def test_extract_title_from_wikitext(self):
        title = extract_title_from_wikitext(SAMPLE_WIKITEXT, "钨")
        self.assertEqual(title, "钨")

    def test_extract_title_fallback(self):
        title = extract_title_from_wikitext("no heading here", "fallback")
        self.assertEqual(title, "fallback")

    def test_extract_description(self):
        desc = extract_description(SAMPLE_WIKITEXT)
        self.assertIn("钨", desc)
        self.assertLessEqual(len(desc), 200)

    def test_extract_description_empty(self):
        desc = extract_description("{{template}}")
        self.assertEqual(desc, "无描述")

    def test_wikitext_to_plain_text_strips_templates(self):
        result = wikitext_to_plain_text(SAMPLE_WIKITEXT)
        self.assertNotIn("{{Version", result)
        self.assertIn("钨", result)

    def test_wikitext_to_plain_text_max_length(self):
        long_text = "Hello World! " * 200
        result = wikitext_to_plain_text(long_text, max_length=100)
        self.assertLessEqual(len(result), 103)

    def test_extract_infobox_from_html(self):
        result = extract_infobox_from_html(SAMPLE_HTML)
        self.assertIn("名称", result)
        self.assertEqual(result["名称"], "钨")

    def test_extract_infobox_from_none_html(self):
        result = extract_infobox_from_html(None)
        self.assertEqual(result, {})

    def test_extract_infobox_from_empty_html(self):
        result = extract_infobox_from_html("")
        self.assertEqual(result, {})

    @patch("httpx.AsyncClient")
    async def test_fetch_wikitext_success(self, mock_client_class):
        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "query": {
                "pages": {
                    "1": {
                        "pageid": 1,
                        "title": "钨",
                        "revisions": [{"*": SAMPLE_WIKITEXT}]
                    }
                }
            }
        }
        mock_client.__aenter__.return_value.get = AsyncMock(return_value=mock_response)
        mock_client_class.return_value = mock_client

        result = await fetch_wikitext("钨")
        self.assertIsNotNone(result)
        assert isinstance(result, str)
        self.assertIn("钨", result)

    @patch("httpx.AsyncClient")
    async def test_fetch_wikitext_page_not_found(self, mock_client_class):
        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "query": {
                "pages": {
                    "-1": {
                        "pageid": -1,
                        "title": "不存在的页面",
                        "missing": ""
                    }
                }
            }
        }
        mock_client.__aenter__.return_value.get = AsyncMock(return_value=mock_response)
        mock_client_class.return_value = mock_client

        result = await fetch_wikitext("不存在的页面")
        self.assertIsNone(result)

    @patch("httpx.AsyncClient")
    async def test_fetch_wikitext_http_error(self, mock_client_class):
        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.status_code = 500
        mock_response.text = "Internal Server Error"
        mock_client.__aenter__.return_value.get = AsyncMock(return_value=mock_response)
        mock_client_class.return_value = mock_client

        from utils.parser.bwiki_api_parser import BWikiAPIError
        with self.assertRaises(BWikiAPIError):
            await fetch_wikitext("钨")

    @patch("utils.parser.bwiki_api_parser.fetch_wikitext_with_meta")
    @patch("utils.parser.bwiki_api_parser.fetch_page_html")
    async def test_parse_bwiki_page_by_api(self, mock_fetch_html, mock_fetch_meta):
        mock_fetch_meta.return_value = (SAMPLE_WIKITEXT, "钨")
        mock_fetch_html.return_value = SAMPLE_HTML

        result = await parse_bwiki_page_by_api("钨")
        self.assertTrue(result.startswith("【钨】"))
        self.assertIn("钨", result)

    @patch("utils.parser.bwiki_api_parser.fetch_wikitext_with_meta")
    async def test_parse_bwiki_page_by_api_not_found(self, mock_fetch_meta):
        mock_fetch_meta.return_value = (None, "")

        result = await parse_bwiki_page_by_api("不存在的页面")
        self.assertIn("不存在", result)

    @patch("utils.parser.bwiki_api_parser.fetch_wikitext_with_meta")
    @patch("utils.parser.bwiki_api_parser.fetch_page_html")
    async def test_parse_uses_api_resolved_title(self, mock_fetch_html, mock_fetch_meta):
        """重定向：查"太空服"拿到"气压服"页面 → 标题取 API 规范化页名，而非正文加粗文本"""
        wikitext = "'''{{PAGENAME}}'''是一种装备。"
        mock_fetch_meta.return_value = (wikitext, "气压服")
        mock_fetch_html.return_value = None

        result = await parse_bwiki_page_by_api("太空服")
        self.assertTrue(result.startswith("【气压服】"), result[:40])

    @patch("utils.parser.bwiki_api_parser.fetch_wikitext_with_meta")
    @patch("utils.parser.bwiki_api_parser.fetch_page_html")
    async def test_parse_strips_wikilink_from_body_title(
        self, mock_fetch_html, mock_fetch_meta
    ):
        """API 标题缺失时回落到正文标题，且必须去掉 [[..]] 标记"""
        mock_fetch_meta.return_value = ("'''[[精炼金属]]'''是一种资源类型。", "")
        mock_fetch_html.return_value = None

        result = await parse_bwiki_page_by_api("精炼金属")
        self.assertTrue(result.startswith("【精炼金属】"), result[:40])
        self.assertNotIn("[[", result[:20])

    @patch("utils.parser.bwiki_api_parser.fetch_wikitext_with_meta")
    @patch("utils.parser.bwiki_api_parser.fetch_page_html")
    async def test_parse_bwiki_page_by_api_infobox_included(self, mock_fetch_html, mock_fetch_meta):
        mock_fetch_meta.return_value = (SAMPLE_WIKITEXT, "钨")
        mock_fetch_html.return_value = SAMPLE_HTML

        result = await parse_bwiki_page_by_api("钨")
        self.assertIn("名称", result)
        self.assertIn("钨", result)

    @patch("utils.parser.bwiki_api_parser.parse_bwiki_page_by_api")
    async def test_parse_bwiki_page_from_url(self, mock_parse):
        mock_parse.return_value = "【钨】\n钨是一种精炼金属"

        url = "https://wiki.biligame.com/oni/%E9%92%A8"
        result = await parse_bwiki_page_from_url(url)
        self.assertIn("钨", result)

    @patch("utils.parser.bwiki_api_parser.parse_bwiki_page_by_api")
    async def test_parse_bwiki_page_from_url_with_query(self, mock_parse):
        mock_parse.return_value = "【钨】\n测试结果"

        url = "https://wiki.biligame.com/oni/%E9%92%A8?action=raw"
        result = await parse_bwiki_page_from_url(url)
        self.assertIn("钨", result)
        mock_parse.assert_called_once()


class TestSearchStatusAndWikiMarkup(unittest.IsolatedAsyncioTestCase):
    """opensearch 三态语义 + 标题 wiki 标记净化。

    这两件事共同支撑 query_oni_wiki 的删除防线：
      - 搜索**请求失败**必须与"确实没有候选"区分（实测 bwiki opensearch 会返回
        HTTP 567），否则网络抖动会被误判成"页面已被删除"；
      - 页面标题若带 `[[..]]` 标记，落库后 front-matter 的 title 被污染，
        且后续所有按标题的精确匹配（更新/删除/改名）全部失效。
    """

    @staticmethod
    def _patch_search(mock_client_class, payload, status_code=200):
        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.status_code = status_code
        mock_response.json.return_value = payload
        mock_client.__aenter__.return_value.get = AsyncMock(return_value=mock_response)
        mock_client_class.return_value = mock_client

    @patch("httpx.AsyncClient")
    async def test_search_http_error_returns_none(self, mock_client_class):
        """请求失败（如实测的 HTTP 567）→ None（不确定），不得当作"无候选" """
        self._patch_search(mock_client_class, ["氧气", [], [], []], status_code=567)
        self.assertIsNone(await search_bwiki_page("氧气"))

    @patch("httpx.AsyncClient")
    async def test_search_exception_returns_none(self, mock_client_class):
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value.get = AsyncMock(
            side_effect=RuntimeError("boom")
        )
        mock_client_class.return_value = mock_client
        self.assertIsNone(await search_bwiki_page("氧气"))

    @patch("httpx.AsyncClient")
    async def test_search_no_candidate_returns_empty_list(self, mock_client_class):
        """请求成功但无候选 → 空列表（可用于佐证词条不存在）"""
        self._patch_search(mock_client_class, ["不存在", [], [], []])
        self.assertEqual(await search_bwiki_page("不存在"), [])

    def test_strip_wiki_markup_link_and_bold(self):
        self.assertEqual(strip_wiki_markup("[[精炼金属]]"), "精炼金属")
        self.assertEqual(strip_wiki_markup("[[氧气|Oxygen]]"), "Oxygen")
        self.assertEqual(strip_wiki_markup("'''[[精炼金属]]'''"), "精炼金属")
        self.assertEqual(strip_wiki_markup("{{模板}}"), "")
        self.assertEqual(strip_wiki_markup("普通标题"), "普通标题")

    def test_extract_title_strips_wikilink(self):
        """Wiki 正文常写 '''[[精炼金属]]'''：标题不得带 [[]] 落库"""
        wikitext = "'''[[精炼金属]]'''是一种资源类型。"
        self.assertEqual(extract_title_from_wikitext(wikitext, "精炼金属"), "精炼金属")

    def test_extract_title_falls_back_when_markup_only(self):
        self.assertEqual(
            extract_title_from_wikitext("'''{{模板}}'''", "兜底标题"), "兜底标题"
        )

    @patch("httpx.AsyncClient")
    async def test_fetch_wikitext_without_revisions_raises_unavailable(
        self, mock_client_class
    ):
        """HTTP 200 但没有 revisions → "不确定"，绝不当成"页面不存在"（返回 None）"""
        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "query": {"pages": {"1": {"pageid": 1, "title": "氧气"}}}
        }
        mock_client.__aenter__.return_value.get = AsyncMock(return_value=mock_response)
        mock_client_class.return_value = mock_client

        with self.assertRaises(BWikiPageUnavailableError):
            await fetch_wikitext("氧气")

    @patch("utils.parser.bwiki_api_parser.fetch_wikitext_with_meta")
    async def test_parse_unavailable_not_reported_as_missing(self, mock_fetch_meta):
        """不确定状态的错误文案不得含"不存在"，否则调用方会误删本地副本"""
        mock_fetch_meta.side_effect = BWikiPageUnavailableError(
            "页面「氧气」未返回正文内容"
        )
        result = await parse_bwiki_page_by_api("氧气")
        self.assertIn("Wiki API 查询失败", result)
        self.assertNotIn("不存在", result)

    def test_fetch_wikitext_unavailable_is_bwiki_api_error(self):
        """BWikiPageUnavailableError 是 BWikiAPIError 子类（兼容既有调用方）"""
        self.assertTrue(issubclass(BWikiPageUnavailableError, BWikiAPIError))

    @patch("httpx.AsyncClient")
    async def test_fetch_wikitext_with_meta_returns_resolved_title(
        self, mock_client_class
    ):
        """重定向：请求"太空服"，API 回报的规范化标题是"气压服"（改名判定依据）"""
        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "query": {
                "redirects": [{"from": "太空服", "to": "气压服"}],
                "pages": {
                    "1": {
                        "pageid": 1,
                        "title": "气压服",
                        "revisions": [{"*": "'''气压服'''是一种装备。"}],
                    }
                },
            }
        }
        mock_client.__aenter__.return_value.get = AsyncMock(return_value=mock_response)
        mock_client_class.return_value = mock_client

        wikitext, title = await fetch_wikitext_with_meta("太空服")
        if wikitext is None:      # 收窄 Optional（self.fail 为 NoReturn，类型检查器可识别）
            self.fail("应取到正文（重定向页面）")
        self.assertIn("气压服", wikitext)
        self.assertEqual(title, "气压服")

    @patch("httpx.AsyncClient")
    async def test_fetch_wikitext_with_meta_missing_page(self, mock_client_class):
        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "query": {"pages": {"-1": {"pageid": -1, "title": "X", "missing": ""}}}
        }
        mock_client.__aenter__.return_value.get = AsyncMock(return_value=mock_response)
        mock_client_class.return_value = mock_client

        self.assertEqual(await fetch_wikitext_with_meta("X"), (None, ""))


class TestFetchPageCategories(unittest.IsolatedAsyncioTestCase):
    """页面分类拉取（新词条按分类路由落位的依据）"""

    @staticmethod
    def _patch_client(mock_client_class, payload, status_code=200):
        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.status_code = status_code
        mock_response.json.return_value = payload
        mock_client.__aenter__.return_value.get = AsyncMock(return_value=mock_response)
        mock_client_class.return_value = mock_client

    @patch("httpx.AsyncClient")
    async def test_categories_stripped_of_namespace(self, mock_client_class):
        self._patch_client(mock_client_class, {
            "query": {"pages": {"1": {"categories": [
                {"title": "Category:资源"},
                {"title": "分类:气体"},
            ]}}}
        })
        result = await fetch_page_categories("氧气")
        self.assertEqual(result, ["资源", "气体"])

    @patch("httpx.AsyncClient")
    async def test_missing_page_returns_empty(self, mock_client_class):
        self._patch_client(mock_client_class, {
            "query": {"pages": {"-1": {"missing": ""}}}
        })
        self.assertEqual(await fetch_page_categories("不存在"), [])

    @patch("httpx.AsyncClient")
    async def test_http_error_returns_empty(self, mock_client_class):
        self._patch_client(mock_client_class, {}, status_code=503)
        self.assertEqual(await fetch_page_categories("氧气"), [])

    @patch("httpx.AsyncClient")
    async def test_request_exception_returns_empty(self, mock_client_class):
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value.get = AsyncMock(side_effect=RuntimeError("boom"))
        mock_client_class.return_value = mock_client
        self.assertEqual(await fetch_page_categories("氧气"), [])


if __name__ == "__main__":
    unittest.main()
