# core/tools/oni_wiki.py
"""
《缺氧》Wiki 查询工具（明文 Markdown 数据库版）。

数据模型：data/oni_rag/**/*.md 明文 Markdown 是《缺氧》数据库的唯一事实来源
（SSOT，运行时由 OniRagLoader 解析，无 JSON 缓存、无二进制索引）。

  - **读取**：本地 Markdown 知识库（按标题精确/模糊匹配）→ MediaWiki API
    （bwiki，兜底）。
  - **更新**：后台异步刷新拉取 API 后**直接写回 Markdown**（经
    utils/oni_rag_writer.py）：
      · 条目已存在（按标题匹配）→ 就地更新正文，保留其余 front-matter；
      · 条目不存在 → 追加到自动更新文件 data/oni_rag/17_wiki_auto.md。
    数据库随工具使用持续演进（生产预期行为，不做长期保护）；
    测试一律通过构造函数注入临时目录，绝不触碰真实数据。

原 JSON 持久缓存（data/oni_wiki_cache.json）已移除：Markdown 即缓存。
API 请求频率由内存级跳过窗口（hash 未变/已更新后 6 小时内不重拉）控制，
避免触发 bwiki 封禁。

写入防线（防止把知识库写坏）：
  - 结果校验：API 故障 / 错误码 / 空内容 / 过短正文 → 阻断写入；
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

from base.tool_base import BaseTool
from utils.infra.cache_registry import register_cache_cleaner
from utils.infra.logger import logger
from utils.oni_rag import OniRagLoader, RagChunk
from utils.oni_rag_writer import (
    append_chunk,
    convert_api_text_to_markdown,
    update_chunk_body,
)
from utils.parser.bwiki_api_parser import parse_bwiki_page_by_api, search_bwiki_page
from utils.state import bg_tasks

# ── 常量 ─────────────────────────────────────────────────────────────

# RAG 模糊匹配的最低分数阈值，高于此值认为标题匹配可靠
_RAG_SCORE_THRESHOLD = 3.0

# Markdown 数据库根目录（测试通过构造函数覆盖）
_DATA_DIR = "data/oni_rag"

# 自动更新文件：新条目（知识库中不存在）追加到这里；既有条目就地更新不落此处
_AUTO_FILE = "data/oni_rag/17_wiki_auto.md"

# API 内容存储长度上限（写入数据库的正文长度；响应展示与存储一致）
_API_STORAGE_MAX_LENGTH = 6000

# 内容确认未变 / 已更新后，跳过再次拉取 API 的时长（秒）
_SKIP_UPDATE_SECONDS = 6 * 3600  # 6 小时

# 从 API 拉取结果中识别"故障/错误"的标记（防御上游返回格式变化）
#   - "页面「X」不存在"：bwiki 缺页消息（正常不会以 【 开头，双保险）
#   - "Wiki API 查询失败 / 解析页面时发生未知错误"：解析器异常文案
_ERROR_MARKERS = (
    "Wiki API 查询失败",
    "解析页面时发生未知错误",
    "获取页面时发生未知错误",
)
_NOT_FOUND_RE = re.compile(r"页面「.+?」不存在")


# ── 工具类 ──────────────────────────────────────────────────────────

class OniWikiTool(BaseTool):
    """《缺氧》Wiki 查询工具（Markdown 数据库版）"""

    name = "query_oni_wiki"
    description = (
        "查询《缺氧》游戏 Wiki 信息。输入物品、建筑或生物名称，返回该条目的详细攻略内容，包括用途、生产配方、属性等。"
        "当用户询问缺氧相关攻略、物品属性、合成配方时使用。"
        "查询结果来自本地明文 Markdown 知识库（data/oni_rag），未命中时自动从"
        "bwiki MediaWiki API 拉取并写回知识库，后续查询命中本地即可。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "keyword": {"type": "string", "description": "要查询的关键词"}
        },
        "required": ["keyword"],
    }

    # 所有实例（弱引用集合）：热重载时统一失效 loader 缓存
    _instances: "weakref.WeakSet[OniWikiTool]" = weakref.WeakSet()

    def __init__(
        self,
        data_dir: str | None = None,
        auto_file: str | None = None,
    ) -> None:
        super().__init__()
        # 每个实例独立的 loader（测试注入临时目录；生产为真实数据目录）
        self._rag_loader = OniRagLoader(data_dir or _DATA_DIR)
        self._auto_file = Path(auto_file or _AUTO_FILE).resolve()
        # 跳过窗口：title -> 在此时间之前不再拉取 API（内存级，重启即失效）
        self._skip_until: dict[str, float] = {}
        # 正在后台更新的标题集合（防止并发重复更新）
        self._pending_updates: set[str] = set()
        self._instances.add(self)

    # ── 工具入口 ─────────────────────────────────────────────────

    async def execute(self, keyword: str, **kwargs) -> str:  # type: ignore[override]
        """查询《缺氧》Wiki 条目内容。

        按 本地 Markdown 知识库 → MediaWiki API（含 opensearch 兜底）的顺序取数；
        API 拉取结果直接写回 Markdown 数据库（就地更新 / 追加），
        数据库随使用持续演进。

        Args:
            keyword: 要查询的关键词（物品/建筑/生物名称等）

        Returns:
            条目详细内容；全部来源均未命中时返回提示信息
        """
        logger.info(f"[OniWikiTool] 开始查询，关键词: {keyword}")

        # ---- Step 1: 本地知识库标题匹配 ----
        chunks = self._rag_loader.load()
        best_title, best_chunk, best_score = self._best_match(chunks, keyword)

        if best_chunk and best_score >= _RAG_SCORE_THRESHOLD:
            # 本地命中 → 返回完整正文，并后台刷新（保持数据库时效）。
            # 同标题可能有多个文档块（页面按小节拆分，如"水"12 块），
            # 全部返回以保证覆盖完整页面。
            same_title = self._find_chunks_by_title(best_title)
            if not same_title:
                same_title = [best_chunk]
            self._trigger_refresh(best_title)
            logger.info(
                f"[OniWikiTool] 本地知识库命中: '{best_title}' "
                f"(score={best_score:.1f}, 块数={len(same_title)})"
            )
            return "\n\n".join(self._format_chunk_reply(c) for c in same_title)

        # ---- Step 2: 本地未命中，API 兜底（同步拉取 + 写回知识库） ----
        logger.info(
            f"[OniWikiTool] 本地未命中，尝试 API 查询: '{keyword}'"
        )
        title, source_url, result = await self._fetch_page(keyword)
        if result:
            return self._persist_and_return(title, source_url, result)

        # ---- Step 3: 全部失败，返回提示 ----
        return (
            f"未找到与「{keyword}」相关的 Wiki 信息。"
            f"可尝试使用 oni_rag_search 工具搜索本地知识库。"
        )

    # ── 本地知识库读取 ───────────────────────────────────────────

    def _best_match(
        self, chunks: list[RagChunk], keyword: str
    ) -> tuple[str, RagChunk | None, float]:
        """在知识库中模糊匹配最佳条目（标题/标签/内容加权评分）。"""
        best_title = keyword
        best_chunk: RagChunk | None = None
        best_score = 0.0
        for chunk in chunks:
            score = self._score_chunk(chunk, keyword)
            if score > best_score:
                best_score = score
                best_chunk = chunk
                best_title = chunk.title
        return best_title, best_chunk, best_score

    @staticmethod
    def _score_chunk(chunk: RagChunk, query: str) -> float:
        """计算文档块与查询的相关性分数（与 oni_rag 评分逻辑一致）。"""
        query_lower = query.lower()
        score = 0.0

        title_lower = chunk.title.lower()
        if title_lower == query_lower:
            score += 10.0
        elif query_lower in title_lower:
            score += 5.0
        elif any(word in title_lower for word in query_lower.split()):
            score += 2.0

        for tag in chunk.tags:
            tag_lower = tag.lower()
            if query_lower == tag_lower:
                score += 3.0
            elif query_lower in tag_lower or tag_lower in query_lower:
                score += 2.0

        section_lower = chunk.section.lower()
        if section_lower and (query_lower == section_lower or query_lower in section_lower):
            score += 2.0

        content_lower = chunk.content.lower()
        score += content_lower.count(query_lower) * 1.0
        for word in query_lower.split():
            if len(word) > 1:
                score += content_lower.count(word) * 0.5

        return score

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

    async def _fetch_page(
        self, keyword: str
    ) -> tuple[str, str, str]:
        """从 bwiki 拉取页面内容：精确查询 → opensearch 兜底。

        Returns:
            (标题, 来源URL, 内容)；失败时内容为空串。
        """
        result = await parse_bwiki_page_by_api(
            keyword, max_length=_API_STORAGE_MAX_LENGTH
        )
        if result.startswith("【"):
            return self._extract_title(result, keyword), "", result

        logger.warning(
            f"[OniWikiTool] API 精确查询失败 ({result[:60]}), "
            f"尝试 opensearch 搜索"
        )
        search_results = await search_bwiki_page(keyword)
        if search_results:
            search_title, url = search_results[0]
            result = await parse_bwiki_page_by_api(
                search_title, max_length=_API_STORAGE_MAX_LENGTH
            )
            if result.startswith("【"):
                return self._extract_title(result, search_title), url, result
        return keyword, "", ""

    @staticmethod
    def _extract_title(api_text: str, fallback: str) -> str:
        """从 API 输出首行 【标题】 提取规范化标题。"""
        m = re.match(r"^【(.+?)】", api_text)
        return m.group(1).strip() if m else fallback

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

    def _persist_and_return(
        self, title: str, source_url: str, api_text: str
    ) -> str:
        """将 API 结果转换为 Markdown 并写回知识库，返回可读内容。

        就地更新（已有条目）或追加（新条目，写入 17_wiki_auto.md），
        然后设跳过窗口避免近期重复拉取。

        写入防线：
          - API 结果校验不通过（故障/错误码/空内容）→ 阻断写入，返回提示；
          - 写入器写前校验失败或磁盘异常 → 不落盘、原文件不变，
            返回提示而非把知识库写坏。
        """
        meta, body = convert_api_text_to_markdown(api_text, default_title=title)
        meta.setdefault("title", title)
        final_title = meta["title"]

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
                    # 校验未通过 / 标题块消失 → 退化为追加
                    logger.warning(
                        f"[OniWikiTool] 就地更新未命中 '{final_title}'，改为追加"
                    )
                    append_chunk(self._auto_file, {**meta, **extra}, body)
            else:
                append_chunk(self._auto_file, {**meta, **extra}, body)
                logger.info(
                    f"[OniWikiTool] 新条目已写入知识库: '{final_title}' "
                    f"→ {self._auto_file}"
                )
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
        self._skip_until[final_title] = time.time() + _SKIP_UPDATE_SECONDS
        return body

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
        后台刷新指定标题：拉取 API → 与知识库正文 hash 比对 → 写回 Markdown。

        流程：
          1. 调 API 获取最新内容（含 opensearch 兜底）
          2. 转换为 Markdown 正文
          3. 与知识库既有正文比对：
             · 内容未变 → 仅设跳过窗口，不重写文件（避免无谓 mtime 抖动）
             · 内容有变 → 就地更新（新条目则追加到自动更新文件）
        """
        if title in self._pending_updates:
            logger.debug(f"[OniWikiTool] 跳过并发刷新: {title}")
            return

        self._pending_updates.add(title)
        try:
            fetch_title, source_url, result = await self._fetch_page(title)
            if not result:
                logger.warning(f"[OniWikiTool] 后台刷新失败，API 不可用: {title}")
                return

            meta, body = convert_api_text_to_markdown(result, default_title=fetch_title)
            final_title = meta["title"]
            now_str = time.strftime("%Y-%m-%d %H:%M:%S")

            # 防线：故障/错误码/空内容 → 阻断写入（不落盘）
            if not self._is_valid_page_body(final_title, body):
                logger.warning(
                    f"[OniWikiTool] 后台刷新结果校验未通过，阻断写入: '{final_title}'"
                )
                return

            existing_chunks = self._find_chunks_by_title(final_title)
            written = False
            if existing_chunks:
                if self._body_hash(existing_chunks[0].content) == self._body_hash(body):
                    logger.info(
                        f"[OniWikiTool] 后台刷新: '{final_title}' 内容无变化，"
                        f"跳过 {_SKIP_UPDATE_SECONDS // 3600}h"
                    )
                else:
                    # 同标题多块时仅就地更新首个块（代表页面主体），
                    # 其余小节块保持不动，避免重复内容
                    updated = update_chunk_body(
                        existing_chunks[0].file_path, existing_chunks[0].title, body,
                        extra_meta={"updated_at": now_str},
                    )
                    logger.info(
                        f"[OniWikiTool] 后台刷新: '{final_title}' "
                        f"知识库已更新（{'就地' if updated else '追加'}）"
                    )
                    if not updated:
                        append_chunk(
                            self._auto_file,
                            {"title": final_title, "updated_at": now_str},
                            body,
                        )
                    written = True
            else:
                append_chunk(
                    self._auto_file,
                    {
                        "title": final_title,
                        "source": self._build_source_url(final_title, source_url),
                        "updated_at": now_str,
                    },
                    body,
                )
                logger.info(
                    f"[OniWikiTool] 后台刷新: '{final_title}' 新条目已写入知识库"
                )
                written = True

            if written:
                # 已落盘 → 显式失效自身 loader（不依赖 mtime/size 签名时序）
                self._rag_loader.invalidate()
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

    # ── 热重载清理 ───────────────────────────────────────────────

    @classmethod
    def _clear_cache(cls) -> None:
        """清空所有实例的 loader 缓存与跳过窗口（热重载时调用）。"""
        for inst in list(cls._instances):
            inst._rag_loader.invalidate()
            inst._skip_until.clear()
        logger.debug(f"[OniWikiTool] 已失效 {len(cls._instances)} 个实例的知识库缓存")


# 在模块加载时注册缓存清理函数
register_cache_cleaner(OniWikiTool._clear_cache)
