# utils/parser/bwiki_api_parser.py
"""
缺氧 Wiki (bwiki) MediaWiki API 解析器（稳定增强版）。
获取页面 Wikitext 转换为纯文本摘要，同时通过 HTML 解析提取信息框中的结构化数据。
"""

import contextlib
import contextvars
import re
import urllib.parse
from collections.abc import AsyncIterator
from typing import Any, NamedTuple

from bs4 import BeautifulSoup

from utils.infra.logger import logger
from utils.network.http_client import (
    DEFAULT_TIMEOUT,
    MEDIUM_TIMEOUT,
    build_async_client,
)
from utils.wiki_http import wiki_client

# 当前查询所属的 Wiki 源（见 utils/wiki_sources.py）。
#
# 用 contextvar 而非逐层加参数：本模块被测试大量直接调用，且 `site_url` 已是
# 稳定的位置参数；把"源"做成上下文可以让既有调用与既有 httpx mock 完全不变，
# 同时让回退源（wiki.gg）自动获得所需的 TLS 指纹客户端。
_source_ctx: contextvars.ContextVar[Any] = contextvars.ContextVar(
    "bwiki_source", default=None
)

# 未指定站点且无源上下文时的默认站点（历史行为，保持向后兼容）
_DEFAULT_SITE_URL = "https://wiki.biligame.com/oni"


@contextlib.asynccontextmanager
async def use_source(source: Any) -> AsyncIterator[None]:
    """在本作用域内把请求绑定到某个 Wiki 源（None = 历史默认行为）。

    绑定后本模块内所有 HTTP 调用都会按该源的声明选择客户端：
    需要 TLS 指纹的源走 utils/wiki_http.py 的指纹轮询，其余走 httpx。
    """
    token = _source_ctx.set(source)
    try:
        yield
    finally:
        _source_ctx.reset(token)


def _site_url_of(source: Any, default: str) -> str:
    """取源的 api_base；无源时回落到传入的 site_url。"""
    base = getattr(source, "api_base", "") if source is not None else ""
    return base or default


@contextlib.asynccontextmanager
async def _client(timeout: float, follow_redirects: bool = True) -> AsyncIterator[Any]:
    """按当前源选择 HTTP 客户端（无源 = 与历史一致的 httpx 客户端）。"""
    source = _source_ctx.get()
    impersonate = tuple(getattr(source, "impersonate", ()) or ())
    warmup = str(getattr(source, "warmup_url", "") or "")
    if impersonate:
        async with wiki_client(
            impersonate=impersonate,
            warmup_url=warmup,
            timeout=timeout,
            follow_redirects=follow_redirects,
        ) as client:
            yield client
        return
    async with build_async_client(
        timeout=timeout, follow_redirects=follow_redirects
    ) as client:
        yield client


class BWikiAPIError(Exception):
    """bwiki MediaWiki API 请求/解析失败时抛出的异常。"""
    pass


class BWikiPageUnavailableError(BWikiAPIError):
    """页面记录存在但 API 未返回正文（HTTP 200 却无 revisions / 无 content）。

    与"页面不存在"（missingtitle / pageid = -1）**语义完全不同**：本异常表示
    "拿不到内容，无法判断页面是否存在"，调用方必须按"不确定"保守处理
    （例如 query_oni_wiki 只允许在确认真实缺页时删除本地副本）。
    """
    pass


# wiki 标记：[[A|B]] / [[A]] 链接、{{模板}}、'''加粗'''、<html> 标签、<!--注释-->
_WIKI_LINK_RE = re.compile(r"\[\[([^\[\]|]*)\|?([^\[\]]*)\]\]")


def strip_wiki_markup(text: str) -> str:
    """去除文本中的 wiki 标记，返回纯文本（用于页面标题净化）。

    处理：链接 `[[A|B]]`→B、`[[A]]`→A，模板 `{{...}}`、HTML 标签与注释、
    加粗/斜体引号 `'''`/`''`；最后压缩空白并去掉首尾多余竖线。

    用途：Wiki 正文的标题常写成 `'''[[精炼金属]]'''`，直接落库会把 `[[ ]]`
    写进 front-matter 的 title，导致本地条目名被污染（见 core/tools/oni_wiki.py）。
    """
    if not text:
        return ""
    s = str(text)
    s = re.sub(r"<!--.*?-->", "", s, flags=re.DOTALL)
    s = _WIKI_LINK_RE.sub(lambda m: (m.group(2) or m.group(1)).strip(), s)
    s = re.sub(r"\{\{[^{}]*\}\}", "", s)      # {{模板}}
    s = re.sub(r"\[\[|\]\]", "", s)           # 残留方括号
    s = re.sub(r"<[^>]+>", "", s)             # HTML 标签
    s = s.replace("'''", "").replace("''", "")
    s = re.sub(r"\s+", " ", s).strip()
    return s.strip("|").strip()


async def fetch_wikitext_with_meta(
    page_title: str, site_url: str = ""
) -> tuple[str | None, str]:
    """
    获取页面的 Wikitext，**并返回 API 回报的规范化页面标题**。

    页面标题取自 API 响应里的 `page_info["title"]`：它已经过 MediaWiki 规范化
    与重定向解析（请求参数 `redirects=1`）。这与"从 wikitext 的一级标题/加粗文本
    猜标题"完全不同：
      - 可靠：`'''[[精炼金属]]'''` 这类正文写法不会再污染标题；
      - 能识别重定向：查 "太空服" 会得到 "气压服"，据此可同步本地副本改名。

    Args:
        page_title: 页面标题（如 "隔热砖"）
        site_url: 站点地址（空 = 取当前源 use_source 的 api_base，否则 bwiki）

    Returns:
        (wikitext, 规范化页面标题)。**仅在 API 明确回报页面不存在时** wikitext 为
        None、标题为空串（missingtitle 错误 / pageid 为 -1）。

    Raises:
        BWikiAPIError: API 请求失败（HTTP 错误、解析错误等）
        BWikiPageUnavailableError: 页面记录存在但未返回正文——"不确定"状态，
            调用方不得据此认定页面不存在（见该类文档）
    """
    site_url = _site_url_of(_source_ctx.get(), site_url or _DEFAULT_SITE_URL)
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
    async with _client(timeout=MEDIUM_TIMEOUT, follow_redirects=True) as client:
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
            return None, ""
        raise BWikiAPIError(f"API 错误: {error_info}")
    pages = data.get("query", {}).get("pages", {})
    for page_id, page_info in pages.items():
        if page_id == "-1":
            logger.warning(f"[BWiki API] 页面不存在 (ID -1): {page_title}")
            return None, ""
        revisions = page_info.get("revisions", [])
        # API 回报的规范化标题（已解析重定向）——比 wikitext 内容更适合当标题
        resolved_title = strip_wiki_markup(str(page_info.get("title") or ""))
        if revisions and "*" in revisions[0]:
            wikitext = revisions[0]["*"]
            logger.info(
                f"[BWiki API] 成功获取 Wikitext，长度 {len(wikitext)} 字符，"
                f"规范化标题: {resolved_title or page_title}"
            )
            return wikitext, resolved_title or page_title
    # HTTP 200 但 pages 里没有可用 revisions（空 pages / 无 content 字段）：
    # 这属于"拿不到正文"的**不确定**状态，绝不能当作"页面不存在"上报，
    # 否则调用方（query_oni_wiki）会误删本地副本
    logger.warning(f"[BWiki API] 页面记录存在但未返回正文: {page_title}")
    raise BWikiPageUnavailableError(f"页面「{page_title}」未返回正文内容")


async def fetch_wikitext(page_title: str, site_url: str = "") -> str | None:
    """
    通过 MediaWiki API 获取页面的 Wikitext 原始内容（不含页面标题）。

    需要"规范化页面标题"（识别重定向 / 重命名）时请用 fetch_wikitext_with_meta()，
    本函数只是它的薄封装，保留原有调用契约。

    Args:
        page_title: 页面标题（如 "隔热砖"）
        site_url: bwiki 站点地址，默认缺氧 Wiki

    Returns:
        Wikitext 字符串；**仅在 API 明确回报页面不存在时**返回 None
        （missingtitle 错误 / pageid 为 -1）。

    Raises:
        BWikiAPIError: API 请求失败（HTTP 错误、解析错误等）
        BWikiPageUnavailableError: 页面记录存在但未返回正文——"不确定"状态，
            调用方不得据此认定页面不存在（见该类文档）
    """
    wikitext, _title = await fetch_wikitext_with_meta(page_title, site_url)
    return wikitext


async def fetch_page_categories(
    page_title: str, site_url: str = ""
) -> list[str]:
    """
    通过 MediaWiki API 获取页面所属分类（不含 Category/分类 命名空间前缀）。

    用途：新词条写回知识库时据此路由到正确的分类目录（见 core/tools/oni_wiki.py）。

    **失败一律返回空列表**：分类只影响"落位选择"，不影响写入内容本身，
    因此不应因分类查询失败而中断主流程（调用方按未分类兜底）。

    Args:
        page_title: 页面标题（如 "氧气"）
        site_url: bwiki 站点地址，默认缺氧 Wiki

    Returns:
        分类名列表（如 ["资源", "气体"]）；无分类或请求失败时返回 []
    """
    site_url = _site_url_of(_source_ctx.get(), site_url or _DEFAULT_SITE_URL)
    api_url = f"{site_url.rstrip('/')}/api.php"
    params = {
        "action": "query",
        "titles": page_title,
        "prop": "categories",
        "cllimit": "max",
        "format": "json",
        "redirects": "1",
    }
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Referer": site_url,
    }
    logger.info(f"[BWiki API] 请求页面分类: {page_title}")
    try:
        async with _client(timeout=DEFAULT_TIMEOUT, follow_redirects=True) as client:
            resp = await client.get(api_url, params=params, headers=headers)
            if resp.status_code != 200:
                logger.warning(f"[BWiki API] 分类请求失败: HTTP {resp.status_code}")
                return []
            data = resp.json()
    except Exception as e:
        logger.warning(f"[BWiki API] 分类请求异常: {e}")
        return []

    names: list[str] = []
    # 解析段本身也必须纳入"失败即返回空"的契约：上游 200 却返回非 dict
    # （list / 字符串 / null）时 .get 会抛 AttributeError 并打穿到调用方的
    # 落盘路径，导致"已成功取到且校验通过的正文被整体丢弃"。
    try:
        for page_id, page_info in data.get("query", {}).get("pages", {}).items():
            if page_id == "-1":
                continue
            for cat in page_info.get("categories", []):
                # 形如 "Category:建筑" / "分类:建筑" → 取命名空间之后的部分
                name = str(cat.get("title", "")).split(":", 1)[-1].strip()
                if name:
                    names.append(name)
    except (AttributeError, TypeError) as e:
        logger.warning(f"[BWiki API] 分类响应结构异常，按无分类处理: {e}")
        return []
    logger.info(f"[BWiki API] 页面分类: {names}")
    return names


async def fetch_page_html(page_title: str, site_url: str = "") -> str | None:
    """
    通过 MediaWiki parse API 获取页面渲染后的 HTML。

    Args:
        page_title: 页面标题
        site_url: bwiki 站点地址

    Returns:
        HTML 字符串，失败时返回 None
    """
    site_url = _site_url_of(_source_ctx.get(), site_url or _DEFAULT_SITE_URL)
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
        async with _client(timeout=MEDIUM_TIMEOUT) as client:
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
    从 Wikitext 中提取页面标题（并去除 wiki 标记）。

    优先匹配一级标题（= 标题 =），其次匹配加粗文本（'''标题'''）。
    提取结果经 strip_wiki_markup() 净化：Wiki 正文常写成 `'''[[精炼金属]]'''`，
    若原样返回会把 `[[...]]` 写进知识库 front-matter（title 被污染）。

    Args:
        wikitext: MediaWiki 原始文本
        fallback_title: 未匹配到标题时的默认值

    Returns:
        提取到的标题字符串（已去链接/加粗/模板标记）
    """
    match = re.search(r"^\s*=\s*([^=]+?)\s*=\s*$", wikitext, re.MULTILINE)
    if match:
        title = strip_wiki_markup(match.group(1))
        if title:
            return title
    match = re.search(r"'''(.+?)'''", wikitext)
    if match:
        title = strip_wiki_markup(match.group(1))
        if title:
            return title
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


# 拉取状态（与 utils/wiki_sources.py 的 STATUS_* 同义，避免循环导入而各自定义）
FETCH_OK = "ok"                # 命中：拿到有效正文
FETCH_NOT_FOUND = "not_found"  # 明确缺页（missingtitle / pageid=-1）
FETCH_ERROR = "error"          # 不可达 / 响应异常 / 存在但无正文（不确定）
FETCH_NOT_FOUND_MARKER = "不存在"

_NOT_FOUND_LINE_RE = re.compile(r"页面「.+?」不存在")


class PageResult(NamedTuple):
    """一次页面拉取的完整结果（状态 + 标题 + 来源 URL + 正文）。

    与 ``parse_bwiki_page_by_api`` 返回裸字符串不同，本结构把"是否命中"与
    "命中在哪"显式化，供多源链判定权威与来源归属，避免调用方靠解析文案猜状态。
    """

    status: str
    title: str
    url: str
    text: str


async def fetch_page_result(
    page_title: str, max_length: int = 1500, site_url: str = ""
) -> PageResult:
    """在当前源上下文中拉取页面，返回结构化结果（不抛异常）。

    状态判定严格区分三态：
      - ``FETCH_NOT_FOUND``：解析结果明确报"页面「X」不存在"（唯一可作删除
        依据的信号）；
      - ``FETCH_OK``：拿到以 ``【标题】`` 开头的有效正文；
      - ``FETCH_ERROR``：其余一切（HTTP 错误、被拦截、存在但无正文、解析异常）
        ——属"不确定"，绝不可当成缺页。
    """
    effective_site = _site_url_of(_source_ctx.get(), site_url or _DEFAULT_SITE_URL)
    try:
        text = await parse_bwiki_page_by_api(
            page_title, site_url=effective_site, max_length=max_length
        )
    except BWikiPageUnavailableError as e:
        logger.warning(f"[BWiki API] 页面存在但未返回正文（不确定）: {page_title}: {e}")
        return PageResult(FETCH_ERROR, page_title, "", "")
    except Exception as e:  # 上游异常统一归为"不确定"
        logger.warning(f"[BWiki API] 拉取异常（不确定）: {page_title}: {e}")
        return PageResult(FETCH_ERROR, page_title, "", "")

    if not text:
        return PageResult(FETCH_ERROR, page_title, "", "")
    if text.startswith("【"):
        # 标题取自 `parse_*` 已净化后的首行 `【标题】`，不再二次从正文猜
        title = text.split("】", 1)[0][1:].strip() or page_title
        url = f"{effective_site.rstrip('/')}/{urllib.parse.quote(title)}"
        return PageResult(FETCH_OK, title, url, text)
    if _NOT_FOUND_LINE_RE.search(text):
        return PageResult(FETCH_NOT_FOUND, page_title, "", "")
    # 其余（含 "Wiki API 查询失败" / "解析页面时发生未知错误" / 空正文提示）
    return PageResult(FETCH_ERROR, page_title, "", "")


async def parse_bwiki_page_by_api(page_title: str, site_url: str = "", max_length: int = 1500) -> str:
    """
    完整解析一个 bwiki 页面：获取 Wikitext + 信息框 HTML → 可读文本。

    三步流程：
      1. fetch_wikitext_with_meta() 获取原始 Wikitext + API 规范化标题
      2. fetch_page_html() + extract_infobox_from_html() 提取结构化属性
      3. wikitext_to_plain_text() + infobox_text 拼接最终结果

    标题来源：优先用 API 回报的规范化页名（已解析重定向，可靠），仅当 API 未提供
    时才回落到从 wikitext 的一级标题/加粗文本提取（两者都会去掉 wiki 标记）。

    Args:
        page_title: 页面标题
        site_url: bwiki 站点地址
        max_length: 最终文本最大长度

    Returns:
        可读的页面内容字符串（成功时以 `【标题】` 开头）；失败时返回错误消息，
        且**错误消息可区分**：
          - `页面「X」不存在`——API 明确回报缺页（唯一的"确定不存在"信号）；
          - `Wiki API 查询失败: ...`——上游故障 / 页面未返回正文（**不确定**）；
          - `解析页面时发生未知错误: ...`——解析异常（**不确定**）。
        调用方不得把后两者当作"页面不存在"（见 core/tools/oni_wiki.py 的三态判定）。
    """
    logger.info(f"[BWiki API] 开始解析页面: {page_title}")
    try:
        # fetch_wikitext_with_meta 仅在 API 明确回报缺页时返回 (None, "")
        wikitext, api_title = await fetch_wikitext_with_meta(page_title, site_url)
        # 只认 None = 确定缺页。空串代表"页面存在但 revision 正文为空"，
        # 属于"不确定"，绝不能报成"不存在"——那正是唯一允许删除的信号。
        if wikitext is None:
            return f"页面「{page_title}」不存在"
        if not wikitext.strip():
            logger.warning(f"[BWiki API] 页面存在但正文为空（状态不确定）: {page_title}")
            return "Wiki API 查询失败: 页面存在但未返回正文"
        title = strip_wiki_markup(api_title) or extract_title_from_wikitext(
            wikitext, page_title
        )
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


async def search_bwiki_page(keyword: str, site_url: str = "", limit: int = 5) -> list[tuple[str, str]] | None:
    """
    使用 opensearch API 搜索 bwiki 页面。

    **返回值三态语义（调用方必须区分）**：
      - 非空列表：命中候选；
      - 空列表 `[]`：请求成功但确实没有候选（可用于佐证"词条不存在"）；
      - `None`：请求失败 / HTTP 非 200 / 解析异常——**不确定**，
        绝不能等同于"没有候选"，否则网络抖动会被误判成"页面已被删除"
        （曾实测到 bwiki opensearch 返回 HTTP 567）。

    Args:
        keyword: 搜索关键词
        site_url: bwiki 站点地址
        limit: 返回结果数量

    Returns:
        [(title, url), ...]；无候选用空列表，请求失败用 None。
    """
    site_url = _site_url_of(_source_ctx.get(), site_url or _DEFAULT_SITE_URL)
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
        async with _client(timeout=DEFAULT_TIMEOUT) as client:
            resp = await client.get(api_url, params=params, headers=headers)
            if resp.status_code != 200:
                logger.warning(
                    f"[BWiki API] 搜索失败（HTTP {resp.status_code}），状态不确定"
                )
                return None
            data = resp.json()
            # opensearch 返回 [query, [titles], [descriptions], [urls]]
            # 结构异常（200 但返回 {}、元素不足 4 个、元素非列表）属"不确定"，
            # 必须返回 None 而不是 []——[] 在三态契约里表示"确定无候选"，
            # 会被调用方当作"页面已删除"的证据。
            if not isinstance(data, list) or len(data) < 4:
                logger.warning(
                    f"[BWiki API] opensearch 响应结构异常（状态不确定）: {str(data)[:80]}"
                )
                return None
            if not isinstance(data[1], list) or not isinstance(data[3], list):
                logger.warning("[BWiki API] opensearch titles/urls 非列表（状态不确定）")
                return None
            titles = data[1]
            urls = data[3]
            results = list(zip(titles, urls, strict=False))
            logger.info(f"[BWiki API] 搜索到 {len(results)} 个结果: {titles}")
            return results
    except Exception as e:
        logger.error(f"[BWiki API] 搜索异常（状态不确定）: {e}")
        return None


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
