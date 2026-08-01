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

import asyncio
import json
import math
import os
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiofiles
import aiosqlite

from core.config_view import FileMemoryConfig
from memory.base import MemoryBackend
from memory.file_admin import FileAdminMixin
from memory.file_maintenance import FileMaintenanceMixin
from memory.file_personality import FilePersonalityMixin
from memory.file_utils import (
    expand_query,
    guess_importance,
)
from memory.summary_utils import rewrite_query
from utils.infra.logger import logger


def _log_task_exception(task: asyncio.Task) -> None:
    """Fire-and-forget 任务的异常日志回调，防止 Task exception was never retrieved。"""
    try:
        exc = task.exception()
        if exc:
            logger.debug(f"后台任务异常: {exc}")
    except asyncio.CancelledError:
        pass


class FileMemoryBackend(FileAdminMixin, FilePersonalityMixin, FileMaintenanceMixin, MemoryBackend):
    _config_cls = FileMemoryConfig
    # fire-and-forget 短期任务追踪，防止 GC 回收（done 时自动清理）
    _bg_tasks: set[asyncio.Task] = set()

    # FileMemoryBackend 支持全部可选能力
    supports_personality = True
    supports_entity_extraction = True
    supports_export = True

    def __init__(self, log_dir: str | None = None, db_path: str | None = None, cfg: Any = None):
        super().__init__(cfg)
        _cfg = self._get_cfg()
        self._log_dir = Path(log_dir or _cfg.file_memory_log_dir or "data/raw_logs")
        self._db_path = Path(db_path or _cfg.file_memory_db_path or "data/memory_index.db")
        self._personality_dir = Path(_cfg.file_memory_personality_dir or "data/personality")
        self._conn: aiosqlite.Connection | None = None
        self._conn_lock = asyncio.Lock()
        self._docid_lock = asyncio.Lock()
        self._doc_seq = 0
        self._recent_facts: dict[str, list[str]] = {}
        self._facts_lock = asyncio.Lock()
        self._init_db()
        self._load_recent_facts()

        # 后台循环任务实例属性（非类变量）：
        # - __init__ 在同步初始化阶段被调用，无运行中事件循环，不能在此创建任务（
        #   asyncio.get_event_loop() 会把任务绑定到永不运行的循环上）
        # - 用类变量做"已启动"标记时，热重载后新实例误判已启动不重建任务，
        #   旧实例 close() 后任务永久丢失
        # 统一由 _ensure_background_loops() 在首次 async 操作时惰性启动
        self._summary_task: asyncio.Task | None = None
        self._backup_task: asyncio.Task | None = None
        self._reconciliation_task: asyncio.Task | None = None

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
        with sqlite3.connect(str(self._db_path)) as sync_conn:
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

    def _ensure_background_loops(self) -> None:
        """在运行中的事件循环上惰性启动后台循环任务（幂等）。

        原实现的问题：
          1. __init__ 阶段用 asyncio.get_event_loop() 创建任务——服务初始化处于
             同步阶段，任务被绑定到永不运行的循环上，三个循环全部静默失效
          2. 用类变量做"已启动"标记——热重载后新实例不重建、旧实例 close 后
             任务永久丢失
        现改为实例属性 + 首次 async 操作（_get_conn）时用 get_running_loop() 创建。
        """
        cfg = self._get_cfg()
        if not cfg.enable_long_term_memory:
            return
        loop = asyncio.get_running_loop()
        if cfg.memory_summary_enable and self._summary_task is None:
            self._summary_task = loop.create_task(self._memory_summary_loop())
            logger.info("文件记忆摘要任务已启动")
        if cfg.file_memory_auto_backup and self._backup_task is None:
            self._backup_task = loop.create_task(self._backup_loop())
            logger.info("文件记忆备份任务已启动")
        if self._reconciliation_task is None:
            self._reconciliation_task = loop.create_task(self._reconciliation_loop())
            logger.info("文件记忆数据一致性对账任务已启动")

    async def _get_conn(self) -> aiosqlite.Connection:
        self._ensure_background_loops()
        if self._conn is None:
            # 双检锁：并发首连时仅创建一个连接，避免 check-then-act 竞态导致连接泄漏
            async with self._conn_lock:
                if self._conn is None:
                    _cfg = self._get_cfg()
                    # isolation_level=None → 自动提交模式：
                    #   sqlite3 默认隔离级别下，第一条写语句开启隐式事务，直到显式 commit/rollback。
                    #   add() / 摘要循环 / 对账循环共享同一连接，若某一协程的 rollback() 恰好在
                    #   另一协程的 execute 与 commit 之间执行，会把对方未提交的写入一并回滚，
                    #   造成"已写 JSONL 但 FTS 丢失且调用方无感知"的静默数据丢失。
                    #   自动提交使每条语句独立提交，消除了跨协程事务边界交叉。
                    self._conn = await aiosqlite.connect(str(self._db_path), isolation_level=None)
                    await self._conn.execute(f"PRAGMA cache_size = -{_cfg.sqlite_cache_size_kb}")
                    await self._conn.execute(f"PRAGMA temp_store = {_cfg.sqlite_temp_store}")
        return self._conn

    @staticmethod
    def _iso_week() -> str:
        now = datetime.now(timezone.utc)
        iso = now.isocalendar()
        return f"{iso[0]}-W{iso[1]:02d}"

    def _log_path(self, week_key: str | None = None) -> Path:
        self._log_dir.mkdir(parents=True, exist_ok=True)
        return self._log_dir / f"{week_key or self._iso_week()}.jsonl"

    async def _remove_from_jsonl_many(self, records: list[tuple[str, float, str]]) -> None:
        """从 JSONL 原始日志移除指定记录，防止对账循环复活已删除/已摘要的消息。

        摘要循环与 WebUI 删除只清理 FTS/meta 索引，JSONL 作为事实源仍保留原行，
        对账循环会把这些记录当作"缺失"重新写回索引，导致：
        - WebUI 删除的记忆被原样复活（删除静默失效）
        - 摘要→删除→对账重建→再摘要的无限循环（重复消耗 LLM）

        此处按 (conversation_id, timestamp, role) 匹配并原子重写 JSONL，
        与 add() 的追加写入共用 _docid_lock 互斥，避免并发读写竞态。

        Args:
            records: [(conversation_id, timestamp, role), ...] 待移除的记录
        """
        if not records:
            return
        targets = {
            (conv_id, int(ts * 1000), role)
            for conv_id, ts, role in records
        }
        async with self._docid_lock:
            for path in sorted(self._log_dir.glob("*.jsonl")):
                try:
                    async with aiofiles.open(path, encoding="utf-8") as f:
                        lines = await f.readlines()
                except Exception as e:
                    logger.warning(f"移除 JSONL 记录: 读取 {path.name} 失败: {e}")
                    continue
                kept: list[str] = []
                removed = 0
                for line in lines:
                    stripped = line.strip()
                    if not stripped:
                        continue
                    try:
                        rec = json.loads(stripped)
                    except json.JSONDecodeError:
                        kept.append(line)
                        continue
                    key = (
                        rec.get("conversation_id", ""),
                        int(float(rec.get("timestamp", 0)) * 1000),
                        rec.get("role", ""),
                    )
                    if key in targets:
                        removed += 1
                        continue
                    kept.append(line)
                if removed == 0:
                    continue
                # 原子写回：临时文件 + os.replace，避免写入中途损坏日志
                tmp = path.with_name(path.name + ".tmp")
                try:
                    async with aiofiles.open(tmp, "w", encoding="utf-8") as f:
                        await f.write("".join(kept))
                    os.replace(tmp, path)
                    logger.info(f"从 JSONL 移除 {removed} 条已删除记录（{path.name}）")
                except Exception as e:
                    logger.warning(f"移除 JSONL 记录: 重写 {path.name} 失败: {e}")
                    try:
                        tmp.unlink(missing_ok=True)
                    except Exception:
                        pass

    async def add(self, conversation_id: str, role: str, content: str, metadata: dict[str, Any] | None = None):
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
            conn = await self._get_conn()
        except Exception as e:
            logger.error(f"获取记忆数据库连接失败: {e}")
            conn = None

        if conn is None:
            # 数据库不可用时仅保留原始日志（与旧行为一致）
            try:
                async with aiofiles.open(self._log_path(), "a", encoding="utf-8") as f:
                    await f.write(json.dumps(record, ensure_ascii=False) + "\n")
            except Exception as e:
                logger.error(f"写入记忆日志失败: {e}")
            return

        async with self._docid_lock:
            # 毫秒级 doc_id 冲突规避：同一毫秒内多次写入时用进程内单调序号
            # 微调时间戳，保证 memory_meta.doc_id 唯一，避免 INSERT OR IGNORE
            # 静默丢弃元数据。采用计数而非数据库探测：O(1)、无额外查询、
            # 不会在 mock/异常环境下陷入死循环。JSONL / FTS / meta 三方
            # 使用同一时间戳，保持对账一致性。
            self._doc_seq += 1
            offset = (self._doc_seq - 1) % 1000
            if offset:
                base_ms = int(record["timestamp"] * 1000)
                record["timestamp"] = (base_ms + offset) / 1000.0

            try:
                async with aiofiles.open(self._log_path(), "a", encoding="utf-8") as f:
                    await f.write(json.dumps(record, ensure_ascii=False) + "\n")
            except Exception as e:
                logger.error(f"写入记忆日志失败: {e}")

            try:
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

    async def search(self, conversation_id: str, query: str, top_k: int = 5, source_type: str | None = None, sort_mode: str = "balanced") -> list[str]:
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
                sanitized = t.replace('"', " ")
                for ch in "[]()*^$~{}:&|!?":
                    sanitized = sanitized.replace(ch, " ")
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
                    # 每个 LIKE 单独声明 ESCAPE，确保转义对全部条件生效
                    like_placeholders = " OR ".join(
                        "mf.content LIKE ? ESCAPE '\\'" for _ in like_terms
                    )
                    # 转义 LIKE 通配符：用户查询含 % 或 _（如 "100% 完成"）时
                    # 会被当作 SQL 通配符，导致搜索结果严重扩大/失真。
                    # 转义后必须显式声明 ESCAPE 子句，否则 '\' 按字面字符处理。
                    # 注意：转义计算放在 f-string 之外，f-string 表达式内不允许
                    # 出现反斜杠转义（Python 3.10/3.11 语法限制，3.12+ PEP701 才放开），
                    # 否则在声明支持的 Python 3.10/3.11 环境下直接 SyntaxError。
                    like_params = []
                    for t in like_terms:
                        escaped = t.replace("%", "\\%").replace("_", "\\_")
                        like_params.append(f"%{escaped}%")
                    cursor = await conn.execute(
                        f"SELECT mf.content, mf.timestamp, mf.role, "
                        f"COALESCE(mm.access_count, 0), COALESCE(mm.importance, 0) "
                        f"FROM memory_fts mf "
                        f"LEFT JOIN memory_meta mm ON mm.doc_id = (mf.conversation_id || '_' || CAST(CAST(mf.timestamp * 1000 AS INTEGER) AS TEXT) || '_' || mf.role) "
                        f"WHERE ({like_placeholders}) AND {conv_filter} {type_filter} AND mf.timestamp < ? "
                        f"ORDER BY mf.timestamp DESC "
                        f"LIMIT ?",
                        tuple(like_params + conv_params + [exclude_before, top_k]),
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

    async def search_adaptive(self, conversation_id: str, query: str, effort: str = "low") -> list[str]:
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

    async def _stop_loop_task(self, task: asyncio.Task | None, name: str) -> None:
        """取消并等待单个后台循环任务；跨事件循环时仅清引用。"""
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except RuntimeError:
                # 任务绑定在已被关闭/更换的事件循环上（热重载/跨循环 shutdown），
                # 无法 await，仅释放引用（任务所在循环已强制终止）
                pass
            logger.info(f"{name} 已停止")

    async def close(self):
        await self._stop_loop_task(self._summary_task, "文件记忆摘要任务")
        self._summary_task = None
        await self._stop_loop_task(self._backup_task, "文件记忆备份任务")
        self._backup_task = None
        await self._stop_loop_task(self._reconciliation_task, "文件记忆数据一致性对账任务")
        self._reconciliation_task = None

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
        async with self._facts_lock:
            if user_id not in self._recent_facts:
                self._recent_facts[user_id] = []
            for fact in facts:
                if fact not in self._recent_facts[user_id]:
                    self._recent_facts[user_id].append(fact)
            max_buffer = self._get_cfg().effort_high_memory_top_k * 2
            if len(self._recent_facts[user_id]) > max_buffer:
                self._recent_facts[user_id] = self._recent_facts[user_id][-max_buffer:]
        task = asyncio.create_task(self._persist_recent_facts())
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)
        task.add_done_callback(_log_task_exception)

    async def _persist_recent_facts(self):
        async with self._facts_lock:
            if not self._recent_facts:
                return
            snapshot = dict(self._recent_facts)
        self._personality_dir.mkdir(parents=True, exist_ok=True)
        tmp = self._personality_dir / "recent_facts.json.tmp"

        def _write():
            tmp.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
            os.replace(str(tmp), str(self._personality_dir / "recent_facts.json"))

        try:
            # 同步磁盘 IO 放入线程池，避免阻塞事件循环（异步协程内同步写盘）
            await asyncio.to_thread(_write)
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

            recent = list(self._recent_facts.get(user_id, []))
            if recent:
                recent_block = "## 近期发现\n\n" + "\n".join(f"- {f}" for f in recent)
                parts.append(recent_block)

        return "\n\n---\n\n".join(parts) if parts else ""

    async def _load_all_records(self, conn: aiosqlite.Connection | None = None) -> list[dict]:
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

