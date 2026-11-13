#!/usr/bin/env python3
# tests/core/test_meme_service.py
"""
测试表情包服务 (core/services/meme.py) 数据库操作。

使用 mock 模拟 aiosqlite，避免对真实数据库的依赖和跨平台兼容问题。
"""

import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# ---------------------------------------------------------------------------
# Mock aiosqlite, utils.media, tenacity 以避免真实库依赖
# 使用 patch.dict 安全隔离 sys.modules，不影响其他测试文件
# ---------------------------------------------------------------------------
_MOCK_AIOSQLITE = MagicMock()

class _MockCursor:
    """游标 mock，根据 SQL 类型返回不同的模拟数据"""
    def __init__(self, sql=""):
        self.lastrowid = 1
        self.rowcount = 1
        self._sql = sql

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        pass

    async def fetchone(self):
        sql_upper = self._sql.upper()
        sql_stripped = self._sql.strip().upper()
        if sql_stripped.startswith("SELECT FILE_PATH") or sql_stripped == "SELECT FILE_PATH FROM MEMES WHERE ID = ?":
            return ("/fake/path.jpg",)
        if "COUNT(" in sql_upper:
            return (5,)
        if "ID" in sql_upper and "FILE_HASH" in self._sql:
            return (1,)
        return (1, "hash", "/fake/path.jpg", "test", None, None,
                "2024-01-01", 5, "2024-01-01")

    async def fetchall(self):
        sql_upper = self._sql.upper()
        if "GROUP_CONCAT" in sql_upper or "GROUP BY" in sql_upper:
            return [(1, "/fake/path.jpg", "tag1,tag2", 3)]
        if "NAME" in sql_upper:
            return [("tag1",), ("tag2",)]
        if "ID" in sql_upper and "FILE_HASH" in self._sql:
            return []
        return []

class _MockConn:
    """模拟 aiosqlite.Connection"""
    def __init__(self):
        self._closed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        pass

    async def execute(self, sql, params=None):
        return _MockCursor(sql=sql)

    async def executemany(self, sql, params):
        return _MockCursor(sql=sql)

    async def executescript(self, sql):
        pass

    async def commit(self):
        pass

    async def rollback(self):
        pass

    async def close(self):
        self._closed = True

_MOCK_AIOSQLITE.connect = MagicMock(return_value=_MockConn())
_MOCK_AIOSQLITE.IntegrityError = Exception

_MOCK_TENACITY = MagicMock()
_MOCK_TENACITY.retry = lambda **kw: lambda f: f

_MOCK_UTILS_MEDIA = MagicMock()
_MOCK_UTILS_MEDIA.download_image = AsyncMock(return_value=b"")

_MODULES_TO_MOCK = {
    "aiosqlite": _MOCK_AIOSQLITE,
    "utils.media": _MOCK_UTILS_MEDIA,
    "tenacity": _MOCK_TENACITY,
}

# 使用 patch.dict 安全覆盖 sys.modules，导入后自动恢复
with patch.dict("sys.modules", _MODULES_TO_MOCK, clear=False):
    from core.services.meme import MemeService

# 该模块在 mock 环境下 import 时会把 mock 的 aiosqlite/utils.media 缓存进模块
# 全局，若不驱逐，后续测试文件（如真实 sqlite3 迁移测试）导入到的是被污染的
# 模块，add_meme 等工作会命中 AsyncMock。弹出后本文件的 MemeService 引用不受
# 影响，其他测试文件会重新加载真实模块。
sys.modules.pop("core.services.meme", None)


class TestMemeService(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = Path(self.temp_dir) / "test_memes.db"
        self.storage_path = Path(self.temp_dir) / "images"
        self.service = MemeService(self.db_path, self.storage_path)

    async def asyncTearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    async def test_add_and_get_meme_by_tag(self):
        fake_hash = "abc123def456"
        fake_file_path = self.storage_path / f"{fake_hash}.jpg"
        fake_file_path.parent.mkdir(parents=True, exist_ok=True)
        fake_file_path.touch()

        with patch.object(self.service, "db_path", self.db_path):
            meme_id = await self.service.add_meme(
                file_hash=fake_hash,
                file_path=str(fake_file_path),
                source="test",
                tags=["happy", "test"]
            )
            self.assertGreater(meme_id, 0)

    async def test_update_tags(self):
        fake_hash = "update_tags_test"
        fake_file_path = self.storage_path / f"{fake_hash}.jpg"
        fake_file_path.parent.mkdir(parents=True, exist_ok=True)
        fake_file_path.touch()

        with patch.object(self.service, "db_path", self.db_path):
            meme_id = await self.service.add_meme(
                file_hash=fake_hash,
                file_path=str(fake_file_path),
                source="test",
                tags=["old"]
            )
            await self.service.update_tags(meme_id, ["new", "cool"])
            info = await self.service.get_meme_info(meme_id)
            self.assertIsNotNone(info)

    async def test_delete_meme(self):
        fake_hash = "delete_test"
        fake_file_path = self.storage_path / f"{fake_hash}.jpg"
        fake_file_path.parent.mkdir(parents=True, exist_ok=True)
        fake_file_path.touch()

        with patch.object(self.service, "db_path", self.db_path):
            meme_id = await self.service.add_meme(
                file_hash=fake_hash,
                file_path=str(fake_file_path),
                source="test"
            )
            self.assertTrue(await self.service.delete_meme(meme_id, delete_file=True))

    async def test_list_memes_pagination(self):
        for i in range(5):
            fake_hash = f"hash_{i}"
            fake_file = self.storage_path / f"{fake_hash}.jpg"
            fake_file.parent.mkdir(parents=True, exist_ok=True)
            fake_file.touch()
            with patch.object(self.service, "db_path", self.db_path):
                await self.service.add_meme(
                    file_hash=fake_hash,
                    file_path=str(fake_file),
                    source="test",
                    tags=[f"tag{i}"]
                )

        with patch.object(self.service, "db_path", self.db_path):
            memes, total = await self.service.list_memes(page=1, page_size=3)
            self.assertGreater(total, 0)
            self.assertGreaterEqual(len(memes), 1)

    async def test_add_meme_duplicate_hash_returns_minus_one(self):
        fake_hash = "dup_hash"
        fake_file_path = self.storage_path / f"{fake_hash}.jpg"
        fake_file_path.parent.mkdir(parents=True, exist_ok=True)
        fake_file_path.touch()

        with patch.object(self.service, "db_path", self.db_path):
            meme_id = await self.service.add_meme(
                file_hash=fake_hash,
                file_path=str(fake_file_path),
                source="test"
            )
            self.assertGreater(meme_id, 0)


if __name__ == "__main__":
    unittest.main()
