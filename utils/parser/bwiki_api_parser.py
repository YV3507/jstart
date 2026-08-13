# utils/parser/bwiki_api_parser.py
"""
缺氧 Wiki (bwiki) MediaWiki API 解析器（稳定增强版）。
获取页面 Wikitext 转换为纯文本摘要，同时通过 HTML 解析提取信息框中的结构化数据。
"""

import re
import urllib.parse

from bs4 import BeautifulSoup

from utils.infra.logger import logger
from utils.network.http_client import (
    DEFAULT_TIMEOUT,
    MEDIUM_TIMEOUT,
    build_async_client,
)


class BWikiAPIError(Exception):
    """bwiki MediaWiki API 请求/解析失败时抛出的异常。"""
    pass


async def fetch_wikitext(page_title: str, site_url: str = "https://wiki.biligame.com/oni") -> str | None:
    """
    通过 MediaWiki API 获取页面的 Wikitext 原始内容。

    Args:
        page_title: 页面标题（如 "隔热砖"）
        site_url: bwiki 站点地址，默认缺氧 Wiki

    Returns:
        Wikitext 字符串，页面不存在时返回 None

    Raises:
        BWikiAPIError: API 请求失败（HTTP 错误、解析错误等）
    """
    api_url = f"{site_url.rstrip('/')}/api.php"
    params = {
        "action": "query",
        "titles": page_title,
        "prop": "revisions",
        "rvprop": "content",
        "format": "json",
        "redirects": "1",
    }
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Referer": site_url,
    }
    logger.info(f"[BWiki API] 请求页面: {page_title}, URL: {api_url}")
    async with build_async_client(timeout=MEDIUM_TIMEOUT, follow_redirects=True) as client:
        try:
            resp = await client.get(api_url, params=params, headers=headers)
            if resp.status_code != 200:
                raise BWikiAPIError(f"HTTP {resp.status_code}: {resp.text[:200]}")
            data = resp.json()
        except Exception as e:
            logger.error(f"[BWiki API] 请求失败: {e}")
            raise BWikiAPIError(f"API 请求失败: {e}") from None
    if "error" in data:
        error_info = data["error"]
        if "missingtitle" in str(error_info):
            logger.warning(f"[BWiki API] 页面不存在: {page_title}")
            return None
        raise BWikiAPIError(f"API 错误: {error_info}")
    pages = data.get("query", {}).get("pages", {})
    for page_id, page_info in pages.items():
        if page_id == "-1":
            logger.warning(f"[BWiki API] 页面不存在 (ID -1): {page_title}")
            return None
        revisions = page_info.get("revisions", [])
        if revisions and "*" in revisions[0]:
            wikitext = revisions[0]["*"]
            logger.info(f"[BWiki API] 成功获取 Wikitext，长度 {len(wikitext)} 字符")
            return wikitext
    logger.warning(f"[BWiki API] 未找到页面内容: {page_title}")
    return None


async def fetch_page_html(page_title: str, site_url: str = "https://wiki.biligame.com/oni") -> str | None:
    """
    通过 MediaWiki parse API 获取页面渲染后的 HTML。

    Args:
        page_title: 页面标题
        site_url: bwiki 站点地址

    Returns:
        HTML 字符串，失败时返回 None
    """
    api_url = f"{site_url.rstrip('/')}/api.php"
    params = {
        "action": "parse",
        "page": page_title,
        "format": "json",
        "prop": "text",
    }
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "application/json",
    }
    logger.info(f"[BWiki API] 请求页面 HTML: {page_title}")
    try:
        async with build_async_client(timeout=MEDIUM_TIMEOUT) as client:
            resp = await client.get(api_url, params=params, headers=headers)
            if resp.status_code != 200:
                logger.warning(f"[BWiki API] HTML 请求失败: HTTP {resp.status_code}")
                return None
            data = resp.json()
            if "error" in data:
                logger.warning(f"[BWiki API] HTML 解析错误: {data['error']}")
                return None
            html = data["parse"]["text"]["*"]
            logger.info(f"[BWiki API] 成功获取 HTML，长度 {len(html)} 字符")
            return html
    except Exception as e:
        logger.error(f"[BWiki API] 获取 HTML 异常: {e}")
        return None


def extract_infobox_from_html(html: str | None) -> dict[str, str]:
    """
    从页面 HTML 中解析信息框（.infobox table）的结构化数据。

    同时支持传统表格布局和 CSS Grid 布局的信息框。

    Args:
        html: 页面 HTML 字符串，可为 None

    Returns:
        {属性名: 属性值} 字典，无信息框时返回空字典
    """
    if not html:
        return {}
    soup = BeautifulSoup(html, "html.parser")
    infobox = soup.find("table", class_="infobox")
    if not infobox:
        logger.debug("[BWiki API] 未找到 .infobox 表格")
        return {}
    result = {}
    for tr in infobox.find_all("tr"):
        th = tr.find("th", class_="infobox-th")
        td = tr.find("td", class_="infobox-td")
        if th and td:
            key = th.get_text(strip=True)
            key = re.sub(r"\n.*", "", key).strip()
            value = td.get_text(strip=True)
            if key and value:
                result[key] = value
    grid_rows = infobox.select('div[style*="display:grid"]')
    for row in grid_rows:
        th = row.find("div", class_="infobox-th")
        td = row.find("div", class_="infobox-td")
        if th and td:
            key = th.get_text(strip=True)
            key = re.sub(r"\n.*", "", key).strip()
            if not key:
                continue
            value = td.get_text(strip=True)
            value = re.sub(r"\s+", " ", value).strip()
            if value:
                result[key] = value
    logger.info(f"[BWiki API] 从 HTML 提取到 {len(result)} 个信息框属性")
    if result:
        logger.debug(f"[BWiki API] 属性示例: {list(result.items())[:3]}")
    return result


def extract_title_from_wikitext(wikitext: str, fallback_title: str = "") -> str:
    """
    从 Wikitext 中提取页面标题。

    优先匹配一级标题（= 标题 =），其次匹配加粗文本（'''标题'''）。

    Args:
        wikitext: MediaWiki 原始文本
        fallback_title: 未匹配到标题时的默认值

    Returns:
        提取到的标题字符串
    """
    match = re.search(r"^\s*=\s*([^=]+?)\s*=\s*$", wikitext, re.MULTILINE)
    if match:
        return match.group(1).strip()
    match = re.search(r"'''(.+?)'''", wikitext)
    if match:
        return match.group(1).strip()
    return fallback_title


def extract_description(wikitext: str, max_length: int = 200) -> str:
    """
    从 Wikitext 中提取简短描述。

    去除模板、注释、Wiki 链接格式后，取第一个句号/问号/感叹号前的文本。
    适用于搜索结果摘要。

    Args:
        wikitext: MediaWiki 原始文本
        max_length: 最大字符数，超长截断

    Returns:
        纯文本描述字符串
    """
    text = re.sub(r"{{[^{}]*}}", "", wikitext)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    text = re.sub(r"\[\[([^\]|]+)(?:\|[^\]]+)?\]\]", r"\1", text)
    text = re.sub(r"'''(.+?)'''", r"\1", text)
    text = re.sub(r"''(.+?)''", r"\1", text)
    text = re.sub(r"\s+", " ", text).strip()
    for punct in ("。", "？", "！"):
        idx = text.find(punct)
        if idx != -1:
            text = text[:idx+1]
            break
    if len(text) > max_length:
        text = text[:max_length] + "..."
    return text or "无描述"


def wikitext_to_plain_text(wikitext: str, max_length: int = 1500) -> str:
    """
    将 Wikitext 转换为可读纯文本。

    处理：去除模板/注释/Wiki 链接/Wiki 加粗、章节标题标记化、列表转文本。

    Args:
        wikitext: MediaWiki 原始文本
        max_length: 最大字符数，超长截断

    Returns:
        转换后的纯文本
    """
    text = wikitext
    text = re.sub(r"{{[^{}]*}}", "", text)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    text = re.sub(r"\[\[([^\]|]+)(?:\|[^\]]+)?\]\]", r"\1", text)
    text = re.sub(r"'''''(.+?)'''''", r"\1", text)
    text = re.sub(r"'''(.+?)'''", r"\1", text)
    text = re.sub(r"''(.+?)''", r"\1", text)
    text = re.sub(r"\n\s*==+\s*(.+?)\s*==+\s*\n", r"\n【\1】\n", text)
    text = re.sub(r"={2,}", "", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"^\s*\*+\s+", r"\n- ", text, flags=re.MULTILINE)
    text = re.sub(r"\n\s*\n", "\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = text.strip()
    if len(text) > max_length:
        text = text[:max_length] + "..."
    return text


async def parse_bwiki_page_by_api(page_title: str, site_url: str = "https://wiki.biligame.com/oni", max_length: int = 1500) -> str:
    """
    完整解析一个 bwiki 页面：获取 Wikitext + 信息框 HTML → 可读文本。

    三步流程：
      1. fetch_wikitext() 获取原始 Wikitext
      2. fetch_page_html() + extract_infobox_from_html() 提取结构化属性
      3. wikitext_to_plain_text() + infobox_text 拼接最终结果

    Args:
        page_title: 页面标题
        site_url: bwiki 站点地址
        max_length: 最终文本最大长度

    Returns:
        可读的页面内容字符串，失败时返回错误消息
    """
    logger.info(f"[BWiki API] 开始解析页面: {page_title}")
    try:
        wikitext = await fetch_wikitext(page_title, site_url)
        if not wikitext:
            return f"页面「{page_title}」不存在"
        title = extract_title_from_wikitext(wikitext, page_title)
        html = await fetch_page_html(page_title, site_url)
        infobox_dict = extract_infobox_from_html(html) if html else {}
        infobox_text = ""
        if infobox_dict:
            lines = [f"【{k}】: {v}" for k, v in infobox_dict.items()]
            infobox_text = "\n" + "-" * 20 + "\n" + "\n".join(lines) + "\n" + "-" * 20 + "\n"
        content = wikitext_to_plain_text(wikitext, max_length=max_length)
        result = f"【{title}】\n{infobox_text}\n{content}"
        result = re.sub(r"\n{3,}", "\n\n", result).strip()
        logger.info(f"[BWiki API] 解析完成，标题: {title}, 总长度 {len(result)}")
        return result
    except BWikiAPIError as e:
        logger.error(f"[BWiki API] 解析失败: {e}")
        return f"Wiki API 查询失败: {e}"
    except Exception as e:
        logger.error(f"[BWiki API] 解析异常: {e}", exc_info=True)
        return f"解析页面时发生未知错误: {e}"


async def search_bwiki_page(keyword: str, site_url: str = "https://wiki.biligame.com/oni", limit: int = 5) -> list[tuple[str, str]]:
    """
    使用 opensearch API 搜索 bwiki 页面。

    Args:
        keyword: 搜索关键词
        site_url: bwiki 站点地址
        limit: 返回结果数量

    Returns:
        [(title, url), ...] 列表，空列表表示无结果
    """
    api_url = f"{site_url.rstrip('/')}/api.php"
    params = {
        "action": "opensearch",
        "search": keyword,
        "format": "json",
        "limit": limit,
        "redirects": "resolve",
    }
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    }
    logger.info(f"[BWiki API] opensearch 搜索: {keyword}")
    try:
        async with build_async_client(timeout=DEFAULT_TIMEOUT) as client:
            resp = await client.get(api_url, params=params, headers=headers)
            if resp.status_code != 200:
                logger.warning(f"[BWiki API] 搜索 HTTP {resp.status_code}")
                return []
            data = resp.json()
            # opensearch 返回 [query, [titles], [descriptions], [urls]]
            titles = data[1] if len(data) > 1 else []
            urls = data[3] if len(data) > 3 else []
            results = list(zip(titles, urls, strict=False))
            logger.info(f"[BWiki API] 搜索到 {len(results)} 个结果: {titles}")
            return results
    except Exception as e:
        logger.error(f"[BWiki API] 搜索异常: {e}")
        return []


async def parse_bwiki_page_from_url(url: str, max_length: int = 1500) -> str:
    """
    从完整 URL 解析 bwiki 页面（自动提取 page_title 和 site_url）。

    Args:
        url: 完整页面 URL（如 https://wiki.biligame.com/oni/隔热砖）
        max_length: 最终文本最大长度

    Returns:
        可读的页面内容字符串
    """
    logger.info(f"[BWiki API] 从 URL 解析: {url}")
    path = url.split("?", maxsplit=1)[0].split("#", maxsplit=1)[0]
    title_encoded = path.rstrip("/").split("/")[-1]
    page_title = urllib.parse.unquote(title_encoded)
    parts = url.split("/")
    try:
        oni_index = parts.index("oni")
        site_url = "/".join(parts[:oni_index+1])
    except ValueError:
        site_url = url
    return await parse_bwiki_page_by_api(page_title, site_url, max_length)
