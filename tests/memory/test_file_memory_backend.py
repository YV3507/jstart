#!/usr/bin/env python3
# tests/memory/test_file_memory_backend.py
"""
测试文件记忆后端 (utils/memory/file_backend.py) 的核心 CRUD 逻辑。

FileMemoryBackend 依赖 aiosqlite / aiofiles，这些在部分环境中可能缺失。
测试通过 sys.modules mock 模拟缺失的模块，然后 patch 具体的 IO 方法，
确保测试在 Ubuntu 和 Windows 上都能独立运行，不依赖真实数据库和文件系统。
"""

import json
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, mock_open, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Windows 上 Path("/tmp/...") 解析为 D:\tmp（可能无写权限），
# 统一改用系统临时目录承载测试文件写入。
_TMP_DIR = Path(tempfile.gettempdir())

# ---------------------------------------------------------------------------
# 在导入 FileMemoryBackend 之前，mock 可能缺失的第三方模块
# ---------------------------------------------------------------------------
_MISSING_MODULES = {}
for mod_name in ("aiosqlite", "aiofiles", "jieba", "tenacity"):
    if mod_name not in sys.modules:
        mock_mod = MagicMock()
        if mod_name == "aiosqlite":
            mock_mod.Connection = MagicMock
            mock_mod.connect = AsyncMock()
        if mod_name == "aiofiles":
            mock_mod.open = mock_open()
        if mod_name == "tenacity":
            mock_mod.retry = lambda **kw: lambda f: f
        _MISSING_MODULES[mod_name] = mock_mod

if _MISSING_MODULES:
    _patcher = patch.dict("sys.modules", _MISSING_MODULES)
    _patcher.start()

from core.config_view import MemoryServiceConfig

_BASE_CFG_DEFAULTS: dict[str, Any] = {
    "enable_long_term_memory": False,
    "memory_summary_enable": False,
    "file_memory_auto_backup": False,
    "file_memory_enhanced_search": True,
    "file_memory_log_dir": str(_TMP_DIR / "test_mem/logs"),
    "file_memory_db_path": str(_TMP_DIR / "test_mem/db.sqlite"),
    "file_memory_personality_dir": str(_TMP_DIR / "test_mem/personality"),
    "sqlite_cache_size_kb": 1000,
    "sqlite_temp_store": "FILE",
    "memory_search_recent_exclude_seconds": 0,
    "memory_rank_weight_time": 0.3,
    "memory_rank_weight_importance": 0.1,
    "memory_rank_weight_access": 0.1,
    "memory_rank_role_bonus": 0.1,
    "effort_high_memory_top_k": 5,
    "file_memory_fts_fetch_candidates": 20,
    "file_memory_query_rewrite_enable": False,
    "memory_entity_extraction_enable": False,
    "memory_entity_extraction_prompt": "",
    "memory_summary_model": "gpt-3.5-turbo",
    "memory_summary_prompt": "",
    "memory_summary_temperature": 0.5,
    "memory_narrative_summary_enable": False,
    "memory_narrative_summary_prompt": "",
    "file_memory_backup_interval": 3600,
    "file_memory_backup_count": 3,
    "file_memory_log_retention_weeks": 2,
    "file_memory_sqlite_maintenance_enable": False,
    "file_memory_personality_retention_days": 90,
    "memory_summary_max_age": 86400,
    "memory_summary_batch_size": 50,
    "memory_summary_interval": 300,
}

_MOCK_CFG = MemoryServiceConfig(**_BASE_CFG_DEFAULTS)

from memory.file_backend import FileMemoryBackend


class TestFileMemoryBackendAdd(unittest.IsolatedAsyncioTestCase):
    """测试 add 方法：日志写入 + FTS 索引"""

    async def asyncSetUp(self):
        self._db_path = _TMP_DIR / "test_mem/test.db"
        self._log_dir = _TMP_DIR / "test_mem/logs"

    @patch("memory.file_backend.aiofiles.open")
    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_add_writes_log_and_fts(self, mock_aiosqlite, mock_aiofiles):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn

        mock_aiofiles.return_value = AsyncMock()
        mock_aiofiles.return_value.__aenter__ = AsyncMock(return_value=AsyncMock())
        mock_aiofiles.return_value.__aenter__.return_value.write = AsyncMock()

        backend = FileMemoryBackend(
            log_dir=str(self._log_dir),
            db_path=str(self._db_path),
            cfg=_MOCK_CFG,
        )

        await backend.add("conv_001", "user", "你好世界", {"user_id": "123"})

        mock_aiofiles.assert_called_once()
        write_func = mock_aiofiles.return_value.__aenter__.return_value.write
        self.assertTrue(write_func.called)
        written = write_func.call_args[0][0]
        data = json.loads(written)
        self.assertEqual(data["conversation_id"], "conv_001")
        self.assertEqual(data["role"], "user")
        self.assertEqual(data["content"], "你好世界")

        self.assertTrue(mock_conn.execute.called)
        insert_calls = [c for c in mock_conn.execute.call_args_list
                        if "INSERT INTO memory_fts" in str(c)]
        self.assertGreaterEqual(len(insert_calls), 1)

    @patch("memory.file_backend.aiofiles.open")
    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_add_empty_content_skips(self, mock_aiosqlite, mock_aiofiles):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn

        backend = FileMemoryBackend(
            log_dir=str(self._log_dir),
            db_path=str(self._db_path),
            cfg=_MOCK_CFG,
        )

        await backend.add("conv_001", "user", "")
        mock_aiofiles.assert_not_called()

        await backend.add("conv_001", "user", "   ")
        mock_aiofiles.assert_not_called()

    @patch("memory.file_backend.aiofiles.open")
    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_add_handles_log_write_failure(self, mock_aiosqlite, mock_aiofiles):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn
        mock_aiofiles.side_effect = OSError("disk full")

        backend = FileMemoryBackend(
            log_dir=str(self._log_dir),
            db_path=str(self._db_path),
            cfg=_MOCK_CFG,
        )

        try:
            await backend.add("conv_001", "user", "test")
        except Exception:
            self.fail("add() should not raise on log write failure")

    @patch("memory.file_backend.aiofiles.open")
    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_add_stores_metadata(self, mock_aiosqlite, mock_aiofiles):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn
        mock_aiofiles.return_value = AsyncMock()
        mock_aiofiles.return_value.__aenter__ = AsyncMock(return_value=AsyncMock())

        backend = FileMemoryBackend(
            log_dir=str(self._log_dir),
            db_path=str(self._db_path),
            cfg=_MOCK_CFG,
        )

        await backend.add("conv_002", "user", "重要消息", {"user_id": "456", "user_name": "测试用户", "type": "message"})

        fts_calls = [c for c in mock_conn.execute.call_args_list
                     if "INSERT INTO memory_fts" in str(c.args[0])]
        meta_calls = [c for c in mock_conn.execute.call_args_list
                      if "INSERT OR IGNORE INTO memory_meta" in str(c.args[0])]
        self.assertGreaterEqual(len(fts_calls), 1)
        self.assertGreaterEqual(len(meta_calls), 1)


class TestFileMemoryBackendSearch(unittest.IsolatedAsyncioTestCase):
    """测试 search 方法：FTS5 查询 + fallback LIKE + 排序"""

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_search_empty_query_returns_empty(self, mock_aiosqlite):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn
        backend = FileMemoryBackend(
            log_dir=str(_TMP_DIR / "logs"),
            db_path=str(_TMP_DIR / "test_mem/search.db"),
            cfg=_MOCK_CFG,
        )
        result = await backend.search("conv_001", "", top_k=5)
        self.assertEqual(result, [])

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_search_with_matching_results(self, mock_aiosqlite):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn
        backend = FileMemoryBackend(
            log_dir=str(_TMP_DIR / "logs"),
            db_path=str(_TMP_DIR / "test_mem/search.db"),
            cfg=_MOCK_CFG,
        )
        mock_cursor = AsyncMock()
        mock_cursor.fetchall.return_value = [
            ("Python 测试内容", 1000000.0, "user", 5, 0.5),
        ]
        mock_conn.execute.return_value = mock_cursor

        results = await backend.search("conv_001", "Python", top_k=5)
        self.assertEqual(len(results), 1)
        self.assertIn("Python", results[0])

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_search_global_mode(self, mock_aiosqlite):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn
        backend = FileMemoryBackend(
            log_dir=str(_TMP_DIR / "logs"),
            db_path=str(_TMP_DIR / "test_mem/search.db"),
            cfg=_MOCK_CFG,
        )
        mock_cursor = AsyncMock()
        mock_cursor.fetchall.return_value = [
            ("全局搜索结果", 1000000.0, "user", 1, 0.3),
        ]
        mock_conn.execute.return_value = mock_cursor

        results = await backend.search("*", "test", top_k=5)
        self.assertEqual(len(results), 1)

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_search_with_source_type_filter(self, mock_aiosqlite):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn
        backend = FileMemoryBackend(
            log_dir=str(_TMP_DIR / "logs"),
            db_path=str(_TMP_DIR / "test_mem/search.db"),
            cfg=_MOCK_CFG,
        )
        mock_cursor = AsyncMock()
        mock_cursor.fetchall.return_value = [
            ("image description", 1000000.0, "user", 2, 0.4),
        ]
        mock_conn.execute.return_value = mock_cursor

        results = await backend.search("conv_001", "image", top_k=5, source_type="image_description")
        execute_args = mock_conn.execute.call_args
        sql = execute_args[0][0]
        self.assertIn("source_type", sql)
        self.assertEqual(len(results), 1)

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_search_database_error_returns_empty(self, mock_aiosqlite):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn
        backend = FileMemoryBackend(
            log_dir=str(_TMP_DIR / "logs"),
            db_path=str(_TMP_DIR / "test_mem/search.db"),
            cfg=_MOCK_CFG,
        )
        mock_conn.execute.side_effect = Exception("DB error")

        results = await backend.search("conv_001", "test", top_k=5)
        self.assertEqual(results, [])


class TestFileMemoryBackendCountAndHealth(unittest.IsolatedAsyncioTestCase):
    """测试 count, health_check, get_stats 等管理方法"""

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_count_returns_number(self, mock_aiosqlite):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn
        mock_cursor = AsyncMock()
        mock_cursor.fetchone.return_value = (42,)
        mock_conn.execute.return_value = mock_cursor

        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "test.db"), cfg=_MOCK_CFG)
        count = await backend.count()
        self.assertEqual(count, 42)

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_count_error_returns_zero(self, mock_aiosqlite):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn
        mock_conn.execute.side_effect = Exception("count error")

        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "test.db"), cfg=_MOCK_CFG)
        count = await backend.count()
        self.assertEqual(count, 0)

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_health_check_returns_true(self, mock_aiosqlite):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn
        mock_cursor = AsyncMock()
        mock_cursor.fetchone.return_value = (1,)
        mock_conn.execute.return_value = mock_cursor

        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "test.db"), cfg=_MOCK_CFG)
        self.assertTrue(await backend.health_check())

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_health_check_error_returns_false(self, mock_aiosqlite):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn
        mock_conn.execute.side_effect = Exception("health error")

        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "test.db"), cfg=_MOCK_CFG)
        self.assertFalse(await backend.health_check())


class TestFileMemoryBackendLifecycle(unittest.IsolatedAsyncioTestCase):
    """测试生命周期管理：close, persist"""

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    @patch("memory.file_backend.Path.write_text")
    @patch("memory.file_backend.os.replace")
    async def test_close_does_not_raise(self, mock_replace, mock_write, mock_aiosqlite):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn

        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "test.db"), cfg=_MOCK_CFG)
        try:
            await backend.close()
        except Exception:
            self.fail("close() should not raise")

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_close_closes_connection(self, mock_aiosqlite):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn

        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "test.db"), cfg=_MOCK_CFG)
        await backend._get_conn()
        self.assertIsNotNone(backend._conn)
        await backend.close()
        self.assertTrue(mock_conn.close.called)


class TestGuessImportance(unittest.TestCase):
    """测试 guess_importance 纯函数"""

    def test_self_introduction_high_importance(self):
        from memory.file_utils import guess_importance
        self.assertGreater(guess_importance("你好，我叫小明", "user"), 0.7)
        self.assertGreater(guess_importance("我是程序员", "user"), 0.7)

    def test_preference_high_importance(self):
        from memory.file_utils import guess_importance
        self.assertGreater(guess_importance("我喜欢打篮球", "user"), 0.6)
        self.assertGreater(guess_importance("我不喜欢辣的食物", "user"), 0.6)

    def test_long_content_medium_importance(self):
        from memory.file_utils import guess_importance
        long_text = "这是一个很长的消息。" * 20
        self.assertGreater(guess_importance(long_text, "user"), 0.4)

    def test_assistant_role_returns_zero(self):
        from memory.file_utils import guess_importance
        self.assertEqual(guess_importance("我叫小明", "assistant"), 0.0)

    def test_short_normal_message_returns_zero(self):
        from memory.file_utils import guess_importance
        self.assertEqual(guess_importance("你好", "user"), 0.0)


class TestExtractFacts(unittest.TestCase):
    """测试 extract_facts 纯函数"""

    def test_extract_name_fact(self):
        from memory.file_utils import extract_facts
        facts = extract_facts("我叫小明，今年20岁。")
        self.assertGreater(len(facts), 0)
        names = [f for f in facts if "自我介绍" in f]
        self.assertGreater(len(names), 0)
        self.assertIn("小明", names[0])

    def test_extract_preference(self):
        from memory.file_utils import extract_facts
        facts = extract_facts("我喜欢打篮球和游泳。")
        prefs = [f for f in facts if "偏好" in f]
        self.assertGreater(len(prefs), 0)
        self.assertIn("篮球", prefs[0])

    def test_extract_location(self):
        from memory.file_utils import extract_facts
        facts = extract_facts("我来自北京。")
        locs = [f for f in facts if "位置" in f]
        self.assertGreater(len(locs), 0)
        self.assertIn("北京", locs[0])

    def test_no_facts_from_empty(self):
        from memory.file_utils import extract_facts
        self.assertEqual(extract_facts(""), [])
        self.assertEqual(extract_facts("随便聊聊天"), [])

    def test_no_duplicate_facts(self):
        from memory.file_utils import extract_facts
        facts = extract_facts("我叫小明。我的名字是小明。")
        name_facts = [f for f in facts if "自我介绍" in f]
        self.assertEqual(len(name_facts), 1)


class TestExpandQuery(unittest.TestCase):
    """测试 expand_query 查询扩展"""

    def test_no_cjk_returns_original(self):
        from memory.file_utils import expand_query
        self.assertEqual(expand_query("hello world", True), "hello world")

    def test_expansion_disabled_returns_original(self):
        from memory.file_utils import expand_query
        self.assertEqual(expand_query("测试查询", False), "测试查询")

    def test_cjk_query_without_jieba(self):
        from memory.file_utils import _HAS_JEBA, expand_query
        if not _HAS_JEBA:
            self.assertEqual(expand_query("测试查询", True), "测试查询")


# ════════════════════════════════════════════════════════════
# 实体提取测试（_extract_entities_from_summary）
# ════════════════════════════════════════════════════════════

class TestExtractEntitiesFromSummary(unittest.IsolatedAsyncioTestCase):
    """测试 _extract_entities_from_summary：LLM 实体与关系提取"""

    def _make_mock_cfg(self, entity_extraction_enable=True):
        kwargs = dict(_BASE_CFG_DEFAULTS)
        kwargs["memory_entity_extraction_enable"] = entity_extraction_enable
        kwargs["memory_entity_extraction_prompt"] = "从以下文本中提取实体：\n{text}"
        kwargs["memory_summary_model"] = "gpt-3.5-turbo"
        return MemoryServiceConfig(**kwargs)

    @patch("base.service_registry.Services.require_llm")
    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_extract_entities_and_relations(self, mock_aiosqlite, mock_require_llm):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn
        mock_cursor = AsyncMock()
        mock_cursor.fetchone.side_effect = [
            (1,),  # first entity SELECT
            (2,),  # second entity SELECT
            (1,),  # relation subject SELECT
            (2,),  # relation object SELECT
        ]
        mock_cursor.fetchall.return_value = []
        mock_conn.execute.return_value = mock_cursor

        mock_llm = AsyncMock()
        mock_llm.call.return_value = json.dumps({
            "entities": [
                {"name": "小明", "type": "person"},
                {"name": "篮球", "type": "sport"},
            ],
            "relations": [
                {"subject": "小明", "predicate": "喜欢", "object": "篮球"},
            ],
        })
        mock_require_llm.return_value = mock_llm

        cfg = self._make_mock_cfg()
        from memory.file_backend import FileMemoryBackend
        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "test_entity.db"), cfg=cfg)

        await backend._extract_entities_from_summary("小明喜欢打篮球", "conv_001")

        entity_inserts = [c for c in mock_conn.execute.call_args_list
                          if "INSERT OR IGNORE INTO memory_entities" in str(c)]
        relation_inserts = [c for c in mock_conn.execute.call_args_list
                            if "INSERT INTO memory_relations" in str(c)]
        self.assertGreaterEqual(len(entity_inserts), 2)
        self.assertGreaterEqual(len(relation_inserts), 1)

    @patch("base.service_registry.Services.require_llm")
    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_extract_disabled_skips(self, mock_aiosqlite, mock_require_llm):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn

        cfg = self._make_mock_cfg(entity_extraction_enable=False)
        from memory.file_backend import FileMemoryBackend
        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "test_entity.db"), cfg=cfg)

        await backend._extract_entities_from_summary("小明喜欢打篮球", "conv_001")
        mock_require_llm.assert_not_called()

    @patch("base.service_registry.Services.require_llm")
    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_extract_empty_text_skips(self, mock_aiosqlite, mock_require_llm):
        cfg = self._make_mock_cfg()
        from memory.file_backend import FileMemoryBackend
        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "test_entity.db"), cfg=cfg)

        await backend._extract_entities_from_summary("", "conv_001")
        mock_require_llm.assert_not_called()

    @patch("base.service_registry.Services.require_llm")
    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_extract_llm_error_does_not_raise(self, mock_aiosqlite, mock_require_llm):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn

        mock_llm = AsyncMock()
        mock_llm.call.side_effect = Exception("LLM error")
        mock_require_llm.return_value = mock_llm

        cfg = self._make_mock_cfg()
        from memory.file_backend import FileMemoryBackend
        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "test_entity.db"), cfg=cfg)

        try:
            await backend._extract_entities_from_summary("小明喜欢打篮球", "conv_001")
        except Exception:
            self.fail("_extract_entities_from_summary should not raise on LLM error")

    @patch("base.service_registry.Services.require_llm")
    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_extract_invalid_json_does_not_raise(self, mock_aiosqlite, mock_require_llm):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn

        mock_llm = AsyncMock()
        mock_llm.call.return_value = "不是有效JSON"
        mock_require_llm.return_value = mock_llm

        cfg = self._make_mock_cfg()
        from memory.file_backend import FileMemoryBackend
        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "test_entity.db"), cfg=cfg)

        try:
            await backend._extract_entities_from_summary("小明喜欢打篮球", "conv_001")
        except Exception:
            self.fail("_extract_entities_from_summary should not raise on invalid JSON")


# ════════════════════════════════════════════════════════════
# 即时事实缓冲区测试（_recent_facts）
# ════════════════════════════════════════════════════════════

class TestRecentFactsBuffer(unittest.IsolatedAsyncioTestCase):
    """测试 _recent_facts 缓冲与持久化"""

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    @patch("memory.file_backend.Path.write_text")
    @patch("memory.file_backend.os.replace")
    @patch("memory.file_backend.Path.exists")
    async def test_append_user_fact_adds_to_buffer(self, mock_exists, mock_replace, mock_write, mock_aiosqlite):
        mock_exists.return_value = False
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn

        from memory.file_backend import FileMemoryBackend
        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "test_facts.db"), cfg=_MOCK_CFG)

        await backend._append_user_fact("user_001", "小明", "我叫小明，今年20岁。")
        self.assertIn("user_001", backend._recent_facts)
        self.assertGreater(len(backend._recent_facts["user_001"]), 0)

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    @patch("memory.file_backend.Path.write_text")
    @patch("memory.file_backend.os.replace")
    @patch("memory.file_backend.Path.exists")
    async def test_append_user_fact_no_duplicates(self, mock_exists, mock_replace, mock_write, mock_aiosqlite):
        mock_exists.return_value = False
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn

        from memory.file_backend import FileMemoryBackend
        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "test_facts.db"), cfg=_MOCK_CFG)

        await backend._append_user_fact("user_001", "小明", "我叫小明。")
        await backend._append_user_fact("user_001", "小明", "我叫小明。")
        self.assertEqual(len(backend._recent_facts["user_001"]), 1)

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    @patch("memory.file_backend.Path.write_text")
    @patch("memory.file_backend.os.replace")
    @patch("memory.file_backend.Path.exists")
    async def test_append_user_fact_empty_skips(self, mock_exists, mock_replace, mock_write, mock_aiosqlite):
        mock_exists.return_value = False
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn

        from memory.file_backend import FileMemoryBackend
        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "test_facts.db"), cfg=_MOCK_CFG)

        await backend._append_user_fact("", "小明", "我叫小明")
        self.assertNotIn("", backend._recent_facts)

        await backend._append_user_fact("user_001", "小明", "")
        self.assertNotIn("user_001", backend._recent_facts)

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    @patch("memory.file_backend.Path.write_text")
    @patch("memory.file_backend.os.replace")
    @patch("memory.file_backend.Path.exists")
    async def test_append_user_fact_multiple_users(self, mock_exists, mock_replace, mock_write, mock_aiosqlite):
        mock_exists.return_value = False
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn

        from memory.file_backend import FileMemoryBackend
        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "test_facts.db"), cfg=_MOCK_CFG)

        await backend._append_user_fact("user_001", "小明", "我叫小明。")
        await backend._append_user_fact("user_002", "小红", "我叫小红。")
        self.assertIn("user_001", backend._recent_facts)
        self.assertIn("user_002", backend._recent_facts)

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    @patch("memory.file_backend.Path.write_text")
    @patch("memory.file_backend.os.replace")
    @patch("memory.file_backend.Path.exists")
    async def test_persist_recent_facts_writes_json(self, mock_exists, mock_replace, mock_write, mock_aiosqlite):
        mock_exists.return_value = False
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn

        from memory.file_backend import FileMemoryBackend
        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "test_facts.db"), cfg=_MOCK_CFG)
        backend._recent_facts = {"user_001": ["[自我介绍] 小明"]}

        await backend._persist_recent_facts()
        mock_write.assert_called_once()
        written = mock_write.call_args[0][0]
        data = json.loads(written)
        self.assertEqual(data["user_001"], ["[自我介绍] 小明"])

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    @patch("memory.file_backend.Path.write_text")
    @patch("memory.file_backend.os.replace")
    @patch("memory.file_backend.Path.exists")
    async def test_persist_empty_skips(self, mock_exists, mock_replace, mock_write, mock_aiosqlite):
        mock_exists.return_value = False
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn

        from memory.file_backend import FileMemoryBackend
        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "test_facts.db"), cfg=_MOCK_CFG)
        backend._recent_facts = {}

        await backend._persist_recent_facts()
        mock_write.assert_not_called()


# ════════════════════════════════════════════════════════════
# 后台备份循环测试
# ════════════════════════════════════════════════════════════

_REAL_SQLITE_CONNECT = sqlite3.connect


def _backup_ro_connect_raises(path, *args, **kwargs):
    """mock side_effect：仅对备份的只读连接（file:...mode=ro）抛错以触发回退，
    其余调用（如 __init__._init_db）走真实 sqlite3.connect。"""
    if "mode=ro" in str(path):
        raise sqlite3.OperationalError("cannot open")
    return _REAL_SQLITE_CONNECT(path, *args, **kwargs)


class TestBackupLoop(unittest.IsolatedAsyncioTestCase):
    """测试 _backup_database, _maintain_database, _cleanup_logs"""

    def _make_backup_cfg(self):
        kwargs = dict(_BASE_CFG_DEFAULTS)
        kwargs["file_memory_auto_backup"] = True
        kwargs["file_memory_backup_interval"] = 3600
        kwargs["file_memory_backup_count"] = 3
        kwargs["file_memory_log_retention_weeks"] = 2
        return MemoryServiceConfig(**kwargs)

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    @patch("shutil.copy2")
    @patch("sqlite3.connect", side_effect=_backup_ro_connect_raises)
    @patch("pathlib.Path.glob", return_value=[])
    @patch("pathlib.Path.mkdir", return_value=None)
    async def test_backup_database_creates_backup(self, mock_mkdir, mock_glob, mock_sqlite_connect, mock_copy2, mock_aiosqlite):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn

        cfg = self._make_backup_cfg()
        from memory.file_backend import FileMemoryBackend
        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "test_backup.db"), cfg=cfg)

        await backend._backup_database()
        mock_copy2.assert_called_once()

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    @patch("shutil.copy2")
    @patch("sqlite3.connect", side_effect=_backup_ro_connect_raises)
    @patch("pathlib.Path.mkdir", return_value=None)
    @patch("pathlib.Path.unlink")
    async def test_backup_database_rotates_old_backups(
        self, mock_unlink, mock_mkdir, mock_sqlite_connect, mock_copy2, mock_aiosqlite,
    ):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn

        class _FakePath:
            def __init__(self, name):
                self.name = name
                self.unlink_called = False
            def __lt__(self, other):
                return self.name < other.name
            def unlink(self):
                self.unlink_called = True

        old_names = [
            "memory_index_20250101_000000.db",
            "memory_index_20250102_000000.db",
            "memory_index_20250103_000000.db",
            "memory_index_20250104_000000.db",
        ]
        old_backups = [_FakePath(n) for n in old_names]

        cfg = self._make_backup_cfg()
        from memory.file_backend import FileMemoryBackend
        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "test_backup.db"), cfg=cfg)

        backup_dir = backend._db_path.parent / "backups"
        import pathlib
        real_glob = pathlib.Path.glob
        def _patched_glob(self, pattern):
            if self == backup_dir and pattern == "memory_index_*.db":
                return iter(old_backups)
            return real_glob(self, pattern)

        with patch("pathlib.Path.glob", _patched_glob):
            await backend._backup_database()

        excess = len(old_backups) - cfg.file_memory_backup_count
        unlinked = sum(1 for b in old_backups if b.unlink_called)
        self.assertEqual(unlinked, excess)

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    @patch("shutil.copy2")
    @patch("pathlib.Path.glob", return_value=[])
    @patch("pathlib.Path.mkdir", return_value=None)
    async def test_backup_database_uses_sqlite_backup_api(
        self, mock_mkdir, mock_glob, mock_copy2, mock_aiosqlite,
    ):
        """备份成功路径：应使用 sqlite3 在线备份 API，而非裸复制。"""
        fake_src = MagicMock()
        fake_src.backup = MagicMock()
        fake_src.close = MagicMock()
        fake_dst = MagicMock()
        fake_dst.close = MagicMock()

        def _fake_connect(path, *args, **kwargs):
            if "mode=ro" in str(path):
                return fake_src
            return fake_dst

        with patch("sqlite3.connect", side_effect=_fake_connect):
            cfg = self._make_backup_cfg()
            from memory.file_backend import FileMemoryBackend
            backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "test_backup.db"), cfg=cfg)
            await backend._backup_database()

        fake_src.backup.assert_called_once_with(fake_dst)
        mock_copy2.assert_not_called()

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_maintain_database_runs_pragmas(self, mock_aiosqlite):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn

        from memory.file_backend import FileMemoryBackend
        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "test_maintain.db"), cfg=_MOCK_CFG)

        await backend._maintain_database(mock_conn)
        pragma_calls = [c for c in mock_conn.execute.call_args_list
                        if "PRAGMA" in str(c)]
        self.assertGreaterEqual(len(pragma_calls), 3)

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    async def test_maintain_database_error_does_not_raise(self, mock_aiosqlite):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn
        mock_conn.execute.side_effect = Exception("pragma error")

        from memory.file_backend import FileMemoryBackend
        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "test_maintain.db"), cfg=_MOCK_CFG)

        try:
            await backend._maintain_database(mock_conn)
        except Exception:
            self.fail("_maintain_database should not raise on pragma error")

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    @patch("pathlib.Path.mkdir", return_value=None)
    @patch("pathlib.Path.glob")
    @patch("pathlib.Path.stat")
    @patch("pathlib.Path.unlink")
    async def test_cleanup_logs_removes_old_files(
        self, mock_unlink, mock_stat, mock_glob, mock_mkdir, mock_aiosqlite,
    ):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn

        old_mtime = 1000000.0
        old_log = MagicMock(name="old_log.jsonl")
        old_log.stat.return_value = MagicMock(st_mtime=old_mtime)
        mock_glob.return_value = [old_log]

        cfg = self._make_backup_cfg()
        from memory.file_backend import FileMemoryBackend
        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "test_cleanup.db"), cfg=cfg)

        await backend._cleanup_logs()
        old_log.unlink.assert_called_once()

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    @patch("pathlib.Path.mkdir", return_value=None)
    @patch("pathlib.Path.glob")
    @patch("pathlib.Path.stat")
    async def test_cleanup_logs_skips_recent_files(
        self, mock_stat, mock_glob, mock_mkdir, mock_aiosqlite,
    ):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn

        recent_mtime = time.time() - 3600
        recent_log = MagicMock(name="recent_log.jsonl")
        recent_log.stat.return_value = MagicMock(st_mtime=recent_mtime)
        mock_glob.return_value = [recent_log]

        cfg = self._make_backup_cfg()
        from memory.file_backend import FileMemoryBackend
        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "test_cleanup.db"), cfg=cfg)

        await backend._cleanup_logs()
        recent_log.unlink.assert_not_called()

    @patch("memory.file_backend.aiosqlite", new_callable=AsyncMock)
    @patch("pathlib.Path.mkdir", return_value=None)
    @patch("pathlib.Path.glob")
    async def test_cleanup_logs_zero_retention_skips(
        self, mock_glob, mock_mkdir, mock_aiosqlite,
    ):
        mock_conn = AsyncMock()
        mock_aiosqlite.connect.return_value = mock_conn

        cfg_kwargs = dict(_BASE_CFG_DEFAULTS)
        cfg_kwargs["file_memory_log_retention_weeks"] = 0
        cfg = MemoryServiceConfig(**cfg_kwargs)
        from memory.file_backend import FileMemoryBackend
        backend = FileMemoryBackend(log_dir=str(_TMP_DIR), db_path=str(_TMP_DIR / "test_cleanup.db"), cfg=cfg)

        await backend._cleanup_logs()
        mock_glob.assert_not_called()


if __name__ == "__main__":
    unittest.main()
