# memory/file_admin.py
"""
文件记忆管理接口 mixin（FileAdminMixin）

作为 FileMemoryBackend 的混入类，提供 WebUI 管理后台所需的 CRUD 接口：
  - get_conversation_ids() : 会话列表
  - list_memories()        : 分页列出记忆
  - delete_memory()        : 删除记忆
  - update_memory()        : 更新记忆内容
  - export_all()           : 导出全部记忆为列表

这些方法不依赖类初始化之外的额外状态，仅操作数据库连接。
"""

import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING, Any

from utils.infra.logger import logger


class FileAdminMixin:
    if TYPE_CHECKING:
        _cfg: Any
        _log_dir: Path
        _db_path: Path
        _personality_dir: Path
        _recent_facts: dict[str, list[str]]
        def _get_cfg(self) -> Any: ...
        async def _get_conn(self) -> Any: ...
        async def _remove_from_jsonl_many(self, records: list[tuple[str, float, str]]) -> None: ...
    async def get_conversation_ids(self) -> list[dict[str, Any]]:
        try:
            conn = await self._get_conn()
            cursor = await conn.execute(
                "SELECT conversation_id, timestamp FROM memory_fts ORDER BY timestamp"
            )
            rows = await cursor.fetchall()
            conv_map = {}
            for r in rows:
                cid = r[0]
                ts = float(r[1]) if r[1] is not None else 0.0
                if cid not in conv_map:
                    conv_map[cid] = {"conversation_id": cid, "count": 0, "latest_ts": 0}
                conv_map[cid]["count"] += 1
                conv_map[cid]["latest_ts"] = max(conv_map[cid]["latest_ts"], ts)
            result = sorted(conv_map.values(), key=lambda x: x["latest_ts"], reverse=True)
            return result
        except Exception as e:
            logger.error(f"获取会话列表失败: {e}")
            return []

    async def list_memories(
        self,
        conversation_id: str | None = None,
        page: int = 1,
        page_size: int = 20,
        keyword: str | None = None,
        role: str | None = None,
        sort_order: str = "desc",
    ) -> dict:
        conn = await self._get_conn()
        conditions = []
        params = []

        if conversation_id:
            conditions.append("conversation_id = ?")
            params.append(conversation_id)
        if role:
            conditions.append("role = ?")
            params.append(role)

        where_clause = " AND ".join(conditions) if conditions else "1=1"
        sql_order = "DESC" if sort_order == "desc" else "ASC"

        try:
            if keyword:
                # keyword 通过 ? 参数绑定，无需转义单引号；
                # % 和 _ 是 LIKE 通配符，需转义并显式声明 ESCAPE 子句（否则转义无效）
                safe_keyword = keyword.replace("%", "\\%").replace("_", "\\_")
                cursor = await conn.execute(
                    f"SELECT rowid, conversation_id, role, source_type, timestamp, content "
                    f"FROM memory_fts "
                    f"WHERE {where_clause} AND content LIKE ? ESCAPE '\\' "
                    f"ORDER BY timestamp {sql_order}",
                    params + [f"%{safe_keyword}%"],
                )
            else:
                cursor = await conn.execute(
                    f"SELECT rowid, conversation_id, role, source_type, timestamp, content "
                    f"FROM memory_fts "
                    f"WHERE {where_clause} ORDER BY timestamp {sql_order}",
                    params,
                )
            all_rows = await cursor.fetchall()
        except Exception as e:
            logger.error(f"列出记忆 SQL 查询失败: {e}")
            return {"items": [], "total": 0, "page": page, "page_size": page_size}

        total = len(all_rows)
        start = (page - 1) * page_size
        end = start + page_size
        page_rows = all_rows[start:end]

        items = []
        for row in page_rows:
            content = row[5]
            content_preview = content[:40] + "..." if len(content) > 40 else content
            ts = float(row[4]) if row[4] is not None else 0.0
            items.append({
                "id": f"{row[1]}_{int(ts * 1000)}_{row[2]}",
                "content": content,
                "metadata": {
                    "conversation_id": row[1],
                    "role": row[2],
                    "type": row[3],
                    "timestamp": ts,
                    "content_preview": content_preview,
                },
            })

        return {"items": items, "total": total, "page": page, "page_size": page_size}

    async def delete_memory(self, memory_id: str) -> bool:
        try:
            conn = await self._get_conn()
            parts = memory_id.rsplit("_", 2)
            if len(parts) < 3:
                return False
            ts_part = parts[-2]
            role_part = parts[-1]
            conv_part = memory_id[:-(len(ts_part) + len(role_part) + 2)]
            ts_sec = int(ts_part) / 1000.0 if ts_part.isdigit() else 0
            cursor = await conn.execute(
                "SELECT rowid, timestamp FROM memory_fts WHERE conversation_id = ? "
                "AND abs(timestamp - ?) < 0.001 AND role = ? LIMIT 1",
                (conv_part, ts_sec, role_part),
            )
            row = await cursor.fetchone()
            if row is None:
                return False
            fts_rowid, row_ts = row
            await conn.execute("DELETE FROM memory_fts WHERE rowid = ?", (fts_rowid,))
            # 同步清理 memory_meta 中对应的元数据行，避免孤立数据
            doc_id = f"{conv_part}_{int(row_ts * 1000)}_{role_part}"
            await conn.execute("DELETE FROM memory_meta WHERE doc_id = ?", (doc_id,))
            await conn.commit()
            # 同步从 JSONL 移除：否则对账循环会把删除的记忆从日志中复活
            try:
                await self._remove_from_jsonl_many([(conv_part, row_ts, role_part)])
            except Exception as e:
                logger.warning(f"删除记忆: 移除 JSONL 记录失败: {e}")
            return True
        except Exception as e:
            logger.error(f"删除记忆失败 {memory_id}: {e}")
            return False

    async def update_memory(self, memory_id: str, new_content: str) -> bool:
        try:
            conn = await self._get_conn()
            parts = memory_id.rsplit("_", 2)
            if len(parts) < 3:
                return False
            ts_part = parts[-2]
            role_part = parts[-1]
            conv_part = memory_id[:-(len(ts_part) + len(role_part) + 2)]
            ts_sec = int(ts_part) / 1000.0 if ts_part.isdigit() else 0
            cursor = await conn.execute(
                "SELECT rowid FROM memory_fts WHERE conversation_id = ? "
                "AND abs(timestamp - ?) < 0.001 AND role = ? LIMIT 1",
                (conv_part, ts_sec, role_part),
            )
            row = await cursor.fetchone()
            if row is None:
                return False
            fts_rowid = row[0]
            await conn.execute(
                "UPDATE memory_fts SET content = ? WHERE rowid = ?",
                (new_content, fts_rowid),
            )
            await conn.commit()
            return True
        except Exception as e:
            logger.error(f"更新记忆失败 {memory_id}: {e}")
            return False

    def export_all(self) -> list[dict[str, Any]]:
        try:
            # 以只读模式 + busy_timeout 打开，避免与 aiosqlite 写路径竞争导致
            # "database is locked" 错误；只读模式不会产生锁升级，互斥风险更低。
            conn_sync = sqlite3.connect(
                f"file:{self._db_path}?mode=ro", uri=True, timeout=5.0
            )
            cursor = conn_sync.execute(
                "SELECT rowid, conversation_id, role, source_type, timestamp, content "
                "FROM memory_fts ORDER BY timestamp"
            )
            rows = cursor.fetchall()
            conn_sync.close()
            result = []
            for row in rows:
                result.append({
                    "id": f"{row[1]}_{int(float(row[4]) * 1000)}_{row[2]}",
                    "conversation_id": row[1],
                    "role": row[2],
                    "type": row[3],
                    "timestamp": float(row[4]) if row[4] else 0.0,
                    "content": row[5],
                })
            return result
        except Exception as e:
            logger.error(f"导出记忆失败: {e}")
            return []
