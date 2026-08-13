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

from memory.base import make_doc_id
from memory.file_utils import FTS_INSERT_SQL, META_INSERT_SQL, guess_importance
from memory.summary_utils import generate_summary
from utils.infra.logger import logger


class FileMaintenanceMixin:
    """文件记忆后台维护循环混入（摘要/备份/日志清理/数据对账）。"""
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
        async def _remove_from_jsonl_many(self, records: list[tuple[str, float, str]]) -> None: ...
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
                        async with aiofiles.open(jsonl_path, encoding="utf-8") as f:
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
                        try:
                            doc_id = make_doc_id(conv_id, ts, role)
                        except (TypeError, ValueError):
                            # 脏数据（如 timestamp 为非数字）：跳过该行继续对账，
                            # 避免单条坏数据抛异常中断整个循环（外层会 sleep 300s 重试）
                            logger.warning(f"对账: 跳过损坏记录行（doc_id 构造失败）: {jsonl_path.name}")
                            continue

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
                            # 同时检查 FTS5 是否已存在（meta 缺失但 FTS 已写入的场景），
                            # 避免对账时向 FTS 重复插入相同记录。
                            cursor = await conn.execute(
                                "SELECT 1 FROM memory_fts WHERE conversation_id = ? "
                                "AND abs(timestamp - ?) < 0.001 AND role = ? LIMIT 1",
                                (conv_id, ts, role),
                            )
                            fts_exists = await cursor.fetchone()
                            if not fts_exists:
                                await conn.execute(
                                    FTS_INSERT_SQL,
                                    (conv_id, role, content, ts, source_type),
                                )
                            importance_val = guess_importance(content, role)
                            await conn.execute(
                                META_INSERT_SQL,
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
        """摘要循环：定期摘要过期消息并删除原文，随后更新人格文件与数据库维护。"""
        cfg = self._get_cfg()
        base_interval = cfg.memory_summary_interval
        next_interval = base_interval
        # 跨周期累计：连续摘要失败次数（LLM 超时/失败返回空摘要），作为指数退避依据
        consecutive_failures = 0
        while True:
            try:
                await asyncio.sleep(next_interval)
                conn = await self._get_conn()
                cutoff = time.time() - cfg.memory_summary_max_age
                # 选取时记录 rowid/role/timestamp，摘要成功后据此精确删除原始消息；
                # 排除 source_type='summary' 的行，避免旧摘要被再次摘要（摘要的摘要雪球）
                cursor = await conn.execute(
                    "SELECT rowid, conversation_id, role, content, timestamp FROM memory_fts "
                    "WHERE timestamp < ? AND source_type != 'summary' "
                    "ORDER BY timestamp LIMIT ?",
                    (cutoff, cfg.memory_summary_batch_size),
                )
                rows = await cursor.fetchall()
                early_exit = False
                if rows:
                    # 按会话分组：每个会话的旧消息单独生成摘要，避免跨会话数据串扰
                    groups: dict[str, list] = {}
                    for row in rows:
                        groups.setdefault(row[1], []).append(row)

                    summarized_msgs = 0
                    summarized_convs = 0
                    for conv_id, conv_rows in groups.items():
                        try:
                            batch_texts = [row[3] for row in conv_rows]
                            summary = await generate_summary(batch_texts, cfg)
                            if not summary:
                                # LLM 失败/超时返回空摘要：计入连续失败，
                                # 达到阈值后本周期提前结束并指数退避，
                                # 避免逐会话空等 LLM 超时导致循环长时间卡死
                                consecutive_failures += 1
                                if consecutive_failures >= 3:
                                    logger.error(
                                        f"记忆摘要: 连续 {consecutive_failures} 个会话摘要失败，"
                                        f"疑似 LLM 不可用，本周期提前结束并延长下次间隔"
                                    )
                                    early_exit = True
                                    break
                                continue
                            consecutive_failures = 0
                            now = time.time()
                            await conn.execute(
                                FTS_INSERT_SQL,
                                (conv_id, "assistant", summary, now, "summary"),
                            )
                            # 删除本批次已摘要的原始消息（FTS 按 rowid、meta 按 doc_id），
                            # 防止同一批消息被重复摘要导致数据库无界膨胀、旧摘要被再次摘要
                            rowids = [row[0] for row in conv_rows]
                            rowid_placeholders = ",".join("?" for _ in rowids)
                            # 防御性限定 source_type != 'summary'：仅删除原始消息行
                            await conn.execute(
                                f"DELETE FROM memory_fts WHERE rowid IN ({rowid_placeholders}) "
                                "AND source_type != 'summary'",
                                rowids,
                            )
                            doc_ids = [
                                make_doc_id(conv_id, row[4], row[2])
                                for row in conv_rows
                            ]
                            doc_id_placeholders = ",".join("?" for _ in doc_ids)
                            await conn.execute(
                                f"DELETE FROM memory_meta WHERE doc_id IN ({doc_id_placeholders})",
                                doc_ids,
                            )
                            await conn.commit()
                            summarized_msgs += len(conv_rows)
                            summarized_convs += 1

                            # 同步从 JSONL 移除本批次原始消息：否则对账循环
                            # 会把已摘要的记录重新写回索引（摘要→删除→重建→
                            # 再摘要无限循环，重复消耗 LLM 调用）
                            try:
                                await self._remove_from_jsonl_many(
                                    [(row[1], row[4], row[2]) for row in conv_rows]
                                )
                            except Exception as e:
                                logger.warning(f"记忆摘要: 移除 JSONL 原始记录失败: {e}")

                            await self._extract_entities_from_summary(summary, conv_id)
                        except Exception as e:
                            # 单会话摘要失败：回滚并保留其原始消息（下个周期重试），不影响其他会话
                            await conn.rollback()
                            logger.warning(f"记忆摘要: 会话 {conv_id} 处理失败，保留原始消息: {e}")

                    if summarized_msgs:
                        # 统计口径与选取一致：排除 summary 行，剩余数只含待摘要的原始消息
                        cursor = await conn.execute(
                            "SELECT COUNT(*) FROM memory_fts WHERE timestamp < ? "
                            "AND source_type != 'summary'",
                            (cutoff,),
                        )
                        remaining = (await cursor.fetchone())[0]
                        logger.info(
                            f"记忆摘要完成: 合并 {summarized_msgs} 条消息 → {summarized_convs} 个会话摘要, "
                            f"剩余 {remaining} 条待处理"
                        )

                # 连续失败提前退出时跳过人格更新与数据库维护，
                # 避免 LLM 不可用期间人格文件反复超时重试
                if not early_exit:
                    consecutive_failures = 0
                    all_records = await self._load_all_records(conn)
                    retention_days = cfg.file_memory_personality_retention_days
                    await self._update_personality_file(all_records, retention_days)

                    if cfg.file_memory_sqlite_maintenance_enable:
                        await self._maintain_database(conn)

                # 指数退避：连续失败后拉长下次间隔（上限 4 倍周期），LLM 恢复后回到基准
                if early_exit or consecutive_failures > 0:
                    backoff_factor = 2 ** min(consecutive_failures, 3)
                    next_interval = min(base_interval * backoff_factor, base_interval * 4)
                else:
                    next_interval = base_interval

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"记忆摘要循环异常: {e}")
                await asyncio.sleep(60)

    async def _backup_loop(self):
        """备份循环：定期备份数据库并清理过期日志。"""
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
        """使用 SQLite 在线备份 API（backup）备份数据库，避免裸复制不一致。

        裸复制（shutil.copy2）在并发写入时可能得到损坏的数据库副本；
        sqlite3 的 backup API 生成一致的快照，且不依赖 WAL checkpoint。
        打开源库失败（如文件不存在/损坏）时回退到裸复制。
        """
        cfg = self._get_cfg()
        backup_dir = self._db_path.parent / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = backup_dir / f"memory_index_{ts}.db"

        def _backup_db_via_sqlite(src: Any, dst: Any) -> None:
            import os
            import re
            import sqlite3

            def _file_uri(path: Any) -> str:
                # Windows 绝对路径需转为 file:///C:/... 形式，
                # 否则盘符冒号会被 SQLite 误解析为 URI host（如 file:C:\...）
                raw = os.path.abspath(str(path)).replace("\\", "/")
                if re.match(r"^[A-Za-z]:/", raw):
                    return f"file:///{raw}"
                return f"file:{raw}"

            try:
                # 只读连接：避免备份操作对源库产生任何写入
                src_conn = sqlite3.connect(
                    _file_uri(src) + "?mode=ro", uri=True, timeout=5.0
                )
            except sqlite3.Error as e:
                logger.warning(f"备份: 打开源数据库失败，回退到裸复制: {e}")
                import shutil
                shutil.copy2(src, dst)
                return
            try:
                dst_conn = sqlite3.connect(str(dst))
                try:
                    src_conn.backup(dst_conn)
                finally:
                    dst_conn.close()
            finally:
                src_conn.close()

        await asyncio.to_thread(_backup_db_via_sqlite, self._db_path, backup_path)
        backups = sorted(backup_dir.glob("memory_index_*.db"))
        backup_count = cfg.file_memory_backup_count
        # backups[:-0] 为空列表会导致 backup_count=0 时永不清理旧备份；
        # backup_count<=0 视为不保留历史备份，删除全部
        old_backups = backups[:-backup_count] if backup_count > 0 else backups
        for old in old_backups:
            old.unlink()
        logger.debug(f"数据库已备份: {backup_path.name} ({len(backups)} 个备份)")

    async def _maintain_database(self, conn=None):
        """执行 SQLite 维护（PRAGMA optimize / incremental_vacuum）。"""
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
        """按保留周数清理过期的 JSONL 原始日志。"""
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
