# utils/wiki_sources.py
"""《缺氧》Wiki 多源链 —— 主源与有序回退源。

## 为什么需要它

本地知识库（`data/oni_rag`）是**上游 Wiki 的镜像**。镜像要跟随上游演进，
就必须回答两个问题：**去哪个站点查**、**以谁的说法为准**。历史上这两个问题
被隐含地合并成"只查 bwiki"，导致本地条目的 `source:`（实测全部来自
`oxygennotincluded.wiki.gg`）与判定站点不一致——用 A 站的缺页结论去删 B 站的
镜像副本，属权威错配。

## 权威模型（2026-09 决定）

1. **bwiki 是主源（primary）**：可直连、稳定，决定"页面是否存在"与"规范页名
   （重命名/重定向后的标题）"。现有数据虽然来自 wiki.gg，但**存在性判定**以
   bwiki 为准。
2. **其余站点按 `WIKI_CHAIN` 的顺序作为回退**：主源查不到时才查，用于**只读
   兜底回答用户**（见 core/tools/oni_wiki.py 的 B1 策略）——回退源的内容不写回
   知识库、也**不据其改名**，避免两套标题体系混合污染本地条目命名。
3. **删除必须"全链确认"**：只有当**每个**源都明确回报缺页、且没有任何源报错或
   不可达时才允许删除（`may_delete`）。任一源不可达（如 wiki.gg 被 Cloudflare
   拦截成 403）即视为"不确定"，**不删**。宁可留残留副本，也不误删。

## 回退源的访问方式

wiki.gg 对普通 HTTP 客户端返回 Cloudflare 拦截页（403），需 TLS 指纹模拟；
指纹能力按站点声明（`impersonate`），探测与轮询见 utils/wiki_http.py。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from utils.parser.bwiki_api_parser import (
    FETCH_ERROR,
    FETCH_NOT_FOUND,
    FETCH_OK,
    fetch_page_result,
    use_source,
)

# 拉取状态（与 core/tools/oni_wiki.py 的 _FETCH_* 语义一致）
STATUS_OK = "ok"                # 命中：拿到有效正文
STATUS_NOT_FOUND = "not_found"  # 该源明确回报缺页
STATUS_ERROR = "error"          # 该源不可达 / 响应异常（不确定）

# 状态常量必须与解析器保持一致（字符串层面）；此处断言防漂移。
assert FETCH_OK == STATUS_OK, "状态常量漂移: OK"
assert FETCH_NOT_FOUND == STATUS_NOT_FOUND, "状态常量漂移: NOT_FOUND"
assert FETCH_ERROR == STATUS_ERROR, "状态常量漂移: ERROR"


@dataclass(frozen=True)
class WikiSource:
    """一个 Wiki 站点的访问描述。

    Attributes:
        id: 稳定标识（用于日志与"哪个源命中了"的判定）。
        api_base: MediaWiki 站点根（`api.php` 挂在其下），用于取 wikitext。
        article_base: 条目页根（用于构造/校正 `source:` URL）。
        impersonate: 需要的 TLS 指纹候选；空元组表示普通客户端即可直连。
        label: 人类可读名称。
    """

    id: str
    api_base: str
    article_base: str
    impersonate: tuple[str, ...] = ()
    label: str = ""

    def article_url(self, title: str) -> str:
        """按本源的 URL 规则构造条目地址（标题做百分号编码）。"""
        import urllib.parse

        return f"{self.article_base.rstrip('/')}/{urllib.parse.quote(title)}"

    def owns_url(self, url: str) -> bool:
        """判断某个 `source:` URL 是否属于本源（用于来源归属校验）。"""
        if not url:
            return False
        host = self.article_base.split("//", 1)[-1].split("/", 1)[0].lower()
        return host in url.lower()

    @property
    def warmup_url(self) -> str:
        """指纹预热地址：**站点根而非 api.php**。

        预热的作用是让前置防线（Cloudflare）下发 cookie，并据此判断该指纹是否
        被拦。站点根是防线覆盖最完整、也最像真实浏览器首访的入口；直接拿
        api.php 当预热地址会因为"缺少首访 cookie"而被判定为拦截。
        """
        return self.article_base.rstrip("/") + "/"


# ── 源链定义（顺序即回退优先级；第一个是主源） ──────────────────────

BWIKI = WikiSource(
    id="bwiki",
    api_base="https://wiki.biligame.com/oni",
    article_base="https://wiki.biligame.com/oni",
    impersonate=(),
    label="bilibili 缺氧 Wiki",
)

WIKIGG = WikiSource(
    id="wiki.gg",
    api_base="https://oxygennotincluded.wiki.gg/zh",
    article_base="https://oxygennotincluded.wiki.gg/zh/wiki",
    # 实测：httpx 一律 403；curl_cffi 的 chrome / safari17_0 放行
    impersonate=("chrome", "safari17_0"),
    label="Oxygen Not Included Wiki (wiki.gg)",
)

WIKI_CHAIN: tuple[WikiSource, ...] = (BWIKI, WIKIGG)

PRIMARY_SOURCE: WikiSource = WIKI_CHAIN[0]
FALLBACK_SOURCES: tuple[WikiSource, ...] = WIKI_CHAIN[1:]


def get_source(source_id: str) -> WikiSource | None:
    """按 id 取源定义（未知 id 返回 None）。"""
    for src in WIKI_CHAIN:
        if src.id == source_id:
            return src
    return None


def source_for_url(url: str) -> WikiSource | None:
    """某个 `source:` URL 归属哪个源（无法判定返回 None）。"""
    for src in WIKI_CHAIN:
        if src.owns_url(url):
            return src
    return None


@dataclass
class ChainResult:
    """全链查询的汇总结果。

    Attributes:
        status: 汇总状态——STATUS_OK 表示命中；STATUS_NOT_FOUND 表示**每个源都
            明确回报缺页**；STATUS_ERROR 表示存在不确定因素。
        source: 命中的源（未命中时为 None）。
        title: 命中时该源给出的规范页名。
        url: 命中页的条目地址。
        api_text: 命中时 `parse_*` 返回的可读正文（以 `【标题】` 开头）。
        via: 标题取得途径（exact/search）。
        statuses: 各源的独立结论 {source_id: STATUS_*}，供删除决策与诊断。
        first_source: 首个回报缺页的源（用于诊断）。
    """

    status: str = STATUS_ERROR
    source: WikiSource | None = None
    title: str = ""
    url: str = ""
    api_text: str = ""
    via: str = "exact"
    statuses: dict[str, str] = field(default_factory=dict)
    # 首个明确回报缺页的源 id（诊断用；全链确认时才代表"可从该源开始清理"）
    first_not_found: str = ""


def may_delete(result: ChainResult) -> tuple[bool, str]:
    """是否允许据此删除本地副本（全链确认语义）。

    Returns:
        (是否允许, 理由)。仅当**所有源都明确回报缺页**时才允许；只要有任何源
        命中、报错或不可达，都返回 False——这保证"上游抖动/被墙"永远不会被
        当成"页面已删除"。
    """
    if not result.statuses:
        return False, "未查询任何源"
    if any(s == STATUS_OK for s in result.statuses.values()):
        winner = next(
            (sid for sid, s in result.statuses.items() if s == STATUS_OK), "?"
        )
        return False, f"源 {winner} 仍存在该页面"
    if any(s == STATUS_ERROR for s in result.statuses.values()):
        stuck = [sid for sid, s in result.statuses.items() if s == STATUS_ERROR]
        return False, f"源 {','.join(stuck)} 不可达或响应异常（不确定）"
    if all(s == STATUS_NOT_FOUND for s in result.statuses.values()):
        return True, f"全部源均确认缺页：{','.join(result.statuses)}"
    return False, "结论不一致"


async def fetch_chain(
    title: str,
    *,
    max_length: int = 1500,
    sources: tuple[WikiSource, ...] = WIKI_CHAIN,
) -> ChainResult:
    """按 `sources` 顺序查询页面，返回首个命中与各源的状态。

    行为约定：
      - 依序查询，**首个命中即返回**（其 `source` 即本次内容的权威来源）；
      - 已经把"该源明确缺页"和"该源不确定"分别记录在 ``statuses``；
      - 一旦命中就不再查后续源（省掉无意义的请求与风控暴露）；
      - 全部源都不命中时，``statuses`` 含每个被查源的真实结论，交给
        :func:`may_delete` 判定是否构成"全链确认缺页"。
    """
    result = ChainResult()
    for src in sources:
        async with use_source(src):
            page = await fetch_page_result(title, max_length=max_length)
        result.statuses[src.id] = page.status
        if page.status == STATUS_OK:
            result.status = STATUS_OK
            result.source = src
            result.title = page.title or title
            result.url = page.url or src.article_url(result.title)
            result.api_text = page.text
            result.via = "exact"
            return result
        if page.status == STATUS_NOT_FOUND and not result.first_not_found:
            result.first_not_found = src.id

    result.status = (
        STATUS_NOT_FOUND
        if result.statuses and all(s == STATUS_NOT_FOUND for s in result.statuses.values())
        else STATUS_ERROR
    )
    return result
