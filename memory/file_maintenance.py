# memory/file_maintenance.py
"""
文件记忆后台维护循环（FileMaintenanceMixin）

作为 FileMemoryBackend 的混入类，提供三项定时后台任务：
  1. 摘要循环：定期对过期消息调用 LLM 生成摘要，合并到 FTS5 索引
  2. 备份循环：定期复制 SQLite 数据库到 backup/ 目录
  3. 日志清理：按保留周数清理过期的 JSONL 原始日志
"""

import asyncio
import json
import time
from datetime import datetime
from typing import TYPE_CHECKING, Any

import aiofiles

from memory.file_utils import guess_importance
from memory.summary_utils import generate_summary
from utils.infra.logger import logger


class FileMaintenanceMixin:
    if TYPE_CHECKING:
        _cfg: Any
        _db_path: Any
        _log_dir: Any
        _conn: Any
        def _get_cfg(self) -> Any: ...
        async def _get_conn(self) -> Any: ...
        async def _extract_entities_from_summary(self, summary_text: str, conversation_id: str) -> None: ...
        async def _load_all_records(self, conn=None) -> list: ...
        async def _update_personality_file(self, all_records: list, retention_days: int) -> None: ...
        async def _backup_database(self) -> None: ...
        async def _maintain_database(self, conn=None) -> None: ...
    async def _reconciliation_loop(self):
        """JSONL ↔ FTS5 数据一致性对账循环。

        定期扫描 JSONL 原始日志，检查是否存在已写入 JSONL 但未写入 FTS5 索引的记录，
        对缺失记录重新建索引。解决因 FTS5 写入失败导致的数据不一致问题。

        对账逻辑：
          1. 读取所有 JSONL 文件中的记录（按时间倒序，最多检查最近 N 条）
          2. 对每条记录，通过 doc_id 查询 FTS5 是否存在
          3. 若缺失则重新写入 FTS5
        """
        cfg = self._get_cfg()
        while True:
            try:
                interval = cfg.file_memory_reconciliation_interval
                if interval <= 0:
                    await asyncio.sleep(3600)  # 默认 1 小时检查一次
                    continue
                await asyncio.sleep(interval)

                reindexed = 0
                jsonl_files = sorted(self._log_dir.glob("*.jsonl"), reverse=True)
                max_scan = cfg.file_memory_reconciliation_max_scan or 500

                for jsonl_path in jsonl_files:
                    if reindexed >= max_scan:
                        break
                    try:
                        async with aiofiles.open(jsonl_path, "r", encoding="utf-8") as f:
                            lines = await f.readlines()
                    except Exception as e:
                        logger.warning(f"对账: 读取 {jsonl_path.name} 失败: {e}")
                        continue

                    for line in lines[-max_scan:]:
                        if reindexed >= max_scan:
                            break
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            record = json.loads(line)
                        except json.JSONDecodeError:
                            continue

                        conv_id = record.get("conversation_id", "")
                        ts = record.get("timestamp", 0)
                        role = record.get("role", "user")
                        doc_id = f"{conv_id}_{int(ts * 1000)}_{role}"

                        conn = await self._get_conn()
                        cursor = await conn.execute(
                            "SELECT 1 FROM memory_meta WHERE doc_id = ?",
                            (doc_id,),
                        )
                        exists = await cursor.fetchone()
                        if not exists:
                            content = record.get("content", "")
                            if not content:
                                continue
                            source_type = record.get("type", role)
                            await conn.execute(
                                "INSERT INTO memory_fts(conversation_id, role, content, timestamp, source_type) "
                                "VALUES (?, ?, ?, ?, ?)",
                                (conv_id, role, content, ts, source_type),
                            )
                            importance_val = guess_importance(content, role)
                            await conn.execute(
                                "INSERT OR IGNORE INTO memory_meta(doc_id, conversation_id, role, source_type, timestamp, user_id, user_name, importance) "
                                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                (doc_id, conv_id, role, source_type, ts,
                                 record.get("user_id", ""), record.get("user_name", ""), importance_val),
                            )
                            await conn.commit()
                            reindexed += 1

                if reindexed > 0:
                    logger.info(f"数据一致性对账完成: 重新索引了 {reindexed} 条缺失记录")
                else:
                    logger.debug("数据一致性对账完成: 无缺失记录")

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"数据一致性对账循环异常: {e}")
                await asyncio.sleep(300)  # 异常后 5 分钟重试

    async def _memory_summary_loop(self):
        cfg = self._get_cfg()
        while True:
            try:
                await asyncio.sleep(cfg.memory_summary_interval)
                conn = await self._get_conn()
                cutoff = time.time() - cfg.memory_summary_max_age
                cursor = await conn.execute(
                    "SELECT conversation_id, content FROM memory_fts WHERE timestamp < ? ORDER BY timestamp LIMIT ?",
                    (cutoff, cfg.memory_summary_batch_size),
                )
                rows = await cursor.fetchall()
                if rows:
                    batch_texts = [row[1] for row in rows]
                    summary = await generate_summary(batch_texts, cfg)
                    if summary:
                        conv_ids = list(set(row[0] for row in rows))
                        now = time.time()
                        for conv_id in conv_ids:
                            await conn.execute(
                                "INSERT INTO memory_fts(conversation_id, role, content, timestamp, source_type) "
                                "VALUES (?, 'assistant', ?, ?, 'summary')",
                                (conv_id, summary, now),
                            )
                        await conn.commit()

                        cursor = await conn.execute(
                            "SELECT COUNT(*) FROM memory_fts WHERE timestamp < ?",
                            (cutoff,),
                        )
                        remaining = (await cursor.fetchone())[0]
                        logger.info(
                            f"记忆摘要完成: 合并 {len(rows)} 条消息 → 1 条摘要, "
                            f"剩余 {remaining} 条待处理"
                        )

                        for conv_id in conv_ids:
                            await self._extract_entities_from_summary(summary, conv_id)

                all_records = await self._load_all_records(conn)
                retention_days = cfg.file_memory_personality_retention_days
                await self._update_personality_file(all_records, retention_days)

                if cfg.file_memory_sqlite_maintenance_enable:
                    await self._maintain_database(conn)

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"记忆摘要循环异常: {e}")
                await asyncio.sleep(60)

    async def _backup_loop(self):
        cfg = self._get_cfg()
        while True:
            try:
                await asyncio.sleep(cfg.file_memory_backup_interval)
                await self._backup_database()
                await self._cleanup_logs()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"记忆备份循环异常: {e}")
                await asyncio.sleep(60)

    async def _backup_database(self):
        import shutil
        cfg = self._get_cfg()
        backup_dir = self._db_path.parent / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = backup_dir / f"memory_index_{ts}.db"
        await asyncio.to_thread(shutil.copy2, self._db_path, backup_path)
        backups = sorted(backup_dir.glob("memory_index_*.db"))
        for old in backups[:-cfg.file_memory_backup_count]:
            old.unlink()
        logger.debug(f"数据库已备份: {backup_path.name} ({len(backups)} 个备份)")

    async def _maintain_database(self, conn=None):
        if conn is None:
            conn = await self._get_conn()
        try:
            await conn.execute("PRAGMA optimize")
            await conn.execute("PRAGMA auto_vacuum = INCREMENTAL")
            await conn.execute("PRAGMA incremental_vacuum(100)")
            logger.debug("SQLite 数据库维护完成")
        except Exception as e:
            logger.warning(f"SQLite 数据库维护失败: {e}")

    async def _cleanup_logs(self):
        cfg = self._get_cfg()
        retention = cfg.file_memory_log_retention_weeks
        if retention <= 0:
            return
        cutoff_ts = time.time() - retention * 7 * 86400
        for f in self._log_dir.glob("*.jsonl"):
            try:
                mtime = f.stat().st_mtime
                if mtime < cutoff_ts:
                    f.unlink()
                    logger.info(f"旧日志已清理: {f.name}")
            except Exception as e:
                logger.warning(f"清理日志失败 {f.name}: {e}")
