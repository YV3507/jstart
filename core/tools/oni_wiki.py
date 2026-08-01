# core/tools/oni_wiki.py
"""
《缺氧》Wiki 查询工具。
优先使用本地持久化缓存与 RAG 知识库，
MediaWiki API 仅用于后台异步更新，大幅降低请求频率避免 IP 封禁。

架构: 持久缓存 >> RAG 本地知识库 >> MediaWiki API(兜底)
更新策略: 懒更新 + hash 比对 + 跳过窗口
"""

import asyncio
import hashlib
import json
import time
from pathlib import Path
from typing import Any

from core.tools.base import BaseTool
from core.tools.oni_rag import OniRagLoader, RagChunk
from utils.infra.cache_registry import register_cache_cleaner
from utils.infra.logger import logger
from utils.parser.bwiki_api_parser import parse_bwiki_page_by_api, search_bwiki_page

# ── 常量 ─────────────────────────────────────────────────────────────

# RAG 模糊匹配的最低分数阈值，高于此值认为匹配可靠
_RAG_SCORE_THRESHOLD = 3.0

# 持久化缓存文件路径（data/ 已在 .gitignore 中）
_CACHE_FILE = "data/oni_wiki_cache.json"

# hash 一致后跳过更新的时长（秒）
_SKIP_UPDATE_SECONDS = 6 * 3600  # 6 小时

# 缓存条目的最大寿命（超过此时间即使 hash 未变也强制更新一次）
_CACHE_MAX_AGE_SECONDS = 24 * 3600  # 24 小时


# ── 工具类 ──────────────────────────────────────────────────────────

class OniWikiTool(BaseTool):
    """《缺氧》Wiki 查询工具（持久缓存版）"""

    # 后台更新任务追踪集，防止 fire-and-forget 缓存更新任务被 GC 回收
    _bg_tasks: set[asyncio.Task] = set()

    name = "query_oni_wiki"
    description = (
        "查询《缺氧》游戏 Wiki 信息。输入物品、建筑或生物名称，返回该条目的详细攻略内容，包括用途、生产配方、属性等。"
        "当用户询问缺氧相关攻略、物品属性、合成配方时使用。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "keyword": {"type": "string", "description": "要查询的关键词"}
        },
        "required": ["keyword"],
    }

    # ── 类级状态 ──────────────────────────────────────────────────

    # 共享 RAG 加载器
    _rag_loader: OniRagLoader = OniRagLoader()

    # 持久化缓存（内存镜像 + JSON 文件落地）
    _cache: dict[str, Any] = {}
    _cache_loaded: bool = False

    # 正在后台更新的标题集合（防止并发重复更新）
    _pending_updates: set = set()

    # ── 持久化缓存 IO ────────────────────────────────────────────

    @classmethod
    def _cache_path(cls) -> Path:
        return Path(_CACHE_FILE).resolve()

    @classmethod
    def _ensure_cache_loaded(cls) -> None:
        """延迟加载缓存文件到内存"""
        if cls._cache_loaded:
            return
        cache_path = cls._cache_path()
        if cache_path.exists():
            try:
                data = json.loads(cache_path.read_text(encoding="utf-8"))
                cls._cache = data.get("entries", {})
                logger.info(
                    f"[OniWikiTool] 持久缓存已加载: {len(cls._cache)} 条记录"
                )
            except (json.JSONDecodeError, OSError) as e:
                logger.warning(f"[OniWikiTool] 缓存文件损坏，将重建: {e}")
                cls._cache = {}
        else:
            cls._cache = {}
        cls._cache_loaded = True

    @classmethod
    def _save_cache(cls) -> None:
        """将内存缓存写入磁盘"""
        try:
            cache_path = cls._cache_path()
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            data = {"entries": cls._cache}
            cache_path.write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError as e:
            logger.error(f"[OniWikiTool] 缓存写入失败: {e}")

    @classmethod
    def _get_cache_entry(cls, title: str) -> dict[str, Any] | None:
        """按标题获取缓存条目"""
        cls._ensure_cache_loaded()
        key = hashlib.md5(title.encode()).hexdigest()
        return cls._cache.get(key)

    @classmethod
    def _set_cache_entry(
        cls,
        title: str,
        content: str,
        content_hash: str,
        *,
        skip_update: bool = False,
    ) -> None:
        """写入缓存条目并持久化"""
        cls._ensure_cache_loaded()
        key = hashlib.md5(title.encode()).hexdigest()
        now = time.time()
        entry: dict[str, Any] = {
            "title": title,
            "content": content,
            "hash": content_hash,
            "updated_at": now,
            "last_verified_at": now,
            "skip_update_until": (now + _SKIP_UPDATE_SECONDS) if skip_update else 0,
        }
        cls._cache[key] = entry
        cls._save_cache()

    @classmethod
    def _mark_verified(cls, title: str, content_hash: str) -> None:
        """hash 一致时的轻量更新：仅打时间戳和跳过标记"""
        cls._ensure_cache_loaded()
        key = hashlib.md5(title.encode()).hexdigest()
        entry = cls._cache.get(key)
        if entry is None:
            return
        now = time.time()
        entry["last_verified_at"] = now
        entry["skip_update_until"] = now + _SKIP_UPDATE_SECONDS
        entry["hash"] = content_hash  # 确保 hash 一致
        cls._save_cache()

    @classmethod
    def _clear_cache(cls) -> None:
        """清理缓存（内存 + 磁盘）"""
        old_count = len(cls._cache)
        cls._cache = {}
        cls._cache_loaded = False
        # 删除磁盘文件
        cache_path = cls._cache_path()
        if cache_path.exists():
            try:
                cache_path.unlink()
            except OSError:
                pass
        logger.debug(f"[OniWikiTool] 持久缓存已清除: {old_count} 条记录")

    # ── RAG 匹配 ─────────────────────────────────────────────────

    def _rag_match(self, keyword: str, top_k: int = 3) -> list[tuple[float, RagChunk]]:
        """使用 RAG 知识库进行模糊匹配"""
        chunks = self._rag_loader.load()
        if not chunks:
            return []

        scored: list[tuple[float, RagChunk]] = []
        for chunk in chunks:
            score = self._score_chunk(chunk, keyword)
            if score > 0:
                scored.append((score, chunk))

        scored.sort(key=lambda x: -x[0])
        return scored[:top_k]

    @staticmethod
    def _score_chunk(chunk: RagChunk, query: str) -> float:
        """计算文档块与查询的相关性分数（与 oni_rag 评分逻辑一致）"""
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

    def _format_rag_fallback(self, chunk: RagChunk, keyword: str) -> str:
        """将 RAG 文档块格式化为兜底回复"""
        lines = [f"【{chunk.title}】（来自本地知识库，内容时效性有限）"]
        if chunk.section:
            lines[0] += f" - {chunk.section}"
        if chunk.source_url:
            lines.append(f"来源: {chunk.source_url}（请注意该 URL 可能不可靠）")
        content = chunk.content[:1500].strip()
        if content:
            lines.append("")
            lines.append(content)
        return "\n".join(lines)

    # ── 后台异步更新 ─────────────────────────────────────────────

    async def _async_update_cache(self, title: str) -> None:
        """
        后台异步更新指定标题的缓存。
        通过 hash 对比决定是否真正更新内容。

        流程：
          1. 调 API 获取最新内容
          2. 计算内容 hash
          3. 如果与缓存 hash 一致 → _mark_verified（设 skip_update_until）
          4. 如果不一致 → 更新缓存内容 + hash
        """
        # 防并发：同一条目正在更新则跳过
        if title in self._pending_updates:
            logger.debug(f"[OniWikiTool] 跳过并发更新: {title}")
            return

        self._pending_updates.add(title)
        try:
            # 尝试精确查询
            result = await parse_bwiki_page_by_api(title)
            if not result.startswith("【"):
                # 精确查询失败，尝试 opensearch
                search_results = await search_bwiki_page(title)
                if search_results:
                    search_title, _ = search_results[0]
                    result = await parse_bwiki_page_by_api(search_title)
                    if result.startswith("【"):
                        title = search_title
                    else:
                        logger.warning(
                            f"[OniWikiTool] 后台更新失败，API 不可用: {title}"
                        )
                        return
                else:
                    logger.warning(
                        f"[OniWikiTool] 后台更新失败，条目不存在: {title}"
                    )
                    return

            # 计算 hash 并与缓存比对
            new_hash = hashlib.sha256(result.encode()).hexdigest()
            cached = self._get_cache_entry(title)

            if cached and cached.get("hash") == new_hash:
                # 内容未变 → 仅打标记
                self._mark_verified(title, new_hash)
                logger.info(
                    f"[OniWikiTool] 后台更新: '{title}' 内容无变化，"
                    f"跳过 {_SKIP_UPDATE_SECONDS // 3600}h"
                )
            else:
                # 内容有变或首次写入
                self._set_cache_entry(title, result, new_hash, skip_update=True)
                logger.info(
                    f"[OniWikiTool] 后台更新: '{title}' 缓存已更新"
                    f"（{'首次' if not cached else '内容变更'}）"
                )

        except Exception as e:
            logger.error(
                f"[OniWikiTool] 后台更新异常 '{title}': {e}", exc_info=True
            )
        finally:
            self._pending_updates.discard(title)

    def _trigger_async_update(self, title: str) -> None:
        """
        触发后台异步更新。
        如果该条目被标记跳过更新，则不触发。
        """
        cached = self._get_cache_entry(title)
        if cached:
            skip_until = cached.get("skip_update_until", 0)
            now = time.time()
            if skip_until > now:
                logger.debug(
                    f"[OniWikiTool] 跳过后台更新: '{title}' "
                    f"仍在跳过窗口内（剩余 {int(skip_until - now)}s）"
                )
                return

        def _consume_bg_task(t: asyncio.Task) -> None:
            # 已取消的任务调用 exception() 会抛 CancelledError，须先判断
            if t.cancelled():
                return
            exc = t.exception()
            if exc is not None:
                logger.warning(f"[OniWikiTool] 后台更新异常: {exc}")

        _bg_task = asyncio.create_task(self._async_update_cache(title))
        self._bg_tasks.add(_bg_task)
        _bg_task.add_done_callback(self._bg_tasks.discard)
        _bg_task.add_done_callback(_consume_bg_task)

    # ── 主入口 ───────────────────────────────────────────────────

    async def execute(self, keyword: str, **kwargs) -> str:  # type: ignore[override]
        logger.info(f"[OniWikiTool] 开始查询，关键词: {keyword}")

        # ---- Step 1: RAG 模糊匹配，找到最佳条目名称 ----
        rag_matches = self._rag_match(keyword)
        best_title = keyword
        best_chunk: RagChunk | None = None
        best_score = 0.0

        if rag_matches:
            best_score, best_chunk = rag_matches[0]
            if best_score >= _RAG_SCORE_THRESHOLD:
                best_title = best_chunk.title
                logger.info(
                    f"[OniWikiTool] RAG 模糊匹配: '{keyword}' → '{best_title}' "
                    f"(score={best_score:.1f})"
                )
            else:
                logger.info(
                    f"[OniWikiTool] RAG 匹配分数不足 (score={best_score:.1f})，"
                    f"使用原词: '{keyword}'"
                )

        # ---- Step 2: 查持久缓存 ----
        cached = self._get_cache_entry(best_title)
        if cached:
            skip_until = cached.get("skip_update_until", 0)
            now = time.time()

            if skip_until > now:
                # 新鲜缓存 → 直接返回，不触发任何更新
                logger.info(
                    f"[OniWikiTool] 使用新鲜缓存: '{best_title}'"
                )
                return cached["content"]
            # 有缓存但过期 → 返回缓存，触发后台更新
            logger.info(
                f"[OniWikiTool] 使用缓存（触发后台更新）: '{best_title}'"
            )
            self._trigger_async_update(best_title)
            return cached["content"]

        # ---- Step 3: 缓存未命中，降级到 RAG ----
        if best_chunk and best_score >= _RAG_SCORE_THRESHOLD:
            rag_content = self._format_rag_fallback(best_chunk, keyword)
            # 将 RAG 内容暂存到缓存（hash 为空标记，后续 API 更新后会覆盖）
            placeholder_hash = hashlib.sha256(rag_content.encode()).hexdigest()
            self._set_cache_entry(best_title, rag_content, placeholder_hash)
            # 触发后台 API 更新
            self._trigger_async_update(best_title)
            logger.info(
                f"[OniWikiTool] 缓存未命中，返回 RAG 内容并触发后台更新: "
                f"'{best_title}'"
            )
            return rag_content

        # ---- Step 4: RAG 也无匹配，API 兜底（同步调用） ----
        logger.info(
            f"[OniWikiTool] 缓存和 RAG 均未命中，尝试 API 查询: '{best_title}'"
        )
        bwiki_result = await parse_bwiki_page_by_api(best_title)

        if bwiki_result.startswith("【"):
            # API 成功 → 写入缓存并返回
            content_hash = hashlib.sha256(bwiki_result.encode()).hexdigest()
            self._set_cache_entry(best_title, bwiki_result, content_hash, skip_update=True)
            logger.info(
                f"[OniWikiTool] API 查询成功，内容长度 {len(bwiki_result)} 字符"
            )
            return bwiki_result

        # ---- Step 5: 精确 API 失败，opensearch 再试 ----
        logger.warning(
            f"[OniWikiTool] API 精确查询失败 ({bwiki_result[:80]}), "
            f"尝试 opensearch 搜索"
        )
        search_results = await search_bwiki_page(keyword)
        if search_results:
            search_title, _ = search_results[0]
            logger.info(f"[OniWikiTool] opensearch 找到: '{search_title}'")
            bwiki_result = await parse_bwiki_page_by_api(search_title)
            if bwiki_result.startswith("【"):
                content_hash = hashlib.sha256(bwiki_result.encode()).hexdigest()
                self._set_cache_entry(search_title, bwiki_result, content_hash, skip_update=True)
                logger.info(
                    f"[OniWikiTool] opensearch 查询成功，内容长度 "
                    f"{len(bwiki_result)} 字符"
                )
                return bwiki_result

        # ---- Step 6: 全部失败，返回提示 ----
        return (
            f"未找到与「{keyword}」相关的 Wiki 信息。"
            f"可尝试使用 oni_rag_search 工具查询本地知识库。"
        )


# 在模块加载时注册缓存清理函数
register_cache_cleaner(OniWikiTool._clear_cache)
