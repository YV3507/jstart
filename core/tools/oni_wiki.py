# core/tools/oni_wiki.py
"""
《缺氧》知识库查询工具（明文 Markdown 数据库版）— 统一"搜索 + 查找 + 实时刷新"。

本工具合并了原 query_oni_wiki（单条目查找）与 oni_rag_search（关键词搜索）：
  - top_k=1（默认，查找语义）：返回最佳条目的完整内容（同标题多块合并）；
  - top_k>1 / category（搜索语义）：返回按相关性排序的多个结果，支持分类过滤；
  - **后台刷新**：本地命中即触发异步拉取 bwiki API 并写回 Markdown
    （6h 跳过窗口），非阻塞——"尽可能取得最新 Wiki 信息"；
  - **离线回退**：网络不可用时降级为纯本地知识库检索（返回本地内容或提示）。

数据模型：data/oni_rag/**/*.md 明文 Markdown 是《缺氧》数据库的唯一事实来源
（SSOT，运行时由 OniRagLoader 解析，无 JSON 缓存、无落盘二进制索引；
检索用内存派生倒排索引 OniRagIndex，见 utils/oni_rag_index.py）。

核心特征（数据模型不变量）——本数据库是《缺氧》Wiki 的**镜像**，Wiki 侧会持续
**新增 / 删除 / 大改**词条，因此它不是静态语料，而是随 Wiki 演进的活数据：
  - **新增** → 需落到正确的分类文件与位置，而非堆到某个文件末尾；
  - **删除 / 重命名** → 本地副本需相应移除 / 就地改名，避免过期残留；
  - **大改** → 正文与 section 结构变化，同页多块需整体同步。

  - **读取**：本地 Markdown 知识库（倒排索引 + BM25 排序，标题/标签加权）
    → MediaWiki API（bwiki，兜底）。
  - **更新**：后台异步刷新拉取 API 后**直接写回 Markdown**（经
    utils/oni_rag_writer.py），并按下述 Wiki 变更类型分别路由：
      · 新增 → 按分类落到 data/oni_rag/<分类目录>/_auto.md，**文件内按标题序插入**
        （不再堆到某个文件末尾）；分类来源：调用方 category → Wiki categories
        映射（用户词汇表 + Wiki 分类词汇表，见 resolve_wiki_category）→ 判定不出
        则落 99_uncategorized/_auto.md；
      · 重命名 / 重定向 → 同页块就地改名（rename_chunk）：**仅当**标题取自"直接
        查询该标题"得到的 API 规范化页名（MediaWiki 已解析重定向）才改名，
        opensearch 模糊命中的标题不作为改名依据；目标标题已存在时保留旧副本
        并告警（避免出现两个同名块）；本地未命中的同步写回同样先尝试改名；
      · 删除 → 仅在确认「Wiki 侧真实缺页」时移除本地副本（delete_chunk）；
      · 大改 → 同页多块整体同步（就地更新正文）。
    数据库随工具使用持续演进（生产预期行为，不做长期保护）；
    测试一律通过构造函数注入临时目录，绝不触碰真实数据。

原 JSON 持久缓存（data/oni_wiki_cache.json）已移除：Markdown 即缓存。
API 请求频率由两类内存级窗口控制，避免触发 bwiki 封禁：命中/更新后 6 小时跳过
窗口（_SKIP_UPDATE_SECONDS）+ 已确认不存在的词条 15 分钟缓存（_miss_cache，
只缓存确定结论，上游异常不缓存、网络恢复即重试）。

写入防线（防止把知识库写坏）：
  - 结果校验：API 故障 / 错误码 / 空内容 / 过短正文 → 阻断写入；
  - **写回前先区分「命中 / 真实不存在 / 上游异常」**（_fetch_page）：只有"真实
    不存在"才允许删除本地副本，且该状态要求 API 明确回报缺页（页面「X」不存在，
    仅由 missingtitle / pageid=-1 产生）**且** opensearch 未报错地返回空候选；
    "有页面但无正文"（BWikiPageUnavailableError）、API 故障、被拦截、网络抖动、
    opensearch 请求失败（返回 None）一律视为"不确定"，绝不执行删除等破坏性操作；
  - **标题净化**：页面标题取 API 回报的规范化页名并去掉 [[..]]/''' 等 wiki 标记
    （_clean_title / strip_wiki_markup），避免 `'''[[精炼金属]]'''` 这类正文写法
    污染 front-matter 的 title（否则按标题的精确匹配全部失效，留下无法收敛的重复条目）；
  - 写入器写前校验（utils/oni_rag_writer.py 的 _validate_markdown）：
    序列化缺陷会在落盘前被拦截，原文件保持不动。
"""

import asyncio
import hashlib
import re
import time
import urllib.parse
import weakref
from pathlib import Path
from typing import NamedTuple

from base.tool_base import BaseTool
from utils.infra.cache_registry import register_cache_cleaner
from utils.infra.logger import logger
from utils.oni_rag import OniRagLoader, RagChunk
from utils.oni_rag_index import OniRagIndex, page_key, rebuild_index_file
from utils.oni_rag_writer import (
    CATEGORY_DIRS,
    convert_api_text_to_markdown,
    delete_chunk,
    insert_chunk,
    rename_chunk,
    resolve_category,
    resolve_wiki_category,
    update_chunk_body,
)
from utils.parser.bwiki_api_parser import (
    fetch_page_categories,
    parse_bwiki_page_by_api,
    search_bwiki_page,
    strip_wiki_markup,
)
from utils.state import bg_tasks
from utils.wiki_sources import (
    PRIMARY_SOURCE,
    STATUS_NOT_FOUND,
    STATUS_OK,
    ChainResult,
    fetch_chain,
    may_delete,
)

# ── 常量 ─────────────────────────────────────────────────────────────

# Markdown 数据库根目录（测试通过构造函数覆盖）
_DATA_DIR = "data/oni_rag"

# 新条目落位文件名：写在词条所属分类目录内的自动汇总文件里
_AUTO_FILENAME = "_auto.md"

# 无法判定分类时的兜底目录
_UNCATEGORIZED_DIR = "99_uncategorized"

# API 内容存储长度上限（写入数据库的正文长度；响应展示与存储一致）
_API_STORAGE_MAX_LENGTH = 6000

# 内容确认未变 / 已更新后，跳过再次拉取 API 的时长（秒）
_SKIP_UPDATE_SECONDS = 6 * 3600  # 6 小时

# 知识库变更后重建 INDEX.md 的去抖延迟（秒）：一次回复可能连续写多个块，
# 合并为一次重建，避免重复解析全部 Markdown。
_INDEX_REBUILD_DELAY = 3.0

# 本地未命中且**已确认** Wiki 上无该词条后，短期内不再重复拉取 API（秒）。
# 只缓存"确定不存在"：上游异常（网络抖动 / 被拦截）不缓存，允许立即重试。
_API_MISS_TTL_SECONDS = 15 * 60

# 拉取结果的三种状态——删除等破坏性操作只允许在 _FETCH_NOT_FOUND 下进行
_FETCH_OK = "ok"                # 命中：拿到有效正文
_FETCH_NOT_FOUND = "not_found"  # 真实不存在：精确缺页且 opensearch 无候选
_FETCH_ERROR = "error"          # 上游异常：API 故障 / 被拦截 / 网络不可用（不确定）

# 从 API 拉取结果中识别"故障/错误"的标记（防御上游返回格式变化）
#   - "页面「X」不存在"：bwiki 缺页消息（正常不会以 【 开头，双保险）
#   - "Wiki API 查询失败 / 解析页面时发生未知错误"：解析器异常文案
_ERROR_MARKERS = (
    "Wiki API 查询失败",
    "解析页面时发生未知错误",
    "获取页面时发生未知错误",
)
_NOT_FOUND_RE = re.compile(r"页面「.+?」不存在")

# 是否允许"全链确认缺页"后自动删除本地副本。
#
# 默认 False（2026-09 决定）。原因：本地库是 wiki.gg 的镜像，而当前网络环境下
# wiki.gg 被 Cloudflare 持续拦截（实测 api.php / rest.php / 页面通道一律 403）、
# huijiwiki 403、fandom 超时，**只有 bwiki 可达且它自身也会风控（HTTP 567）**。
# 在这种"回退源长期不可达"的现实下，"全链确认"永远无法成立，自动删除要么永不
# 生效、要么退化成"单源判断"，后者与被撤销的误删风险正是本次要修的问题。
# 因此：保留完整性校验能力，但把删除降级为**只报告、不落盘**，避免不可逆损失。
_allow_auto_delete = False


def _allow_auto_delete_setting() -> bool:
    """自动删除开关的读取点（便于测试 monkeypatch 与后续接入配置项）。"""
    return _allow_auto_delete


class _PageFetch(NamedTuple):
    """一次页面拉取的结果（含状态，供调用方区分是否可执行破坏性操作）。"""

    title: str
    source_url: str
    api_text: str
    status: str
    # 标题的取得途径：exact = 直接查该标题（标题变化说明 Wiki 侧发生了重定向/
    # 规范化，是"重命名"的可靠证据）；search = opensearch 模糊命中的结果
    # （只是最接近的候选，**不能**据此认定本地同名条目被改名）
    via: str = "exact"
    # 内容来自哪个源（见 utils/wiki_sources.py）；空串 = 未命中
    source_id: str = ""
    # 全链各源结论 {source_id: status}，供删除决策与诊断（空 = 未做链式查询）
    statuses: dict[str, str] = {}


def _match_category(categories: list[str]) -> tuple[str, str] | None:
    """Wiki 分类列表 → (规范分类名, 目录名)。

    先精确匹配（Wiki 分类词汇表 + 通用分类名，见 resolve_wiki_category），
    再退化为包含匹配（如"建筑类"→"建筑"）；仍无法判定返回 None，
    由调用方落到未分类目录。
    """
    names = [c.split(":", 1)[-1].strip() for c in categories if c and c.strip()]
    for name in names:
        resolved = resolve_wiki_category(name)
        if resolved:
            return resolved
    for name in names:
        low = name.lower()
        for canonical, aliases in CATEGORY_DIRS.items():
            if any(a.lower() in low for a in (canonical, *aliases)):
                return canonical, aliases[0]
    return None


# ── 工具类 ──────────────────────────────────────────────────────────

class OniWikiTool(BaseTool):
    """《缺氧》Wiki 查询工具（Markdown 数据库版）"""

    name = "query_oni_wiki"
    description = (
        "查询《缺氧》游戏知识（物品、建筑、生物、机制等），返回攻略内容（用途、配方、属性等）。"
        "本地知识库（data/oni_rag 明文 Markdown）优先：命中即返回完整内容，并在后台刷新保持最新；"
        "未命中时自动从 bwiki MediaWiki API 拉取并写回知识库。"
        "top_k>1 时按相关性返回多个结果（支持 category 分类过滤）。"
        "网络不可用时自动回退为纯本地知识库检索。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "keyword": {
                "type": "string",
                "description": "要查询的关键词（物品/建筑/生物/机制名称等）"
            },
            "top_k": {
                "type": "integer",
                "description": "返回结果数量。默认 1（返回最佳条目的完整内容）；>1 时返回按相关性排序的多个结果",
                "default": 1,
            },
            "category": {
                "type": "string",
                "description": "可选的分类（建筑/资源/植物/小动物/食物/复制人/科技/房间/疾病/小行星等）：本地检索时用于过滤，新条目写回时用作落位分类的提示",
                "default": "",
            },
        },
        "required": ["keyword"],
    }

    # 所有实例（弱引用集合）：热重载时统一失效 loader 缓存
    _instances: "weakref.WeakSet[OniWikiTool]" = weakref.WeakSet()
    # 去抖重建 INDEX.md 的后台任务（类级，实例间共享）
    _index_rebuild_task: "asyncio.Task[None] | None" = None

    def __init__(self, data_dir: str | None = None) -> None:
        super().__init__()
        # 数据库根目录（新条目按分类写到其下的 <分类目录>/_auto.md）
        self._data_root = Path(data_dir or _DATA_DIR).resolve()
        # 每个实例独立的 loader（测试注入临时目录；生产为真实数据目录）
        self._rag_loader = OniRagLoader(str(self._data_root))
        # 派生索引（倒排 + BM25），随 loader 返回的块列表身份变化自动重建
        self._index = OniRagIndex()
        # 跳过窗口：title -> 在此时间之前不再拉取 API（内存级，重启即失效）
        self._skip_until: dict[str, float] = {}
        # "已确认不存在"的短期缓存：keyword -> (过期时间, 提示文案)
        # （只缓存确定结论；上游异常不缓存，见 _api_lookup_and_persist）
        self._miss_cache: dict[str, tuple[float, str]] = {}
        # 正在后台更新的标题集合（防止并发重复更新）
        self._pending_updates: set[str] = set()
        self._instances.add(self)

    # ── 工具入口 ─────────────────────────────────────────────────

    async def execute(self, keyword: str, top_k: int = 1, category: str = "", **kwargs) -> str:  # type: ignore[override]
        """查询《缺氧》游戏知识（本地知识库 + 实时刷新 + 离线回退）。

        行为：
          - top_k=1（默认，查找语义）：返回最佳条目的完整内容
            （同标题多块合并），命中即后台刷新（6h 跳过窗口）保持最新；
          - top_k>1（搜索语义）：返回按相关性排序的多个结果，支持
            category 分类过滤，仅对最佳结果触发后台刷新；
          - 本地未命中：同步拉取 bwiki API（含 opensearch 兜底）并写回知识库；
          - 网络不可用：回退纯本地——有本地匹配返回本地内容
            （后台刷新静默失败不影响），无匹配给出明确提示。

        Args:
            keyword: 要查询的关键词（物品/建筑/生物名称等）
            top_k: 返回结果数量（1-10），默认 1
            category: 可选的分类过滤（本地检索场景）

        Returns:
            条目详细内容 / 排序结果列表；全部来源均未命中时返回提示信息
        """
        logger.info(f"[OniWikiTool] 开始查询，关键词: {keyword}, top_k: {top_k}, category: {category}")

        try:
            # 空查询直接返回
            if not keyword or not keyword.strip():
                return "请输入有效的搜索关键词。"

            # 限制 top_k
            top_k = max(1, min(10, int(top_k)))

            # 加载文档块
            chunks = self._rag_loader.load()
            if not chunks:
                # 本地知识库为空 → 直接走 API（网络不可用时给出提示）
                logger.warning(f"[OniWikiTool] 本地知识库为空，直接尝试 API: '{keyword}'")
                return await self._api_lookup_and_persist(keyword, category)

            # 分类过滤（仅本地检索场景；分类无结果直接提示，不触发 API）
            filtered = self._filter_by_category(chunks, category) if category else chunks
            if category and not filtered:
                return f"分类「{category}」下未找到相关内容。"

            # 派生索引检索（倒排 + BM25 + 标题/标签加成）
            self._index.ensure(chunks)
            scored = self._index.search(keyword)
            if category:
                # 分类场景按对象身份限定候选（索引仍建在全量块上，避免重复重建）
                allowed = {id(c) for c in filtered}
                scored = [(s, c) for s, c in scored if id(c) in allowed]
            top_results = scored[:top_k]

            if top_results:
                if top_k == 1:
                    # 查找语义：最佳条目所在页面全量内容（同页多块合并）+ 后台刷新
                    best = top_results[0][1]
                    key = page_key(best)
                    same_page = (
                        [c for c in filtered if page_key(c) == key]
                        if category else self._index.blocks_of_page(key)
                    ) or [best]
                    self._trigger_refresh(best.title)
                    logger.info(
                        f"[OniWikiTool] 本地知识库命中: '{best.title}' "
                        f"(score={top_results[0][0]:.2f}, 块数={len(same_page)})"
                    )
                    return "\n\n".join(self._format_chunk_reply(c) for c in same_page)

                # 搜索语义：排序结果列表 + 仅最佳结果后台刷新
                self._trigger_refresh(top_results[0][1].title)
                return self._format_search_results(top_results, len(filtered))

            # 本地未命中 → API 同步拉取 + 写回（网络不可用时降级为提示）
            logger.info(f"[OniWikiTool] 本地未命中，尝试 API 查询: '{keyword}'")
            return await self._api_lookup_and_persist(keyword, category)
        except Exception as e:
            logger.error(f"[OniWikiTool] 查询失败: {e}", exc_info=True)
            return f"知识库查询异常: {e!s}"

    async def _api_lookup_and_persist(self, keyword: str, category: str) -> str:
        """本地未命中：API 拉取 → 校验 → 分类路由写回；未命中时给出区分性提示。

        "已确认不存在"（_FETCH_NOT_FOUND）的结果会进入短期缓存（_API_MISS_TTL_SECONDS），
        避免 LLM 反复询问同一个不存在的词条时持续打 bwiki；上游异常不缓存，
        以便网络恢复后立即重试。
        """
        cached = self._miss_cache.get(keyword)
        if cached and cached[0] > time.time():
            logger.info(f"[OniWikiTool] 命中「不存在」缓存，跳过 API: '{keyword}'")
            return cached[1]

        fetch = await self._fetch_page(keyword)
        if fetch.status == _FETCH_OK:
            return await self._persist_and_return(
                fetch.title,
                fetch.source_url,
                fetch.api_text,
                category_hint=category,
                # 只有"直接查该标题"得到的规范化页名才作为改名依据（见 _PageFetch.via）
                previous_title=keyword if fetch.via == "exact" else "",
            )
        message = self._miss_message(keyword, fetch.status)
        if fetch.status == _FETCH_NOT_FOUND:
            self._miss_cache[keyword] = (
                time.time() + _API_MISS_TTL_SECONDS,
                message,
            )
        return message

    @staticmethod
    def _miss_message(keyword: str, status: str) -> str:
        """本地未命中时的提示文案（区分"Wiki 上不存在"与"上游异常/离线"）。"""
        if status == _FETCH_NOT_FOUND:
            return (
                f"未找到与「{keyword}」相关的缺氧知识"
                f"（Wiki 上不存在该词条，本地知识库亦无匹配）。"
            )
        return (
            f"未找到与「{keyword}」相关的缺氧知识"
            f"（本地知识库无匹配，且网络不可用 / API 未返回有效内容）。"
        )

    # ── 本地知识库搜索辅助 ───────────────────────────────────────

    def _filter_by_category(self, chunks: list[RagChunk], category: str) -> list[RagChunk]:
        """按分类过滤本地文档块。

        分类别名来自 utils/oni_rag_writer.CATEGORY_DIRS（与写入路由同一份定义，
        保证"检索能过滤到的分类"与"新条目会写到的分类"一致）；
        未知分类降级为对 category 字段与文件路径的子串匹配。
        """
        resolved = resolve_category(category)
        if resolved:
            canonical, dirname = resolved
            aliases = (canonical, dirname, *CATEGORY_DIRS[canonical])
            return [
                c for c in chunks
                if any(a in c.category for a in aliases)
                or any(a in c.file_path for a in aliases)
            ]
        category_lower = category.lower().strip()
        return [
            c for c in chunks
            if category_lower in c.file_path.lower() or category_lower in c.category.lower()
        ]

    def _format_chunk(self, chunk: RagChunk, rank: int) -> str:
        """格式化单个搜索结果条目（搜索列表模式，内容截断 600 字符）。"""
        lines = [f"[{rank}] {chunk.title}"]
        if chunk.section:
            lines[-1] += f" - {chunk.section}"
        if chunk.category:
            lines.append(f"    分类: {chunk.category}")
        lines.append(f"    来源: {chunk.source_url or chunk.file_path}")
        content_preview = chunk.content[:600].strip()
        if content_preview:
            lines.append(f"    内容:\n{content_preview}")
        return "\n".join(lines)

    def _format_search_results(
        self, results: list[tuple[float, RagChunk]], total: int
    ) -> str:
        """格式化排序结果列表（搜索语义输出）。"""
        output_parts = [f"找到 {len(results)} 个相关结果（共检索 {total} 个文档块）：\n"]
        for i, (_, chunk) in enumerate(results, 1):
            output_parts.append(self._format_chunk(chunk, i))
        return "\n\n".join(output_parts)

    # ── 本地知识库读取 ───────────────────────────────────────────

    def _find_chunks_by_title(self, title: str) -> list[RagChunk]:
        """按标题精确查找知识库文档块（同标题多块全部返回，就地更新时取首个）。"""
        return [c for c in self._rag_loader.load() if c.title == title]

    @staticmethod
    def _format_chunk_reply(chunk: RagChunk) -> str:
        """将知识库文档块格式化为回复（返回完整正文，标注来源）。"""
        lines = [f"【{chunk.title}】（来自本地知识库）"]
        if chunk.section:
            lines[0] += f" - {chunk.section}"
        if chunk.source_url:
            lines.append(f"来源: {chunk.source_url}")
        content = chunk.content.strip()
        if content:
            lines.append("")
            lines.append(content)
        return "\n".join(lines)

    # ── API 拉取 ─────────────────────────────────────────────────

    # ── 多源拉取（bwiki 主源 + 有序回退） ─────────────────────────
    #
    # 权威模型见 utils/wiki_sources.py。要点：
    #   - 主源 bwiki 决定"页面是否存在"；回退源只作**只读兜底**（B1 策略），
    #     因此 `via` 恒为 "exact"：回退源的规范化页名不构成"本地条目被改名"
    #     的证据，避免两套标题体系混合污染本地条目命名；
    #   - 删除必须"全链确认"（A 策略）：只要有任何源命中、报错或不可达，
    #     就不允许删除，由 may_delete() 统一裁决。

    async def _fetch_chain(self, keyword: str) -> tuple[ChainResult, _PageFetch]:
        """按源链拉取页面，返回 (链式汇总, 兼容视图)。

        链式汇总携带各源独立结论，供删除决策；兼容视图保持既有调用方
        （``_api_lookup_and_persist`` / ``_async_refresh``）的字段语义不变。
        """
        chain = await fetch_chain(keyword, max_length=_API_STORAGE_MAX_LENGTH)
        if chain.status == STATUS_OK:
            source_id = chain.source.id if chain.source else PRIMARY_SOURCE.id
            fetch = _PageFetch(
                chain.title or keyword,
                chain.url,
                chain.api_text,
                _FETCH_OK,
                "exact",
                source_id,
                dict(chain.statuses),
            )
        elif chain.status == STATUS_NOT_FOUND:
            fetch = _PageFetch(
                keyword, "", "", _FETCH_NOT_FOUND, "exact", "",
                dict(chain.statuses),
            )
        else:
            fetch = _PageFetch(
                keyword, "", "", _FETCH_ERROR, "exact", "",
                dict(chain.statuses),
            )
        return chain, fetch

    async def _fetch_page(self, keyword: str) -> _PageFetch:
        """按源链拉取页面内容，并区分「命中 / 全链确认缺页 / 不确定」。

        演化说明（2026-09）：本方法原为「只查 bwiki」。现改为多源链，但保留
        opensearch 兜底——**只在主源生效**，因为"词条被重命名/存在别名"是主源的
        规范化语义；回退源的模糊命中不改变本地命名。

        删除等破坏性操作只允许在 **全链确认缺页** 时进行：
          - 命中：返回以 【标题】 开头的正文（`source_id` 标明内容来自哪个源）；
          - 缺页：**每个**源都明确回报缺页，且无源报错/不可达；
          - 不确定：其余一切情况（API 故障 567 / 被拦截 403 / 页面未返回正文 /
            网络不可用 / opensearch 请求失败）——一律保守处理，绝不误删。

        Returns:
            _PageFetch（status 见 _FETCH_* 常量；statuses 为各源结论）。
        """
        chain, fetch = await self._fetch_chain(keyword)
        if fetch.status == _FETCH_OK:
            return fetch

        # 主源明确缺页 → opensearch 兜底（词条可能被重命名 / 存在别名）
        primary_status = fetch.statuses.get(PRIMARY_SOURCE.id, _FETCH_ERROR)
        if primary_status != _FETCH_NOT_FOUND:
            logger.warning(
                f"[OniWikiTool] 主源未确认缺页（状态={primary_status}），保守处理: "
                f"'{keyword}' 各源={fetch.statuses}"
            )
            return fetch

        logger.info(f"[OniWikiTool] 主源缺页，尝试 opensearch 搜索: '{keyword}'")
        search_results = await search_bwiki_page(keyword)
        if search_results is None:
            # 搜索请求本身失败（实测 bwiki 会返回 HTTP 567）→ 无法确认是否缺页
            logger.warning(
                f"[OniWikiTool] opensearch 请求失败，缺页无法确认，保守处理: '{keyword}'"
            )
            fetch.statuses[PRIMARY_SOURCE.id] = _FETCH_ERROR
            return _PageFetch(
                keyword, "", "", _FETCH_ERROR, "exact", "", dict(fetch.statuses)
            )
        if search_results:
            search_title, _url = search_results[0]
            result = await parse_bwiki_page_by_api(
                search_title, max_length=_API_STORAGE_MAX_LENGTH
            )
            if result.startswith("【"):
                # via="search"：标题来自模糊搜索结果，不构成"本地条目被改名"的证据
                fetch.statuses[PRIMARY_SOURCE.id] = _FETCH_OK
                return _PageFetch(
                    self._extract_title(result, search_title),
                    "",
                    result,
                    _FETCH_OK,
                    "search",
                    PRIMARY_SOURCE.id,
                    dict(fetch.statuses),
                )
            logger.warning(
                f"[OniWikiTool] opensearch 命中但拉取失败，保守处理: '{search_title}'"
            )
            fetch.statuses[PRIMARY_SOURCE.id] = _FETCH_ERROR
            return _PageFetch(
                keyword, "", "", _FETCH_ERROR, "exact", "", dict(fetch.statuses)
            )

        # opensearch 明确无候选 —— 保留上一步的链式结论，由 may_delete 裁决
        return fetch

    @staticmethod
    def _clean_title(value: str, fallback: str = "") -> str:
        """净化标题：去掉 wiki 标记（`[[A|B]]`→B、`'''`、`{{模板}}`、HTML 标签）。

        上游 wikitext 里的标题常带标记（如 `'''[[精炼金属]]'''` → `[[精炼金属]]`）。
        若原样落库：① front-matter 的 title 被污染；② 之后所有按标题的精确匹配
        （就地更新 / 删除 / 改名）全部失效，库里会留下无法收敛的重复条目。
        """
        return strip_wiki_markup(value) or strip_wiki_markup(fallback) or ""

    @staticmethod
    def _extract_title(api_text: str, fallback: str) -> str:
        """从 API 输出首行 【标题】 提取规范化标题（去 wiki 标记）。"""
        m = re.match(r"^【(.+?)】", api_text)
        raw = m.group(1).strip() if m else ""
        return OniWikiTool._clean_title(raw, fallback)

    @staticmethod
    def _build_source_url(title: str, url: str = "") -> str:
        """条目来源 URL：有现成 URL（opensearch 返回）用之，否则按 bwiki 规则构造。"""
        return url or f"https://wiki.biligame.com/oni/{urllib.parse.quote(title)}"

    @staticmethod
    def _is_valid_page_body(title: str, body: str) -> bool:
        """校验转换后的页面内容是否**安全可写入知识库**。

        返回 False 时调用方必须阻断落盘（wiki 故障 / 错误码内容的防线）：
          - 标题为空或正文为空 / 过短（<10 字符）
          - 正文仅剩标题行而无实质内容
          - 命中错误标记（"查询失败 / 未知错误 / 页面…不存在" 等）
        """
        if not title or not body:
            return False
        stripped = body.strip()
        if len(stripped) < 10:
            return False
        if stripped == f"## {title}":
            return False
        if any(marker in stripped for marker in _ERROR_MARKERS):
            return False
        return not _NOT_FOUND_RE.search(stripped)

    # ── 写回 Markdown 数据库 ─────────────────────────────────────

    async def _persist_and_return(
        self,
        title: str,
        source_url: str,
        api_text: str,
        category_hint: str = "",
        previous_title: str = "",
    ) -> str:
        """将 API 结果转换为 Markdown 并写回知识库，返回可读内容。

        落位规则（数据库是 Wiki 镜像，写法必须匹配 Wiki 的变更类型）：
          - 已有条目（按标题匹配）→ 就地更新正文，保留既有 front-matter；
          - **重命名**：本地存在 previous_title 的副本而新标题在库中不存在时，
            先把旧标题副本就地改名（避免"旧标题过期副本 + 新标题新条目"重复）；
          - 新条目 → 按分类落到 <分类目录>/_auto.md（文件内按标题序插入），
            分类判定不出则落 99_uncategorized/_auto.md。
        写盘后设跳过窗口，避免近期重复拉取。

        Args:
            title: API 返回的页面标题
            source_url: 来源 URL（opensearch 提供，可为空）
            api_text: API 原始文本
            category_hint: 调用方给出的分类提示（可为空）
            previous_title: 触发本次拉取的查询词（用于识别 Wiki 侧重命名）

        写入防线：
          - API 结果校验不通过（故障/错误码/空内容）→ 阻断写入，返回提示；
          - 写入器写前校验失败或磁盘异常 → 不落盘、原文件不变，
            返回提示而非把知识库写坏。
        """
        meta, body = convert_api_text_to_markdown(api_text, default_title=title)
        meta.setdefault("title", title)
        # 标题净化：上游可能带 wiki 标记（[[精炼金属]]），落库前必须去掉
        final_title = self._clean_title(str(meta.get("title") or ""), title)
        meta["title"] = final_title

        # 防线 1：结果校验（故障/错误码/空内容 → 阻断写入）
        if not self._is_valid_page_body(final_title, body):
            logger.warning(
                f"[OniWikiTool] API 结果校验未通过，阻断写入: '{final_title}'"
            )
            return f"未能获取「{title}」的有效 Wiki 内容（上游返回异常），已停止写入知识库。"

        meta["source"] = self._build_source_url(final_title, source_url)
        now_str = time.strftime("%Y-%m-%d %H:%M:%S")
        extra = {"updated_at": now_str}

        try:
            existing_chunks = self._find_chunks_by_title(final_title)
            # Wiki 重命名：本地旧标题副本还在（本次查询词即旧标题），而新标题在库中
            # 还没有条目 → 先就地改名，避免留下"过期旧条目 + 新条目"的重复
            if (
                not existing_chunks
                and previous_title
                and previous_title != final_title
                and self._rename_local_entry(previous_title, final_title, now_str)
            ):
                existing_chunks = self._find_chunks_by_title(final_title)
            if existing_chunks:
                existing = existing_chunks[0]
                # 已有条目：就地更新，保留全部既有 front-matter 字段
                updated = update_chunk_body(
                    existing.file_path, existing.title, body, extra_meta=extra
                )
                if updated:
                    logger.info(
                        f"[OniWikiTool] 知识库就地更新: '{final_title}' "
                        f"({existing.file_path})"
                    )
                else:
                    # 校验未通过 / 标题块消失 → 退化为按分类插入新块
                    logger.warning(
                        f"[OniWikiTool] 就地更新未命中 '{final_title}'，改为按分类插入"
                    )
                    await self._insert_new_entry(meta, extra, body, category_hint)
            else:
                await self._insert_new_entry(meta, extra, body, category_hint)
        except ValueError as e:
            # 防线 2：写入器校验失败（序列化缺陷）→ 未落盘，原文件不变
            logger.error(f"[OniWikiTool] 知识库写入被拦截（原文件未改动）: {e}")
            return f"「{title}」内容获取成功，但知识库写入校验未通过，本次未落盘。"
        except OSError as e:
            logger.error(f"[OniWikiTool] 知识库写入失败（磁盘/IO）: {e}")
            return f"「{title}」内容获取成功，但知识库写入失败: {e}"

        # 已落盘 → 显式失效自身 loader（不依赖 mtime/size 签名时序，
        # 保证本实例下一次查询立即读到最新内容）
        self._rag_loader.invalidate()
        self._schedule_index_rebuild()
        self._skip_until[final_title] = time.time() + _SKIP_UPDATE_SECONDS
        return body

    async def _insert_new_entry(
        self,
        meta: dict,
        extra: dict[str, str],
        body: str,
        category_hint: str,
    ) -> Path:
        """新条目按分类路由落位，并**按标题序插入**目标文件（不堆到文件末尾）。

        Args:
            meta: front-matter 字段（title / source 已填好）
            extra: 需合并的附加字段（如 updated_at）
            body: Markdown 正文
            category_hint: 调用方给出的分类提示（可为空）

        Returns:
            实际写入的文件路径。
        """
        final_title = str(meta["title"])
        target, canonical = await self._route_target(final_title, category_hint)
        if canonical:
            # 写入规范分类名，使 INDEX 分组与 category 过滤都能命中
            meta["category"] = canonical
        insert_chunk(target, {**meta, **extra}, body)
        logger.info(
            f"[OniWikiTool] 新条目已写入知识库: '{final_title}' → {target}"
            f"（分类: {canonical or '未分类'}）"
        )
        return target

    async def _route_target(self, title: str, category_hint: str) -> tuple[Path, str]:
        """决定新条目的落位文件：(目标文件, 规范分类名)。

        分类来源优先级：调用方 category → API 拉取 Wiki categories 映射 →
        无法判定则落 99_uncategorized/_auto.md（此时分类名为空串）。
        """
        resolved = resolve_category(category_hint)
        if resolved is None:
            wiki_categories = await fetch_page_categories(title)
            resolved = _match_category(wiki_categories)
        if resolved is None:
            return self._data_root / _UNCATEGORIZED_DIR / _AUTO_FILENAME, ""
        canonical, dirname = resolved
        return self._data_root / dirname / _AUTO_FILENAME, canonical

    # ── 本地副本的删除 / 重命名（数据库跟随 Wiki 演进） ──────────

    def _local_files_for_title(self, title: str) -> list[str]:
        """本地标题对应的文件路径（去重，保持加载顺序）。"""
        files: list[str] = []
        for chunk in self._find_chunks_by_title(title):
            if chunk.file_path not in files:
                files.append(chunk.file_path)
        return files

    def _is_auto_file(self, file_path: str) -> bool:
        """该文件是否为**自动生成**的汇总文件（`_auto.md`）。

        只有这类文件的内容是本工具写进去的，可以安全跟随上游变化；人工撰写的
        策展文件（如 `01_buildings/automation.md`）绝不能被上游缺页结论波及。
        """
        return Path(file_path).name == _AUTO_FILENAME

    def _remove_local_entry(self, title: str) -> bool:
        """移除本地标题的自动生成块（Wiki 词条已确认不存在时调用）。

        安全边界（2026-09 加固）：
          - 调用方必须先取得**全链确认**（见 may_delete）；
          - **只动 `_auto.md`**：标题若同时存在于人工策展文件，仅告警、不删除
            ——策展内容是本地知识，上游删页不代表本地贡献作废。
        """
        files = self._local_files_for_title(title)
        if not files:
            return False
        auto_files = [f for f in files if self._is_auto_file(f)]
        curated = [f for f in files if not self._is_auto_file(f)]
        if curated:
            logger.warning(
                f"[OniWikiTool] 标题 '{title}' 存在于人工策展文件，跳过删除以保护本地贡献: "
                f"{curated}"
            )
        if not auto_files:
            return False
        removed = False
        for file_path in auto_files:
            try:
                if delete_chunk(file_path, title):
                    removed = True
            except OSError as e:
                logger.error(f"[OniWikiTool] 本地副本删除失败 {file_path}: {e}")
        if removed:
            self._rag_loader.invalidate()
            self._schedule_index_rebuild()
            logger.info(f"[OniWikiTool] Wiki 词条已不存在，本地副本已移除: '{title}'")
        return removed

    def _rename_local_entry(self, old_title: str, new_title: str, updated_at: str) -> bool:
        """Wiki 词条重命名 / 重定向 → 同页块就地改名，避免重复条目与过期残留。

        拒绝改名的两种情形：
          - new_title 为空或与原标题相同（无事可做）；
          - **库中已存在 new_title 的条目**：改名会造出两个同名块（同标题不同
            source，页面身份被打乱），比保留旧副本更难收敛——此时保留旧副本并告警。
        另外，标题必须先经 _clean_title 净化（带 wiki 标记的标题不得落库）。
        """
        if not new_title or old_title == new_title:
            return False
        new_title = self._clean_title(new_title)
        if not new_title or new_title == old_title:
            return False
        if self._find_chunks_by_title(new_title):
            logger.warning(
                f"[OniWikiTool] 目标标题已存在，跳过本地改名以免重复: "
                f"'{old_title}' → '{new_title}'"
            )
            return False
        files = self._local_files_for_title(old_title)
        renamed = False
        for file_path in files:
            try:
                if rename_chunk(
                    file_path, old_title, new_title, extra_meta={"updated_at": updated_at}
                ):
                    renamed = True
            except OSError as e:
                logger.error(f"[OniWikiTool] 本地副本改名失败 {file_path}: {e}")
        if renamed:
            self._rag_loader.invalidate()
            self._schedule_index_rebuild()
            logger.info(f"[OniWikiTool] Wiki 词条已重命名: '{old_title}' → '{new_title}'")
        return renamed

    # ── 后台异步刷新（数据库时效维护） ───────────────────────────

    def _trigger_refresh(self, title: str) -> None:
        """触发后台刷新：跳过窗口内不重复拉取 API。"""
        if time.time() < self._skip_until.get(title, 0):
            logger.debug(
                f"[OniWikiTool] 跳过后台刷新: '{title}' 仍在跳过窗口内"
            )
            return

        def _consume_bg_error(exc: BaseException) -> None:
            logger.warning(f"[OniWikiTool] 后台刷新异常: {exc}")

        _bg_task = asyncio.create_task(self._async_refresh(title))
        # 持有强引用防 GC 回收；done 时自动清理
        bg_tasks.track(_bg_task, on_error=_consume_bg_error)

    async def _async_refresh(self, title: str) -> None:
        """
        后台刷新指定标题：拉取 API → 区分状态 → 按 Wiki 变更类型维护本地副本。

        流程：
          1. 调 API 获取最新内容（含 opensearch 兜底），得到 命中/缺页/异常 三态
          2. 真实缺页 → 移除本地副本（唯一允许删除的分支）
             上游异常（故障/拦截/离线）→ 什么都不做，保留本地副本
          3. 命中 → 标题变化则先就地改名（Wiki 重命名/重定向）
          4. 与知识库既有正文比对：
             · 内容未变 → 仅设跳过窗口，不重写文件（避免无谓 mtime 抖动）
             · 内容有变 → 就地更新；新条目则按分类插入 <分类目录>/_auto.md
        """
        if title in self._pending_updates:
            logger.debug(f"[OniWikiTool] 跳过并发刷新: {title}")
            return

        self._pending_updates.add(title)
        try:
            fetch = await self._fetch_page(title)
            if fetch.status == _FETCH_NOT_FOUND:
                # 删除**必须"全链确认"**（A 策略）：只要有任何源命中、报错或
                # 不可达就不允许删除。这里再显式过一遍 may_delete，避免把
                # "单源缺页 + 其余源不可达"误当成"页面已删除"。
                allowed, reason = may_delete(
                    ChainResult(status=STATUS_NOT_FOUND, statuses=dict(fetch.statuses))
                )
                if not allowed:
                    logger.warning(
                        f"[OniWikiTool] 疑似缺页但未获全链确认，保留本地副本: "
                        f"'{title}'（{reason}）"
                    )
                    return
                if not _allow_auto_delete_setting():
                    # 全链确认成立但自动删除被关闭（默认）——只报告不落盘，
                    # 避免在"回退源长期不可达"的现实下产生不可逆损失。
                    logger.warning(
                        f"[OniWikiTool] 全链确认缺页: '{title}'（{reason}）；"
                        f"自动删除当前关闭，仅报告不删除本地副本"
                    )
                    return
                self._remove_local_entry(title)
                return
            if fetch.status != _FETCH_OK:
                logger.warning(
                    f"[OniWikiTool] 后台刷新未取到内容（上游异常），保留本地副本: {title}"
                )
                return

            meta, body = convert_api_text_to_markdown(
                fetch.api_text, default_title=fetch.title
            )
            # 标题净化（去 [[..]]/''' 等 wiki 标记），避免污染本地条目标题
            final_title = self._clean_title(str(meta.get("title") or ""), fetch.title)
            meta["title"] = final_title
            now_str = time.strftime("%Y-%m-%d %H:%M:%S")

            # 防线：故障/错误码/空内容 → 阻断写入（不落盘）
            if not self._is_valid_page_body(final_title, body):
                logger.warning(
                    f"[OniWikiTool] 后台刷新结果校验未通过，阻断写入: '{final_title}'"
                )
                return

            # Wiki 重命名 / 重定向：仅当标题来自"直接查询该标题"时改本地副本
            # （MW 解析重定向后的规范化页名）；opensearch 模糊命中的标题不构成证据
            if final_title.strip() != title.strip():
                if fetch.via == "exact":
                    self._rename_local_entry(title, final_title, now_str)
                else:
                    logger.info(
                        f"[OniWikiTool] 标题来自 opensearch 模糊命中（{title} → "
                        f"{final_title}），不做本地改名以免误合并条目"
                    )

            existing_chunks = self._find_chunks_by_title(final_title)
            # 条目来源 URL：**每次刷新都重算**（页面 URL 会随 Wiki 改版漂移，
            # 旧实现只合并 updated_at，导致 source 永久指向失效地址）。
            source_url = fetch.source_url or self._build_source_url(final_title)
            # 同页多块判定：若这些块分属多个页面 URL，则本标题其实是"标题碰撞"
            # （不同页面共用标题），此时任何按标题的整体替换都是危险的。
            page_urls = self._distinct_page_urls(existing_chunks)
            is_multi_block_page = len(page_urls) == 1 and len(existing_chunks) > 1
            written = False
            if existing_chunks and self._body_hash(existing_chunks[0].content) == self._body_hash(body):
                logger.info(
                    f"[OniWikiTool] 后台刷新: '{final_title}' 内容无变化，"
                    f"跳过 {_SKIP_UPDATE_SECONDS // 3600}h"
                )
                # 内容虽未变，source 仍可能已漂移 → 单独刷新（不改正文）
                if not is_multi_block_page:
                    self._refresh_source_meta(existing_chunks, source_url)
                    written = True
            elif is_multi_block_page:
                # 多块页：正文是**整页**文本，无法与各小节块对齐；整体替换会让
                # 多个块退化为同一份全页正文（重复内容），而按标题删除又会连带
                # 删掉整页（这些块的标题相同）。故只刷新 source，不动正文。
                logger.warning(
                    f"[OniWikiTool] 多块页（{len(existing_chunks)} 块 / {len(page_urls)} 页），"
                    f"仅刷新 source 不覆盖正文以免产生重复内容: '{final_title}'；"
                    f"如需同步正文请人工合并该页"
                )
                self._refresh_source_meta(existing_chunks, source_url)
                written = True
            elif existing_chunks:
                # 单块页：安全地就地替换正文 + 刷新 source
                updated = update_chunk_body(
                    existing_chunks[0].file_path,
                    existing_chunks[0].title,
                    body,
                    extra_meta={"updated_at": now_str, "source": source_url},
                )
                if updated:
                    logger.info(
                        f"[OniWikiTool] 后台刷新: '{final_title}' 知识库已就地更新"
                        f"（正文 + source 已刷新）"
                    )
                else:
                    # 就地更新失败（块定位不到）→ 退回按分类插入，
                    # 避免"既没更新也没新增"的静默丢更新
                    logger.warning(
                        f"[OniWikiTool] 后台刷新: '{final_title}' 就地更新失败，改为插入新条目"
                    )
                    await self._insert_new_entry(
                        {"title": final_title, "source": source_url},
                        {"updated_at": now_str},
                        body,
                        "",
                    )
                written = True
            else:
                await self._insert_new_entry(
                    {"title": final_title, "source": source_url},
                    {"updated_at": now_str},
                    body,
                    "",
                )
                logger.info(
                    f"[OniWikiTool] 后台刷新: '{final_title}' 新条目已写入知识库"
                )
                written = True

            if written:
                # 已落盘 → 显式失效自身 loader（不依赖 mtime/size 签名时序）
                self._rag_loader.invalidate()
                self._schedule_index_rebuild()
            self._skip_until[final_title] = time.time() + _SKIP_UPDATE_SECONDS
        except Exception as e:
            logger.error(
                f"[OniWikiTool] 后台刷新异常 '{title}': {e}", exc_info=True
            )
        finally:
            self._pending_updates.discard(title)

    @staticmethod
    def _body_hash(body: str) -> str:
        """计算正文哈希，用于内容变更检测。"""
        return hashlib.sha256(body.strip().encode("utf-8")).hexdigest()

    def _distinct_page_urls(self, chunks: list[RagChunk]) -> set[str]:
        """同标题块涉及的页面 URL 集合（用于判定是否"同页多块"）。"""
        return {c.source_url for c in chunks}

    def _refresh_source_meta(self, chunks: list[RagChunk], page_url: str) -> int:
        """仅把 `source:` 刷新为当前权威 URL（不改正文）。

        多块页（同一 Wiki 页面被拆成多个小节块）**只做这一步**：正文整体替换
        无法按小节对齐，会令多个块退化为同一份全页正文（重复内容），因此正文
        同步只对单块页执行（见 `_async_refresh`）。

        实现上按"文件 + 标题"逐个块改写；`update_chunk_body` 会作用到文件内
        **全部同名块**，对多块页正是所需（这些块的标题本就相同），但正文传入
        各块自身内容，保证正文不被改动。

        Returns:
            成功改写的文件数。
        """
        if not page_url:
            return 0
        by_file: dict[str, list[RagChunk]] = {}
        for c in chunks:
            by_file.setdefault(c.file_path, []).append(c)
        touched = 0
        for group in by_file.values():
            # 各块正文逐一回填自身内容 → 只有 front-matter 的 source 变化
            ok = True
            for c in group:
                if c.source_url == page_url:
                    continue
                if not update_chunk_body(
                    c.file_path, c.title, c.content, extra_meta={"source": page_url}
                ):
                    ok = False
            if ok:
                touched += 1
        return touched


    # ── INDEX.md 自动重建（知识库不入库后的索引新鲜度保障） ────────

    def _autobuild_index_enabled(self) -> bool:
        """仅对生产默认数据目录自动重建索引（测试注入的临时目录跳过）。"""
        return self._data_root == Path(_DATA_DIR).resolve()

    def _schedule_index_rebuild(self) -> None:
        """去抖重建 INDEX.md（后台执行；失败只告警，不影响知识库写入）。"""
        if not self._autobuild_index_enabled():
            return

        async def _run() -> None:
            try:
                await asyncio.sleep(_INDEX_REBUILD_DELAY)
                await asyncio.to_thread(rebuild_index_file, str(self._data_root))
            except asyncio.CancelledError:
                raise
            except Exception as e:  # 索引是派生数据，失败不阻断主流程
                logger.warning(f"[OniWikiTool] INDEX.md 重建失败: {e}")

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            # 无事件循环（同步调用路径）：直接重建
            try:
                rebuild_index_file(str(self._data_root))
            except Exception as e:
                logger.warning(f"[OniWikiTool] INDEX.md 重建失败: {e}")
            return

        task = type(self)._index_rebuild_task
        if task is not None and not task.done():
            task.cancel()
        task = loop.create_task(_run())
        type(self)._index_rebuild_task = task
        bg_tasks.track(task)

    # ── 热重载清理 ───────────────────────────────────────────────

    @classmethod
    def _clear_cache(cls) -> None:
        """清空所有实例的 loader 缓存与跳过窗口（热重载时调用）。"""
        for inst in list(cls._instances):
            inst._rag_loader.invalidate()
            inst._skip_until.clear()
            inst._miss_cache.clear()
        logger.debug(f"[OniWikiTool] 已失效 {len(cls._instances)} 个实例的知识库缓存")


# 在模块加载时注册缓存清理函数
register_cache_cleaner(OniWikiTool._clear_cache)
