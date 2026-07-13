# memory/file_backend.py
"""
文件记忆后端（FileMemoryBackend）

基于 JSONL 原始日志 + SQLite FTS5 全文索引 + 实体关系图谱的长期记忆实现。
这是默认的记忆后端，无需外部 Docker 服务依赖。

数据分层：
  - JSONL 日志层（data/raw_logs/*.jsonl）：按 ISO 周分片，记录完整对话原文
  - FTS5 索引层（data/memory_index.db）：全文搜索 + 重要性/访问计数元数据
  - 实体层（memory_entities + memory_relations）：LLM 从摘要中提取的知识图谱
  - 人格文件层（data/personality/）：自动生成的 core_facts.md + user_facts.md

职责粒度：
  FileMemoryBackend 本身只处理核心 CRUD（add/search/delete/update），
  通过 FilePersonalityMixin 和 FileMaintenanceMixin 混入人格和后台维护逻辑。
"""

import os
import json
import re
import time
import math
import asyncio
import aiofiles
import aiosqlite
import sqlite3
from pathlib import Path
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional

from core.config_view import FileMemoryConfig
from memory.base import MemoryBackend
from memory.summary_utils import rewrite_query
from memory.file_utils import (
    expand_query, guess_importance, has_cjk,
    _CJK_RE,
)
from memory.file_personality import FilePersonalityMixin
from memory.file_maintenance import FileMaintenanceMixin
from memory.file_admin import FileAdminMixin
from utils.infra.logger import logger


class FileMemoryBackend(FileAdminMixin, FilePersonalityMixin, FileMaintenanceMixin, MemoryBackend):
    _config_cls = FileMemoryConfig
    _summary_task = None
    _backup_task = None
    _reconciliation_task = None

    # FileMemoryBackend 支持全部可选能力
    supports_personality = True
    supports_entity_extraction = True
    supports_export = True

    def __init__(self, log_dir: Optional[str] = None, db_path: Optional[str] = None, cfg: Any = None):
        super().__init__(cfg)
        _cfg = self._get_cfg()
        self._log_dir = Path(log_dir or _cfg.file_memory_log_dir or "data/raw_logs")
        self._db_path = Path(db_path or _cfg.file_memory_db_path or "data/memory_index.db")
        self._personality_dir = Path(_cfg.file_memory_personality_dir or "data/personality")
        self._conn: Optional[aiosqlite.Connection] = None
        self._recent_facts: Dict[str, List[str]] = {}
        self._init_db()
        self._load_recent_facts()

        if _cfg.enable_long_term_memory and _cfg.memory_summary_enable and FileMemoryBackend._summary_task is None:
            loop = asyncio.get_event_loop()
            FileMemoryBackend._summary_task = loop.create_task(self._memory_summary_loop())
            logger.info("文件记忆摘要任务已启动")

        if _cfg.enable_long_term_memory and _cfg.file_memory_auto_backup and FileMemoryBackend._backup_task is None:
            loop = asyncio.get_event_loop()
            FileMemoryBackend._backup_task = loop.create_task(self._backup_loop())
            logger.info("文件记忆备份任务已启动")

        if _cfg.enable_long_term_memory and FileMemoryBackend._reconciliation_task is None:
            loop = asyncio.get_event_loop()
            FileMemoryBackend._reconciliation_task = loop.create_task(self._reconciliation_loop())
            logger.info("文件记忆数据一致性对账任务已启动")

    def _init_db(self):
        """
        初始化 SQLite 数据库：创建 FTS5 全文索引 + 元数据表 + 实体关系图谱表。

        数据库架构说明：
          memory_fts（FTS5 虚拟表）：核心全文索引
            - conversation_id: 会话标识，用于按会话限定检索
            - role: user/assistant，区分消息角色
            - content: 消息原文，FTS5 对其建立全文索引
            - timestamp: 消息时间戳，用于时间范围过滤
            - source_type: message/summary/entity，区分数据来源
            - tokenize='unicode61': 支持 CJK 字符的 unicode 分词

          memory_meta（关联元数据表）：存储每个文档的辅助信息
            - doc_id: 唯一文档标识（格式为 {conversation_id}_{timestamp_ms}_{role}）
            - importance: 重要性评分，用于搜索结果排序的加权因子
            - access_count: 访问次数，用于排序加权的热度因子
            - 索引策略：按 conversation_id / source_type / timestamp 分别建索引

          memory_entities（实体表）：LLM 从摘要中提取的知识图谱实体
          memory_relations（关系表）：实体间的语义关系（subject → predicate → object）
            - 外键约束引用 memory_entities(id)
            - confidence: 提取置信度（0-1）
            - 索引策略：subject_id / predicate 分别建索引

        设计原则：
          - FTS5 + metadata 分离：全文搜索与排序权重解耦
          - 实体关系分离图谱数据与对话数据，避免索引膨胀
          - PRAGMA 调优：通过配置控制 cache_size 和 temp_store
        """
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        _cfg = self._get_cfg()
        sync_conn = sqlite3.connect(str(self._db_path))
        sync_conn.execute(f"PRAGMA cache_size = -{_cfg.sqlite_cache_size_kb}")
        sync_conn.execute(f"PRAGMA temp_store = {_cfg.sqlite_temp_store}")
        sync_conn.executescript("""
            CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(
                conversation_id, role, content, timestamp, source_type,
                tokenize='unicode61'
            );
            CREATE TABLE IF NOT EXISTS memory_meta (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                doc_id TEXT UNIQUE NOT NULL,
                conversation_id TEXT NOT NULL,
                role TEXT NOT NULL,
                source_type TEXT NOT NULL DEFAULT 'message',
                timestamp REAL NOT NULL,
                user_id TEXT DEFAULT '',
                user_name TEXT DEFAULT '',
                importance REAL DEFAULT 0,
                access_count INTEGER DEFAULT 0,
                created_at TEXT DEFAULT (datetime('now'))
            );
            CREATE INDEX IF NOT EXISTS idx_meta_conv ON memory_meta(conversation_id);
            CREATE INDEX IF NOT EXISTS idx_meta_type ON memory_meta(source_type);
            CREATE INDEX IF NOT EXISTS idx_meta_time ON memory_meta(timestamp);
            CREATE TABLE IF NOT EXISTS memory_entities (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                entity_type TEXT NOT NULL,
                aliases TEXT DEFAULT '[]',
                user_id TEXT DEFAULT '',
                conversation_id TEXT DEFAULT '',
                first_seen REAL,
                last_seen REAL,
                mention_count INTEGER DEFAULT 1,
                UNIQUE(name, entity_type, user_id)
            );
            CREATE INDEX IF NOT EXISTS idx_entities_type ON memory_entities(entity_type);
            CREATE INDEX IF NOT EXISTS idx_entities_name ON memory_entities(name);
            CREATE TABLE IF NOT EXISTS memory_relations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                subject_id INTEGER REFERENCES memory_entities(id),
                predicate TEXT NOT NULL,
                object_id INTEGER REFERENCES memory_entities(id),
                confidence REAL DEFAULT 1.0,
                timestamp REAL,
                conversation_id TEXT DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_relations_subj ON memory_relations(subject_id);
            CREATE INDEX IF NOT EXISTS idx_relations_pred ON memory_relations(predicate);
        """)
        sync_conn.commit()
        sync_conn.close()
        logger.info(f"文件记忆 FTS 数据库已就绪: {self._db_path}")

    def _load_recent_facts(self):
        facts_file = self._personality_dir / "recent_facts.json"
        if facts_file.exists():
            try:
                data = facts_file.read_text(encoding="utf-8")
                loaded = json.loads(data)
                if isinstance(loaded, dict):
                    self._recent_facts = loaded
                    logger.debug(f"已从 recent_facts.json 恢复 {sum(len(v) for v in loaded.values())} 条即时事实")
            except Exception as e:
                logger.debug(f"读取 recent_facts.json 失败: {e}")

    async def _get_conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            _cfg = self._get_cfg()
            self._conn = await aiosqlite.connect(str(self._db_path))
            await self._conn.execute(f"PRAGMA cache_size = -{_cfg.sqlite_cache_size_kb}")
            await self._conn.execute(f"PRAGMA temp_store = {_cfg.sqlite_temp_store}")
        return self._conn

    @staticmethod
    def _iso_week() -> str:
        now = datetime.now(timezone.utc)
        iso = now.isocalendar()
        return f"{iso[0]}-W{iso[1]:02d}"

    def _log_path(self, week_key: Optional[str] = None) -> Path:
        self._log_dir.mkdir(parents=True, exist_ok=True)
        return self._log_dir / f"{week_key or self._iso_week()}.jsonl"

    async def add(self, conversation_id: str, role: str, content: str, metadata: Optional[Dict[str, Any]] = None):
        """
        写入一条记忆记录（双写策略：JSONL 日志 + FTS5 索引）。

        写入流程（双写保证持久性）：
          1. JSONL 先写：追加到按 ISO 周分片的 raw_logs/*.jsonl 文件
             - 以 aiofiles 异步写入，不阻塞主事件循环
             - 作为原始数据持久层，即使 FTS5 索引损坏也可重建
          2. FTS5 后写：同时写入 memory_fts 全文索引和 memory_meta 元数据表
             - 重要性评分由 guess_importance() 根据角色和关键词自动计算
             - doc_id 格式为 {conversation_id}_{timestamp_ms}_{role}，用于去重

        设计原则：
          - JSONL 优先：即使 FTS5 写入失败，原始日志不丢失
          - 数据一致性：由 _reconciliation_loop 定期对账 JSONL ↔ FTS5
          - 空内容跳过：content 为空或全空白时直接返回

        Args:
            conversation_id: 会话唯一标识
            role: 消息角色（user / assistant / system）
            content: 消息文本内容
            metadata: 可选元数据，支持 user_id / user_name / type 字段
        """
        if not content or not content.strip():
            return
        meta = metadata or {}
        record = {
            "timestamp": time.time(),
            "role": role,
            "content": content,
            "conversation_id": conversation_id,
            "user_id": str(meta.get("user_id", "")),
            "user_name": meta.get("user_name", ""),
            "type": meta.get("type", role),
        }

        try:
            async with aiofiles.open(self._log_path(), "a", encoding="utf-8") as f:
                await f.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception as e:
            logger.error(f"写入记忆日志失败: {e}")

        try:
            conn = await self._get_conn()
            importance_val = guess_importance(content, role)
            await conn.execute(
                "INSERT INTO memory_fts(conversation_id, role, content, timestamp, source_type) "
                "VALUES (?, ?, ?, ?, ?)",
                (conversation_id, role, content, record["timestamp"], record["type"]),
            )
            doc_id = f"{conversation_id}_{int(record['timestamp'] * 1000)}_{role}"
            await conn.execute(
                "INSERT OR IGNORE INTO memory_meta(doc_id, conversation_id, role, source_type, timestamp, user_id, user_name, importance) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (doc_id, conversation_id, role, record["type"], record["timestamp"],
                 record["user_id"], record["user_name"], importance_val),
            )
            await conn.commit()
        except Exception as e:
            logger.error(f"写入 FTS 索引失败: {e}")

    async def search(self, conversation_id: str, query: str, top_k: int = 5, source_type: Optional[str] = None, sort_mode: str = "balanced") -> List[str]:
        """
        全文搜索记忆（三层递进搜索策略）。

        搜索流程（三层回退）：
          1. FTS5 精确搜索：对查询词做 escape + 引号包裹后执行 MATCH 搜索
             - 支持 enhanced_search 模式下的查询词扩展（同义词/相关词）
             - 排除最近 N 秒内的记录（memory_search_recent_exclude_seconds）
             - 排序依据：FTS5 rank（BM25 变体）+ 自定义加权排序
          2. LIKE 模糊搜索（enhanced_search 回退）：
             - FTS5 无结果时，使用 LIKE '%term%' 做子串匹配
             - 适用于 CJK 关键词被 FTS5 unicode61 分词不合理的情况
          3. 时间倒序兜底：前两层均无结果时，按 timestamp DESC 返回最近记录

        排序算法（组合加权评分）：
          final_score = time_weight * exp(-0.1 * age_days)
                      + importance_weight * importance
                      + access_weight * log(1 + access_count)
                      + role_bonus（assistant 角色额外加分）
                      + cjk_relevance_boost（enhanced_search 模式下的语义相关性加分）

        关联外部函数：
          - expand_query(): query 扩展（同义词/相关词追加）
          - guess_importance(): 基于关键词和角色的重要性评分
          - cjk_relevance_boost(): CJK 查询与内容的相关性加分计算

        Args:
            conversation_id: 会话标识，"*" 表示跨会话全局搜索
            query: 搜索关键词（支持自然语言，不需要特殊语法）
            top_k: 返回的最大结果数
            source_type: 可选，过滤指定来源类型（message / summary / entity）

        Returns:
            搜索到的记忆文本列表，按综合评分降序排列
        """
        _t0 = time.perf_counter()
        if not query or not query.strip():
            return []
        try:
            cfg = self._get_cfg()
            conn = await self._get_conn()
            now = time.time()
            exclude_before = now - cfg.memory_search_recent_exclude_seconds

            is_global = conversation_id == "*"
            conv_filter = "1=1" if is_global else "mf.conversation_id = ?"
            conv_params = [] if is_global else [conversation_id]

            if source_type:
                type_filter = "AND mf.source_type = ?"
                conv_params.append(source_type)
            else:
                type_filter = ""

            raw_tokens = query.strip().split()
            if not raw_tokens:
                return []

            expanded_query = expand_query(query.strip(), cfg.file_memory_enhanced_search)
            tokens = expanded_query.split()
            escaped_tokens = []
            for t in tokens:
                sanitized = t.replace('"', ' ')
                for ch in '[]()*^$~{}:&|!?':
                    sanitized = sanitized.replace(ch, ' ')
                sanitized = sanitized.strip()
                if sanitized:
                    escaped_tokens.append(f'"{sanitized}"')
            if not escaped_tokens:
                return []
            cleaned_query = " OR ".join(escaped_tokens)

            cursor = await conn.execute(
                f"SELECT mf.content, mf.timestamp, mf.role, "
                f"COALESCE(mm.access_count, 0), COALESCE(mm.importance, 0) "
                f"FROM memory_fts mf "
                f"LEFT JOIN memory_meta mm ON mm.doc_id = (mf.conversation_id || '_' || CAST(CAST(mf.timestamp * 1000 AS INTEGER) AS TEXT) || '_' || mf.role) "
                f"WHERE mf.content MATCH ? AND {conv_filter} {type_filter} AND mf.timestamp < ? "
                f"ORDER BY rank "
                f"LIMIT ?",
                tuple([cleaned_query] + conv_params + [exclude_before, top_k * 2]),
            )
            rows = await cursor.fetchall()

            if not rows and cfg.file_memory_enhanced_search:
                like_terms = [t.strip('"') for t in raw_tokens if len(t.strip('"')) >= 2]
                if like_terms:
                    like_conditions = " OR ".join(f"mf.content LIKE '%{t}%'" for t in like_terms)
                    cursor = await conn.execute(
                        f"SELECT mf.content, mf.timestamp, mf.role, "
                        f"COALESCE(mm.access_count, 0), COALESCE(mm.importance, 0) "
                        f"FROM memory_fts mf "
                        f"LEFT JOIN memory_meta mm ON mm.doc_id = (mf.conversation_id || '_' || CAST(CAST(mf.timestamp * 1000 AS INTEGER) AS TEXT) || '_' || mf.role) "
                        f"WHERE ({like_conditions}) AND {conv_filter} {type_filter} AND mf.timestamp < ? "
                        f"ORDER BY mf.timestamp DESC "
                        f"LIMIT ?",
                        tuple(conv_params + [exclude_before, top_k]),
                    )
                    rows = await cursor.fetchall()

            if not rows:
                cursor = await conn.execute(
                    f"SELECT mf.content, mf.timestamp, mf.role, "
                    f"COALESCE(mm.access_count, 0), COALESCE(mm.importance, 0) "
                    f"FROM memory_fts mf "
                    f"LEFT JOIN memory_meta mm ON mm.doc_id = (mf.conversation_id || '_' || CAST(CAST(mf.timestamp * 1000 AS INTEGER) AS TEXT) || '_' || mf.role) "
                    f"WHERE {conv_filter} {type_filter} AND mf.timestamp < ? "
                    f"ORDER BY mf.timestamp DESC "
                    f"LIMIT ?",
                    tuple(conv_params + [exclude_before, top_k]),
                )
                rows = await cursor.fetchall()

            from memory.file_utils import cjk_relevance_boost

            # sort_mode == "relevance": 按 FTS5 rank 原始顺序返回，不外加加权
            if sort_mode == "relevance":
                rows_list = list(rows)
                result = [content for content, *_ in rows_list[:top_k]]
                _elapsed = (time.perf_counter() - _t0) * 1000
                logger.debug(f"[Memory] FTS5 搜索 | sort_mode=relevance | query={query[:30]} | 结果={len(result)} | 耗时={_elapsed:.1f}ms")
                return result

            combined = []
            for content, ts, role, access_count, importance_val in rows:
                age_days = (now - (ts or now)) / 86400
                time_score = math.exp(-0.1 * age_days)
                role_bonus = cfg.memory_rank_role_bonus if role == "assistant" else 0.0

                if cfg.file_memory_enhanced_search and ts:
                    boosted = cjk_relevance_boost(query, content)
                else:
                    boosted = 0.0

                time_weight = cfg.memory_rank_weight_time
                importance_weight = cfg.memory_rank_weight_importance
                if sort_mode == "time":
                    time_weight *= 2
                elif sort_mode == "importance":
                    importance_weight *= 2

                final_score = (
                    time_weight * time_score +
                    importance_weight * (importance_val or 0) +
                    cfg.memory_rank_weight_access * math.log1p(access_count or 0) +
                    role_bonus + boosted
                )
                combined.append((final_score, content))

            combined.sort(key=lambda x: x[0], reverse=True)
            result = [doc for score, doc in combined[:top_k]]
            _elapsed = (time.perf_counter() - _t0) * 1000
            logger.debug(f"[Memory] FTS5 搜索 | sort_mode={sort_mode} | query={query[:30]} | 结果={len(result)} | 耗时={_elapsed:.1f}ms")
            return result

        except Exception as e:
            logger.error(f"FTS 检索失败: {e}")
            return []

    async def search_adaptive(self, conversation_id: str, query: str, effort: str = "low") -> List[str]:
        """
        自适应 RAG 检索 — 根据 effort 级别动态调整检索策略。

        三种 effort 级别的检索配置：

        | 级别    | top_k | 查询改写 | 多路召回 | 适用场景 |
        |---------|-------|---------|---------|---------|
        | low     | effort_low_memory_top_k | 否 | 否 | 日常问候、简单问答 |
        | medium  | effort_medium_memory_top_k | 可选 | 否 | 知识性问题、需要回忆 |
        | high    | effort_high_memory_top_k   | 开启 | 启用多路 | 复杂推理、多轮分析 |

        Args:
            conversation_id: 会话标识
            query: 用户查询文本
            effort: effort 级别（"low" | "medium" | "high"）

        Returns:
            检索到的记忆文本列表（已去重）
        """
        cfg = self._get_cfg()
        if not cfg.enable_long_term_memory:
            return []

        if effort == "low":
            top_k = cfg.effort_low_memory_top_k
            use_multi = False
            use_query_rewrite = False
        elif effort == "medium":
            top_k = cfg.effort_medium_memory_top_k
            use_multi = False
            use_query_rewrite = cfg.file_memory_query_rewrite_enable
        else:
            top_k = cfg.effort_high_memory_top_k
            use_multi = cfg.rag_enable_multi_recall
            use_query_rewrite = cfg.file_memory_query_rewrite_enable

        fetch_top_k = cfg.file_memory_fts_fetch_candidates if effort == "high" else top_k
        documents = []

        if use_query_rewrite:
            queries = await rewrite_query(query, cfg)
            all_docs = set()
            for q in queries:
                docs = await self.search(conversation_id, q, fetch_top_k)
                all_docs.update(docs)
            documents = list(all_docs)
        elif use_multi:
            all_docs = set()
            sort_modes = ["time", "importance", "relevance"]
            for sort_mode in sort_modes:
                docs = await self.search(conversation_id, query, fetch_top_k, sort_mode=sort_mode)
                all_docs.update(docs)
            documents = list(all_docs)
        else:
            documents = await self.search(conversation_id, query, fetch_top_k)

        return documents

    async def count(self) -> int:
        try:
            conn = await self._get_conn()
            cursor = await conn.execute("SELECT COUNT(*) FROM memory_fts")
            row = await cursor.fetchone()
            return row[0] if row else 0
        except Exception as e:
            logger.error(f"获取记忆总数失败: {e}")
            return 0

    async def health_check(self) -> bool:
        try:
            conn = await self._get_conn()
            cursor = await conn.execute("SELECT 1")
            await cursor.fetchone()
            return True
        except Exception:
            return False

    async def get_stats(self) -> dict:
        cfg = self._get_cfg()
        total_indexed = 0
        db_size_mb = 0.0
        entity_count = 0
        relation_count = 0
        try:
            conn = await self._get_conn()
            cursor = await conn.execute("SELECT COUNT(*) FROM memory_fts")
            row = await cursor.fetchone()
            total_indexed = row[0] if row else 0
            cursor = await conn.execute("SELECT COUNT(*) FROM memory_entities")
            row = await cursor.fetchone()
            entity_count = row[0] if row else 0
            cursor = await conn.execute("SELECT COUNT(*) FROM memory_relations")
            row = await cursor.fetchone()
            relation_count = row[0] if row else 0
            db_size_mb = round(self._db_path.stat().st_size / (1024 * 1024), 2)
        except Exception:
            pass
        return {
            "backend": "file",
            "total_indexed": total_indexed,
            "fts5_db_size_mb": db_size_mb,
            "entity_count": entity_count,
            "relation_count": relation_count,
            "recent_facts_buffered": sum(len(v) for v in self._recent_facts.values()),
            "narrative_summary_enabled": cfg.memory_narrative_summary_enable,
            "entity_extraction_enabled": cfg.memory_entity_extraction_enable,
            "enhanced_search_enabled": cfg.file_memory_enhanced_search,
            "rerank_enabled": cfg.rag_enable_rerank,
            "query_rewrite_enabled": cfg.file_memory_query_rewrite_enable,
            "auto_backup_enabled": cfg.file_memory_auto_backup,
        }

    async def close(self):
        if FileMemoryBackend._summary_task and not FileMemoryBackend._summary_task.done():
            FileMemoryBackend._summary_task.cancel()
            try:
                await FileMemoryBackend._summary_task
            except asyncio.CancelledError:
                pass
            FileMemoryBackend._summary_task = None
            logger.info("文件记忆摘要任务已停止")

        if FileMemoryBackend._backup_task and not FileMemoryBackend._backup_task.done():
            FileMemoryBackend._backup_task.cancel()
            try:
                await FileMemoryBackend._backup_task
            except asyncio.CancelledError:
                pass
            FileMemoryBackend._backup_task = None
            logger.info("文件记忆备份任务已停止")

        if FileMemoryBackend._reconciliation_task and not FileMemoryBackend._reconciliation_task.done():
            FileMemoryBackend._reconciliation_task.cancel()
            try:
                await FileMemoryBackend._reconciliation_task
            except asyncio.CancelledError:
                pass
            FileMemoryBackend._reconciliation_task = None
            logger.info("文件记忆数据一致性对账任务已停止")

        if self._conn:
            try:
                await self._conn.close()
            except Exception:
                pass
            self._conn = None
        await self._persist_recent_facts()
        logger.info("FileMemoryBackend 已关闭")

    async def _append_user_fact(self, user_id: str, user_name: str, content: str) -> None:
        if not user_id or not content:
            return
        from memory.file_utils import extract_facts
        facts = extract_facts(content)
        if not facts:
            return
        if user_id not in self._recent_facts:
            self._recent_facts[user_id] = []
        for fact in facts:
            if fact not in self._recent_facts[user_id]:
                self._recent_facts[user_id].append(fact)
        max_buffer = self._get_cfg().effort_high_memory_top_k * 2
        if len(self._recent_facts[user_id]) > max_buffer:
            self._recent_facts[user_id] = self._recent_facts[user_id][-max_buffer:]
        asyncio.create_task(self._persist_recent_facts())

    async def _persist_recent_facts(self):
        if not self._recent_facts:
            return
        self._personality_dir.mkdir(parents=True, exist_ok=True)
        tmp = self._personality_dir / "recent_facts.json.tmp"
        try:
            tmp.write_text(json.dumps(self._recent_facts, ensure_ascii=False), encoding="utf-8")
            os.replace(str(tmp), str(self._personality_dir / "recent_facts.json"))
        except Exception as e:
            logger.debug(f"持久化 recent_facts 失败: {e}")

    async def get_personality_text(self, user_id: str = "") -> str:
        parts = []
        core_file = self._personality_dir / "core_facts.md"
        if core_file.exists():
            parts.append(core_file.read_text(encoding="utf-8").strip())

        if user_id:
            user_file = self._personality_dir / "user_facts.md"
            if user_file.exists():
                content = user_file.read_text(encoding="utf-8")
                marker = f"## 用户 {user_id}"
                idx = content.find(marker)
                if idx != -1:
                    next_section = content.find("\n## ", idx + len(marker))
                    section = content[idx:next_section] if next_section != -1 else content[idx:]
                    parts.append(section.strip())

            recent = self._recent_facts.get(user_id, [])
            if recent:
                recent_block = "## 近期发现\n\n" + "\n".join(f"- {f}" for f in recent)
                parts.append(recent_block)

        return "\n\n---\n\n".join(parts) if parts else ""

    async def _load_all_records(self, conn: Optional[aiosqlite.Connection] = None) -> List[dict]:
        if conn is None:
            conn = await self._get_conn()
        cursor = await conn.execute(
            "SELECT mf.conversation_id, mf.role, mf.content, mf.timestamp, mf.source_type, "
            "COALESCE(mm.user_id, '') as user_id "
            "FROM memory_fts mf "
            "LEFT JOIN memory_meta mm ON "
            "  mm.doc_id = (mf.conversation_id || '_' || CAST(CAST(mf.timestamp * 1000 AS INTEGER) AS TEXT) || '_' || mf.role) "
            "ORDER BY mf.timestamp"
        )
        rows = await cursor.fetchall()
        return [
            {"conversation_id": r[0], "role": r[1], "content": r[2],
             "timestamp": r[3], "type": r[4], "user_id": r[5]}
            for r in rows
        ]

    # export_all 已迁移到 FileAdminMixin

