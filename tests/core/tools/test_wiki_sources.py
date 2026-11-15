#!/usr/bin/env python3
# tests/core/tools/test_wiki_sources.py
"""测试多源链的站点描述（utils/wiki_sources.py）与 TLS 指纹客户端约定。

背景（2026-11 线上问题）：wiki.gg 的 Cloudflare 同时拦了两种请求——
  - 预热地址误用 `/zh/wiki/` 目录页（本身 403）；
  - 强行覆盖 User-Agent 造成 UA 与 TLS 指纹版本不一致（403）。
本文件把这两条约束固化为回归测试。
"""

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from utils.wiki_http import _BROWSER_HEADERS
from utils.wiki_sources import BWIKI, WIKIGG, WikiSource


class TestWarmupUrl(unittest.TestCase):
    def test_wiki_gg_warmup_is_origin_not_directory(self):
        self.assertEqual(WIKIGG.warmup_url, "https://oxygennotincluded.wiki.gg/")

    def test_bwiki_warmup_is_origin(self):
        self.assertEqual(BWIKI.warmup_url, "https://wiki.biligame.com/")

    def test_custom_source_without_api_base_uses_article_origin(self):
        source = WikiSource(
            id="x",
            api_base="",
            article_base="https://example.com/wiki",
        )
        self.assertEqual(source.warmup_url, "https://example.com/")

    def test_article_url_still_encodes_title(self):
        self.assertEqual(
            WIKIGG.article_url("氧气"),
            "https://oxygennotincluded.wiki.gg/zh/wiki/%E6%B0%A7%E6%B0%94",
        )


class TestBrowserHeaders(unittest.TestCase):
    def test_no_user_agent_override(self):
        """不得覆盖 UA：impersonate 自带与 TLS 指纹一致的 UA。"""
        self.assertNotIn("User-Agent", _BROWSER_HEADERS)
        self.assertNotIn("user-agent", {k.lower() for k in _BROWSER_HEADERS})

    def test_accept_language_present(self):
        self.assertIn("Accept-Language", _BROWSER_HEADERS)


if __name__ == "__main__":
    unittest.main()
