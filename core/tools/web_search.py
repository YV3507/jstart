# core/tools/web_search.py
"""
联网搜索工具，支持阿里云 IQS、DuckDuckGo、Brave、Tavily 等引擎。
默认使用阿里云 IQS 以提供国内稳定的搜索结果。
"""

import re
from typing import List, Dict, Any, Optional

import httpx

from core.config_view import ToolConfig
from core.tools.base import BaseTool
from utils.infra.logger import logger
from utils.network.aliyun_iqs import search_aliyun_iqs


def _get_cfg() -> ToolConfig:
    return ToolConfig.from_global()

class WebSearchTool(BaseTool):
    """联网搜索工具，从互联网检索实时信息"""

    name = "web_search"
    description = (
        "搜索互联网获取实时信息。当用户询问需要最新信息、事实验证、新闻、实时数据、"
        "或者你的内部知识无法回答的问题时，可以使用此工具。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "搜索关键词，应简洁明了，2-5个词为佳"
            }
        },
        "required": ["query"]
    }

    async def execute(self, query: str, **kwargs) -> str:  # type: ignore[override]
        """执行搜索并返回格式化结果"""
        cfg = _get_cfg()
        if not cfg.enable_web_search:
            return "联网搜索功能未启用，请稍后再试。"

        engine = cfg.web_search_api_type.lower()
        results = None
        try:
            if engine == "aliyun_iqs":
                results = await self._search_aliyun_iqs(query)
            elif engine == "duckduckgo":
                results = await self._search_duckduckgo(query)
            elif engine == "brave":
                results = await self._search_brave(query)
            elif engine == "tavily":
                results = await self._search_tavily(query)
            else:
                logger.warning(f"未知的搜索引擎类型: {engine}，回退到 DuckDuckGo")
                results = await self._search_duckduckgo(query)
        except Exception as e:
            logger.error(f"搜索过程中发生异常: {e}")
            return f"搜索服务暂时不可用，请稍后再试。（错误：{str(e)[:50]}）"

        if results is None:
            return "搜索服务响应异常，请稍后再试。"
        if not results:
            return f"未找到与「{query}」相关的搜索结果。"

        return self._format_results(query, results)

    # ------------------- 阿里云 IQS (官方API) -------------------
    async def _search_aliyun_iqs(self, query: str) -> Optional[List[Dict[str, str]]]:
        """调用阿里云 IQS 统一搜索 API（使用独立模块）"""
        return await search_aliyun_iqs(query)

    def _parse_aliyun_iqs_response(self, data: Dict[str, Any]) -> List[Dict[str, str]]:
        """解析阿里云 IQS 返回的 JSON 数据"""
        results = []
        # 响应结构：{"pageItems": [{"title": "...", "link": "...", "snippet": "...", ...}]}
        page_items = data.get("pageItems", [])
        for item in page_items[:_get_cfg().web_search_max_results]:
            results.append({
                "title": item.get("title", ""),
                "url": item.get("link", item.get("url", "")),
                "snippet": item.get("snippet", ""),
                "authority_score": item.get("websiteAuthorityScore")
            })
        return results

    # ------------------- DuckDuckGo (免费备用) -------------------
    async def _search_duckduckgo(self, query: str) -> Optional[List[Dict[str, str]]]:
        """DuckDuckGo HTML 搜索（免费，无需 API Key）"""
        url = "https://html.duckduckgo.com/html/"
        headers = {
            "User-Agent": _get_cfg().web_search_user_agent,
            "Content-Type": "application/x-www-form-urlencoded"
        }
        data = {"q": query}

        try:
            async with httpx.AsyncClient(timeout=_get_cfg().web_search_request_timeout) as client:
                resp = await client.post(url, headers=headers, data=data)
                if resp.status_code != 200:
                    logger.error(f"DuckDuckGo 返回非200状态码: {resp.status_code}")
                    return None
                return self._parse_duckduckgo_html(resp.text)
        except Exception as e:
            logger.error(f"DuckDuckGo 搜索失败: {e}")
            return None

    def _parse_duckduckgo_html(self, html: str) -> List[Dict[str, str]]:
        """解析 DuckDuckGo 搜索结果 HTML（简化版）"""
        results = []
        # 匹配结果块的正则表达式
        pattern = r'<a rel="nofollow" class="result__a" href="([^"]+)".*?>(.*?)</a>.*?<a class="result__snippet".*?>(.*?)</a>'
        matches = re.findall(pattern, html, re.DOTALL)

        for url, title, snippet in matches[:_get_cfg().web_search_max_results]:
            title = re.sub(r'<[^>]+>', '', title).strip()
            snippet = re.sub(r'<[^>]+>', '', snippet).strip()
            results.append({
                "title": title,
                "url": url,
                "snippet": snippet
            })
        return results

    # ------------------- Brave Search API -------------------
    async def _search_brave(self, query: str) -> Optional[List[Dict[str, str]]]:
        """Brave Search API（需要 API Key）"""
        cfg = _get_cfg()
        if not cfg.brave_search_api_key:
            logger.warning("Brave API Key 未配置")
            return None

        url = "https://api.search.brave.com/res/v1/web/search"
        headers = {
            "Accept": "application/json",
            "X-Subscription-Token": cfg.brave_search_api_key
        }
        params = {"q": query, "count": cfg.web_search_max_results}

        try:
            async with httpx.AsyncClient(timeout=cfg.web_search_request_timeout) as client:
                resp = await client.get(url, headers=headers, params=params)
                if resp.status_code != 200:
                    logger.error(f"Brave API 错误: {resp.status_code}")
                    return None
                data = resp.json()
                results = []
                for item in data.get("web", {}).get("results", []):
                    results.append({
                        "title": item.get("title", ""),
                        "url": item.get("url", ""),
                        "snippet": item.get("description", "")
                    })
                    if len(results) >= cfg.web_search_max_results:
                        break
                return results
        except Exception as e:
            logger.error(f"Brave 搜索失败: {e}")
            return None

    # ------------------- Tavily API -------------------
    async def _search_tavily(self, query: str) -> Optional[List[Dict[str, str]]]:
        """Tavily AI Search API (需要 API Key) - 修正版"""
        cfg = _get_cfg()
        if not cfg.tavily_api_key:
            logger.warning("Tavily API Key 未配置")
            return None

        url = "https://api.tavily.com/search"
        headers = {
            "Content-Type": "application/json",
            # 修正1: API Key 必须通过 Header 传递
            "Authorization": f"Bearer {cfg.tavily_api_key}"
        }

        # 构建请求体，移除了 "api_key"
        payload = {
            "query": query,
            "search_depth": cfg.tavily_search_depth or "basic",  # 优化1: 从配置读取
            "max_results": cfg.web_search_max_results,
            "include_answer": False,
            # 安全特性：利用黑白名单控制搜索范围
            "include_domains": cfg.tavily_include_domains or [],  # 优化2: 可信域名白名单
            "exclude_domains": cfg.tavily_exclude_domains or [],  # 优化3: 域名黑名单
            # 可选：增强国内用户搜索相关性
            "country": cfg.tavily_search_country or "",  # 优化4: 如设置为 "china"
        }

        # 移除值为空或None的可选参数，保持请求体整洁
        payload = {k: v for k, v in payload.items() if v not in [None, "", []]}

        try:
            async with httpx.AsyncClient(timeout=cfg.web_search_request_timeout) as client:
                resp = await client.post(url, headers=headers, json=payload)
                
                # 检查HTTP状态
                if resp.status_code != 200:
                    logger.error(f"Tavily API 错误: {resp.status_code}")
                    return None

                data = resp.json()

                # 优化5: 检查响应体内的错误
                if "error" in data:
                    logger.error(f"Tavily API 返回错误: {data['error']}")
                    return None

                results = []
                for item in data.get("results", []):
                    results.append({
                        "title": item.get("title", ""),
                        "url": item.get("url", ""),
                        "snippet": item.get("content", "") # 文档中字段名是 'content'
                    })
                    if len(results) >= cfg.web_search_max_results:
                        break
                return results
        except Exception as e:
            logger.error(f"Tavily 搜索失败: {e}")
            return None

    # ------------------- 格式化输出（含硬预算限制） -------------------
    def _format_results(self, query: str, results: List[Dict[str, str]]) -> str:
        """
        格式化搜索结果，应用信息量硬限制（总字符预算）。
        """
        cfg = _get_cfg()
        total_budget = cfg.web_search_total_budget
        max_per_result = cfg.web_search_max_content_len

        lines = [f"搜索「{query}」的结果："]
        current_total = 0

        for i, r in enumerate(results, 1):
            title = r["title"][:100] if len(r["title"]) > 100 else r["title"]
            snippet = r["snippet"]
            if len(snippet) > max_per_result:
                snippet = snippet[:max_per_result] + "..."

            entry = f"\n{i}. 【{title}】\n   {snippet}\n   来源：{r['url']}"

            if current_total + len(entry) > total_budget:
                remaining = total_budget - current_total
                if remaining > 50:
                    entry = entry[:remaining] + "..."
                else:
                    break

            lines.append(entry)
            current_total += len(entry)

        return "\n".join(lines)