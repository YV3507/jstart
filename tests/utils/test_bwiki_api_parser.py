#!/usr/bin/env python3
# tests/utils/test_bwiki_api_parser.py
"""
测试 bwiki_api_parser.py 中的函数
"""
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from utils.parser.bwiki_api_parser import (
    fetch_wikitext,
    extract_title_from_wikitext,
    extract_description,
    wikitext_to_plain_text,
    parse_bwiki_page_by_api,
    parse_bwiki_page_from_url,
    extract_infobox_from_html,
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

    @patch('utils.parser.bwiki_api_parser.httpx.AsyncClient')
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

    @patch('utils.parser.bwiki_api_parser.httpx.AsyncClient')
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

    @patch('utils.parser.bwiki_api_parser.httpx.AsyncClient')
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

    @patch('utils.parser.bwiki_api_parser.fetch_wikitext')
    @patch('utils.parser.bwiki_api_parser.fetch_page_html')
    async def test_parse_bwiki_page_by_api(self, mock_fetch_html, mock_fetch_wikitext):
        mock_fetch_wikitext.return_value = SAMPLE_WIKITEXT
        mock_fetch_html.return_value = SAMPLE_HTML

        result = await parse_bwiki_page_by_api("钨")
        self.assertTrue(result.startswith("【钨】"))
        self.assertIn("钨", result)

    @patch('utils.parser.bwiki_api_parser.fetch_wikitext')
    async def test_parse_bwiki_page_by_api_not_found(self, mock_fetch_wikitext):
        mock_fetch_wikitext.return_value = None

        result = await parse_bwiki_page_by_api("不存在的页面")
        self.assertIn("不存在", result)

    @patch('utils.parser.bwiki_api_parser.fetch_wikitext')
    @patch('utils.parser.bwiki_api_parser.fetch_page_html')
    async def test_parse_bwiki_page_by_api_infobox_included(self, mock_fetch_html, mock_fetch_wikitext):
        mock_fetch_wikitext.return_value = SAMPLE_WIKITEXT
        mock_fetch_html.return_value = SAMPLE_HTML

        result = await parse_bwiki_page_by_api("钨")
        self.assertIn("名称", result)
        self.assertIn("钨", result)

    @patch('utils.parser.bwiki_api_parser.parse_bwiki_page_by_api')
    async def test_parse_bwiki_page_from_url(self, mock_parse):
        mock_parse.return_value = "【钨】\n钨是一种精炼金属"

        url = "https://wiki.biligame.com/oni/%E9%92%A8"
        result = await parse_bwiki_page_from_url(url)
        self.assertIn("钨", result)

    @patch('utils.parser.bwiki_api_parser.parse_bwiki_page_by_api')
    async def test_parse_bwiki_page_from_url_with_query(self, mock_parse):
        mock_parse.return_value = "【钨】\n测试结果"

        url = "https://wiki.biligame.com/oni/%E9%92%A8?action=raw"
        result = await parse_bwiki_page_from_url(url)
        self.assertIn("钨", result)
        mock_parse.assert_called_once()


if __name__ == "__main__":
    unittest.main()
