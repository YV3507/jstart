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
from typing import TYPE_CHECKING, Any

from memory.base import make_doc_id
from utils.infra.logger import logger

if TYPE_CHECKING:
    from pathlib import Path


class FileAdminMixin:
    """文件记忆管理接口混入：提供 WebUI 管理后台的 CRUD 与导出接口。"""
    if TYPE_CHECKING:
        _cfg: Any
        _log_dir: Path
        _db_path: Path
        _personality_dir: Path
        _recent_facts: dict[str, list[str]]
        def _get_cfg(self) -> Any: ...
        async def _get_conn(self) -> Any: ...
        async def _remove_from_jsonl_many(self, records: list[tuple[str, float, str]]) -> None: ...
    @staticmethod
    def _parse_memory_id(memory_id: str) -> tuple[str, float, str] | None:
        """解析 memory_id（格式 {conv_id}_{ts_ms}_{role}）→ (conv_id, ts 秒, role)。

        返回 None 表示格式非法（delete/update 直接拒绝）。
        """
        parts = memory_id.rsplit("_", 2)
        if len(parts) < 3:
            return None
        ts_part = parts[-2]
        if not ts_part.isdigit():
            return None
        role_part = parts[-1]
        conv_part = memory_id[:-(len(ts_part) + len(role_part) + 2)]
        return conv_part, int(ts_part) / 1000.0, role_part
    async def get_conversation_ids(self) -> list[dict[str, Any]]:
        """获取会话列表（聚合消息数/最新时间，按最新时间倒序）。"""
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
            return sorted(conv_map.values(), key=lambda x: x["latest_ts"], reverse=True)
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
        """分页列出记忆，支持会话/角色/关键词过滤与时间排序。"""
        # 防御性钳制：服务层不信任上层传入值。
        # SQLite 的 LIMIT -1 语义为"不限制"，page_size<=0 会把全表一次性拉回内存；
        # page<1 会产生负 OFFSET（SQLite 视为 0）。这里统一钳到合法区间。
        try:
            page = int(page) if page is not None else 1
        except (TypeError, ValueError):
            page = 1
        try:
            page_size = int(page_size) if page_size is not None else 20
        except (TypeError, ValueError):
            page_size = 20
        page = max(1, page)
        page_size = max(1, min(page_size, 200))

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
                count_cursor = await conn.execute(
                    f"SELECT COUNT(*) FROM memory_fts "
                    f"WHERE {where_clause} AND content LIKE ? ESCAPE '\\'",
                    [*params, f"%{safe_keyword}%"],
                )
                total = (await count_cursor.fetchone())[0]
                # SQL 层分页：避免全表拉取后 Python 切片（记忆表大时内存/IO 翻页开销大）
                cursor = await conn.execute(
                    f"SELECT rowid, conversation_id, role, source_type, timestamp, content "
                    f"FROM memory_fts "
                    f"WHERE {where_clause} AND content LIKE ? ESCAPE '\\' "
                    f"ORDER BY timestamp {sql_order} LIMIT ? OFFSET ?",
                    [*params, f"%{safe_keyword}%", page_size, (page - 1) * page_size],
                )
            else:
                count_cursor = await conn.execute(
                    f"SELECT COUNT(*) FROM memory_fts WHERE {where_clause}",
                    params,
                )
                total = (await count_cursor.fetchone())[0]
                cursor = await conn.execute(
                    f"SELECT rowid, conversation_id, role, source_type, timestamp, content "
                    f"FROM memory_fts "
                    f"WHERE {where_clause} ORDER BY timestamp {sql_order} LIMIT ? OFFSET ?",
                    [*params, page_size, (page - 1) * page_size],
                )
            page_rows = await cursor.fetchall()
        except Exception as e:
            logger.error(f"列出记忆 SQL 查询失败: {e}")
            return {"items": [], "total": 0, "page": page, "page_size": page_size}

        items = []
        for row in page_rows:
            content = row[5]
            content_preview = content[:40] + "..." if len(content) > 40 else content
            ts = float(row[4]) if row[4] is not None else 0.0
            items.append({
                "id": make_doc_id(row[1], ts, row[2]),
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
        """删除记忆（同步清理 FTS/meta/JSONL，防止对账循环复活）。"""
        try:
            conn = await self._get_conn()
            parsed = self._parse_memory_id(memory_id)
            if parsed is None:
                return False
            conv_part, ts_sec, role_part = parsed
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
            doc_id = make_doc_id(conv_part, row_ts, role_part)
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
        """更新记忆内容（仅更新 FTS 表中的 content 字段）。"""
        try:
            conn = await self._get_conn()
            parsed = self._parse_memory_id(memory_id)
            if parsed is None:
                return False
            conv_part, ts_sec, role_part = parsed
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
        """导出全部记忆为字典列表（只读连接避免与写路径锁竞争）。"""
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
                    "id": make_doc_id(row[1], float(row[4]), row[2]),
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
