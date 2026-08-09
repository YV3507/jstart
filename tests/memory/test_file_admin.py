#!/usr/bin/env python3
# tests/memory/test_file_admin.py
"""
文件记忆管理 CRUD 接口测试
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from memory.file_admin import FileAdminMixin


def _make_conn_mock(execute_results=None):
    """创建一个 mock aiosqlite connection

    list_memories 现在使用 SQL 层分页（COUNT(*) + LIMIT ? OFFSET ?），
    因此 mock 需按查询类型返回不同 cursor：
      - COUNT(*) 查询 → fetchone 返回 (总行数,)
      - 列表分页查询（含 source_type 列）→ 按 LIMIT/OFFSET 参数切片
      - 其余查询 → 共享 cursor（保留旧测试对 fetchone 的覆盖语义）
    """
    conn = AsyncMock()
    rows = execute_results or []
    cursor = AsyncMock()
    cursor.fetchall.return_value = rows
    cursor.fetchone.return_value = rows[0] if rows else None

    async def _execute(sql, params=None):
        sql_upper = sql.upper()
        params = list(params or [])
        if "COUNT(*)" in sql_upper:
            count_cursor = AsyncMock()
            count_cursor.fetchone.return_value = (len(rows),)
            count_cursor.fetchall.return_value = []
            return count_cursor
        if "SOURCE_TYPE" in sql_upper:
            # 列表分页查询：最后两个参数为 page_size, offset
            try:
                offset = int(params[-1])
                page_size = int(params[-2])
            except (IndexError, ValueError):
                offset, page_size = 0, len(rows)
            page_cursor = AsyncMock()
            page_cursor.fetchall.return_value = rows[offset:offset + page_size]
            page_cursor.fetchone.return_value = (
                rows[offset] if rows and offset < len(rows) else None
            )
            return page_cursor
        return cursor

    execute = AsyncMock(side_effect=_execute)
    # 保留 execute.return_value 指向共享 cursor，使外部对 fetchone 的覆盖生效
    execute.return_value = cursor
    conn.execute = execute
    conn.__aenter__.return_value = conn
    return conn


class _TestAdminHost(FileAdminMixin):
    """为 FileAdminMixin 提供宿主类"""
    def __init__(self, conn=None, cfg=None, db_path=None):
        self._conn = conn
        self._cfg = cfg
        self._db_path = db_path or Path("/tmp/test_memory.db")
        self._log_dir = Path("/tmp/logs")
        self._personality_dir = Path("/tmp/personality")
        self._recent_facts = {}

    async def _get_conn(self):
        if self._conn is not None:
            return self._conn
        return AsyncMock()

    def _get_cfg(self):
        if self._cfg is not None:
            return self._cfg
        from core.config_view import MemoryServiceConfig
        return MemoryServiceConfig()

    def __init_subclass__(cls, **kwargs):
        pass


class TestGetConversationIds(unittest.IsolatedAsyncioTestCase):

    async def test_empty_result(self):
        conn = _make_conn_mock([])
        host = _TestAdminHost(conn=conn)
        result = await host.get_conversation_ids()
        self.assertEqual(result, [])

    async def test_multiple_conversations(self):
        rows = [
            ("conv_a", 1000.0),
            ("conv_a", 1001.0),
            ("conv_b", 2000.0),
        ]
        conn = _make_conn_mock(rows)
        host = _TestAdminHost(conn=conn)
        result = await host.get_conversation_ids()
        self.assertEqual(len(result), 2)
        conv_map = {r["conversation_id"]: r for r in result}
        self.assertIn("conv_a", conv_map)
        self.assertIn("conv_b", conv_map)
        self.assertEqual(conv_map["conv_a"]["count"], 2)
        self.assertEqual(conv_map["conv_b"]["count"], 1)
        self.assertEqual(conv_map["conv_a"]["latest_ts"], 1001.0)

    async def test_sorted_by_latest_ts_desc(self):
        rows = [
            ("conv_a", 100.0),
            ("conv_b", 300.0),
            ("conv_c", 200.0),
        ]
        conn = _make_conn_mock(rows)
        host = _TestAdminHost(conn=conn)
        result = await host.get_conversation_ids()
        timestamps = [r["latest_ts"] for r in result]
        self.assertEqual(timestamps, sorted(timestamps, reverse=True))

    async def test_none_timestamp_handled(self):
        rows = [("conv_a", None)]
        conn = _make_conn_mock(rows)
        host = _TestAdminHost(conn=conn)
        result = await host.get_conversation_ids()
        self.assertEqual(result[0]["latest_ts"], 0.0)


class TestListMemories(unittest.IsolatedAsyncioTestCase):

    def _make_rows(self, count=5):
        rows = []
        for i in range(count):
            rows.append((
                f"rowid_{i}",
                f"conv_{i % 3}",
                "user",
                "message",
                1000.0 + i * 10,
                f"Content {i}" * 10,
            ))
        return rows

    async def test_basic_pagination(self):
        rows = self._make_rows(10)
        conn = _make_conn_mock(rows)
        host = _TestAdminHost(conn=conn)
        result = await host.list_memories(page=1, page_size=5)
        self.assertEqual(result["total"], 10)
        self.assertEqual(len(result["items"]), 5)
        self.assertEqual(result["page"], 1)
        self.assertEqual(result["page_size"], 5)

    async def test_page_two(self):
        rows = self._make_rows(10)
        conn = _make_conn_mock(rows)
        host = _TestAdminHost(conn=conn)
        result = await host.list_memories(page=2, page_size=5)
        self.assertEqual(len(result["items"]), 5)

    async def test_filter_by_conversation(self):
        rows = self._make_rows(9)
        conn = _make_conn_mock(rows)
        host = _TestAdminHost(conn=conn)
        result = await host.list_memories(conversation_id="conv_0")
        self.assertIsInstance(result, dict)
        self.assertIn("items", result)

    async def test_filter_by_role(self):
        rows = self._make_rows(5)
        conn = _make_conn_mock(rows)
        host = _TestAdminHost(conn=conn)
        result = await host.list_memories(role="user")
        self.assertIn("items", result)

    async def test_content_preview_truncated(self):
        rows = [("rid", "conv_0", "user", "message", 1000.0, "A" * 100)]
        conn = _make_conn_mock(rows)
        host = _TestAdminHost(conn=conn)
        result = await host.list_memories(page=1, page_size=10)
        preview = result["items"][0]["metadata"]["content_preview"]
        self.assertTrue(len(preview) <= 44)  # 40 + "..."

    async def test_empty_db(self):
        conn = _make_conn_mock([])
        host = _TestAdminHost(conn=conn)
        result = await host.list_memories()
        self.assertEqual(result["items"], [])
        self.assertEqual(result["total"], 0)

    async def test_sort_order(self):
        rows = self._make_rows(5)
        conn = _make_conn_mock(rows)
        host = _TestAdminHost(conn=conn)
        asc_result = await host.list_memories(sort_order="asc")
        self.assertIn("items", asc_result)


class TestDeleteMemory(unittest.IsolatedAsyncioTestCase):

    async def test_valid_memory_id_deletes(self):
        conn = _make_conn_mock([("rowid_1",)])
        conn.execute.return_value.fetchone.return_value = ("rowid_1", 1000000.0)
        host = _TestAdminHost(conn=conn)
        result = await host.delete_memory("conv_0_1000000_user")
        self.assertTrue(result)

    async def test_invalid_memory_id_format(self):
        conn = _make_conn_mock([])
        host = _TestAdminHost(conn=conn)
        result = await host.delete_memory("invalid_id")
        self.assertFalse(result)

    async def test_nonexistent_memory(self):
        conn = _make_conn_mock([])
        conn.execute.return_value.fetchone.return_value = None
        host = _TestAdminHost(conn=conn)
        result = await host.delete_memory("conv_x_999999999_user")
        self.assertFalse(result)


class TestUpdateMemory(unittest.IsolatedAsyncioTestCase):

    async def test_valid_update_succeeds(self):
        conn = _make_conn_mock([("rowid_1",)])
        conn.execute.return_value.fetchone.return_value = ("rowid_1",)
        host = _TestAdminHost(conn=conn)
        result = await host.update_memory("conv_0_1000000_user", "new content")
        self.assertTrue(result)

    async def test_invalid_memory_id(self):
        conn = _make_conn_mock([])
        host = _TestAdminHost(conn=conn)
        result = await host.update_memory("bad_id", "new content")
        self.assertFalse(result)

    async def test_nonexistent_returns_false(self):
        conn = _make_conn_mock([])
        conn.execute.return_value.fetchone.return_value = None
        host = _TestAdminHost(conn=conn)
        result = await host.update_memory("conv_x_999999999_user", "content")
        self.assertFalse(result)


class TestExportAll(unittest.TestCase):

    def test_export_all_success(self):
        conn_mock = MagicMock()
        cursor_mock = MagicMock()
        cursor_mock.fetchall.return_value = [
            ("1", "conv_a", "user", "message", 1000.0, "Hello"),
            ("2", "conv_a", "assistant", "message", 1001.0, "Hi"),
        ]
        conn_mock.execute.return_value = cursor_mock
        conn_mock.close.return_value = None

        host = _TestAdminHost(db_path=Path("/tmp/test.db"))

        with patch("memory.file_admin.sqlite3.connect", return_value=conn_mock):
            result = host.export_all()
            self.assertEqual(len(result), 2)
            self.assertEqual(result[0]["conversation_id"], "conv_a")
            self.assertEqual(result[0]["role"], "user")
            self.assertEqual(result[0]["content"], "Hello")


if __name__ == "__main__":
    unittest.main()
