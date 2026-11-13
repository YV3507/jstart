#!/usr/bin/env python3
# tests/core/services/test_meme_id_migration.py
"""
表情包库 group_id/user_id 由 INTEGER 迁移为命名空间 TEXT 的测试。

覆盖：
  - 旧库（INTEGER 列）启动时自动迁移，纯数字转为 qq:u: / qq:g:；
  - NULL 保持 NULL，标签/关联表数据不丢；
  - 迁移前自动备份数据库文件；已迁移后重复启动幂等（不再备份）；
  - 新写入的命名空间 ID 原样保存，旧纯数字入参自动规范化。
"""

import sqlite3
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from tests.tmp_utils import workspace_tmpdir

_OLD_SCHEMA = """CREATE TABLE memes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_hash TEXT UNIQUE NOT NULL,
    file_path TEXT NOT NULL,
    source TEXT,
    group_id INTEGER,
    user_id INTEGER,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    usage_count INTEGER DEFAULT 0,
    last_used TIMESTAMP
);
CREATE TABLE tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL
);
CREATE TABLE meme_tags (
    meme_id INTEGER,
    tag_id INTEGER,
    confidence REAL DEFAULT 1.0,
    PRIMARY KEY (meme_id, tag_id)
);
"""


def _ensure_real_aiosqlite():
    """恢复真实的 aiosqlite 模块。

    ``tests/memory/test_file_memory_backend.py`` 会在模块级把缺失依赖替换成
    MagicMock 并保留在 ``sys.modules``，导致本文件使用真实 sqlite/aiosqlite
    时拿到 AsyncMock。这里按需驱逐并重新导入，同时让 core.services.meme
    重新绑定真实依赖。
    """
    import importlib
    import types

    mod = sys.modules.get("aiosqlite")
    if not isinstance(mod, types.ModuleType):
        sys.modules.pop("aiosqlite", None)
        importlib.import_module("aiosqlite")
    sys.modules.pop("core.services.meme", None)


class TestMemeIdMigration(unittest.TestCase):
    def setUp(self):
        _ensure_real_aiosqlite()
        self.ctx = workspace_tmpdir()
        self.tmpdir = Path(self.ctx.__enter__())
        self.storage = self.tmpdir / "memes"
        self.db_path = self.storage / "memes.db"
        self.storage.mkdir(parents=True, exist_ok=True)
        self._create_old_db()

    def tearDown(self):
        self.ctx.__exit__(None, None, None)

    def _create_old_db(self):
        conn = sqlite3.connect(self.db_path)
        try:
            conn.executescript(_OLD_SCHEMA)
            conn.execute(
                "INSERT INTO memes (id, file_hash, file_path, source, group_id, user_id)"
                " VALUES (1, 'hash1', '/data/memes/1.jpg', 'group', 123456789, 123)"
            )
            conn.execute(
                "INSERT INTO memes (id, file_hash, file_path, source, group_id, user_id)"
                " VALUES (2, 'hash2', '/data/memes/2.jpg', 'admin', NULL, NULL)"
            )
            conn.execute("INSERT INTO tags (id, name) VALUES (1, '开心')")
            conn.execute(
                "INSERT INTO meme_tags (meme_id, tag_id, confidence)"
                " VALUES (1, 1, 1.0)"
            )
            conn.commit()
        finally:
            conn.close()

    def _column_types(self):
        conn = sqlite3.connect(self.db_path)
        try:
            return {
                row[1]: (row[2] or "").upper()
                for row in conn.execute("PRAGMA table_info(memes)")
            }
        finally:
            conn.close()

    def _rows(self):
        conn = sqlite3.connect(self.db_path)
        try:
            return conn.execute(
                "SELECT id, group_id, user_id FROM memes ORDER BY id"
            ).fetchall()
        finally:
            conn.close()

    def test_migrates_integer_ids_to_namespaced_text(self):
        from core.services.meme import MemeService

        MemeService(db_path=self.db_path, storage_path=self.storage)

        types = self._column_types()
        self.assertIn("TEXT", types["group_id"])
        self.assertIn("TEXT", types["user_id"])
        self.assertEqual(
            self._rows(),
            [
                (1, "qq:g:123456789", "qq:u:123"),
                (2, None, None),
            ],
        )

    def test_keeps_tags_and_associations(self):
        from core.services.meme import MemeService

        MemeService(db_path=self.db_path, storage_path=self.storage)

        conn = sqlite3.connect(self.db_path)
        try:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM tags").fetchone()[0], 1
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM meme_tags").fetchone()[0], 1
            )
        finally:
            conn.close()

    def test_backs_up_database_before_migration(self):
        from core.services.meme import MemeService

        MemeService(db_path=self.db_path, storage_path=self.storage)

        backups = list(self.db_path.parent.glob("memes.db.pre-id-migration-*.bak"))
        self.assertEqual(len(backups), 1)
        self.assertGreater(backups[0].stat().st_size, 0)

        # 备份内仍是旧 INTEGER 值
        conn = sqlite3.connect(backups[0])
        try:
            row = conn.execute(
                "SELECT group_id, user_id FROM memes WHERE id = 1"
            ).fetchone()
            self.assertEqual(row, (123456789, 123))
        finally:
            conn.close()

    def test_second_start_is_idempotent(self):
        from core.services.meme import MemeService

        MemeService(db_path=self.db_path, storage_path=self.storage)
        MemeService(db_path=self.db_path, storage_path=self.storage)
        backups = list(self.db_path.parent.glob("memes.db.pre-id-migration-*.bak"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(self._rows()[0], (1, "qq:g:123456789", "qq:u:123"))


class TestMemeIdWriteNormalization(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        _ensure_real_aiosqlite()
        self.ctx = workspace_tmpdir()
        self.tmpdir = Path(self.ctx.__enter__())
        self.storage = self.tmpdir / "memes"
        self.storage.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self.ctx.__exit__(None, None, None)

    async def test_add_meme_normalizes_ids(self):
        from core.services.meme import MemeService

        service = MemeService(
            db_path=self.storage / "memes.db", storage_path=self.storage
        )
        meme_id = await service.add_meme(
            file_hash="h",
            file_path=str(self.storage / "h.jpg"),
            source="test",
            group_id=123456789,
            user_id="qqbot:u:TEST_USER_OPENID_0000000000000000000001",
        )
        self.assertEqual(meme_id, 1)
        info = await service.get_meme_info(meme_id)
        self.assertEqual(info["group_id"], "qq:g:123456789")
        self.assertEqual(
            info["user_id"], "qqbot:u:TEST_USER_OPENID_0000000000000000000001"
        )


if __name__ == "__main__":
    unittest.main()
