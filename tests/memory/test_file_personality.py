#!/usr/bin/env python3
# tests/memory/test_file_personality.py
"""
人格文件生成与实体提取测试
"""

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Windows 上 Path("/tmp/...") 解析为 D:\tmp（可能无写权限），
# 统一改用系统临时目录承载 .tmp 写入。
_TMP_DIR = Path(tempfile.gettempdir())


class TestUpdatePersonalityFile(unittest.IsolatedAsyncioTestCase):
    """测试 _update_personality_file 各分支"""

    async def test_no_records_no_recent_skips(self):
        from memory.file_personality import FilePersonalityMixin
        host = MagicMock()
        host._recent_facts = {}
        with patch("memory.file_personality.os.replace") as mock_replace:
            await FilePersonalityMixin._update_personality_file(host, [], retention_days=90)
            mock_replace.assert_not_called()

    async def test_only_recent_facts_updates_user_facts(self):
        from memory.file_personality import FilePersonalityMixin
        host = MagicMock()
        host._recent_facts = {"user_1": ["喜欢音乐", "会弹吉他"]}
        host._personality_dir.__truediv__.return_value = _TMP_DIR / "p_facts.md.tmp"

        with patch("memory.file_personality.os.replace") as mock_replace:
            await FilePersonalityMixin._update_personality_file(host, [], retention_days=90)
            host._personality_dir.mkdir.assert_called_once()
            mock_replace.assert_called()

    async def test_full_update_with_records(self):
        from memory.file_personality import FilePersonalityMixin
        host = MagicMock()
        host._recent_facts = {}
        host._personality_dir.__truediv__.return_value = _TMP_DIR / "facts.md.tmp"

        now = time.time()
        records = [
            {"conversation_id": "conv_1", "user_id": "user_a", "user_name": "Alice",
             "role": "user", "content": "你好！", "timestamp": now - 1000},
            {"conversation_id": "conv_1", "user_id": "user_a", "role": "assistant",
             "content": "你好！有什么可以帮助你的吗？", "timestamp": now - 500},
            {"conversation_id": "conv_2", "user_id": "user_b", "role": "user",
             "content": "今天天气怎么样？", "timestamp": now},
        ]

        with (
            patch("memory.file_personality.os.replace") as mock_replace,
            patch("memory.file_personality.generate_narrative_summary",
                  AsyncMock(return_value="叙事摘要内容")),
        ):
            await FilePersonalityMixin._update_personality_file(host, records, retention_days=90)
            self.assertGreaterEqual(mock_replace.call_count, 2)

    async def test_narrative_summary_with_enough_records(self):
        from memory.file_personality import FilePersonalityMixin
        host = MagicMock()
        host._recent_facts = {}
        host._personality_dir.__truediv__.return_value = _TMP_DIR / "narr.md.tmp"
        many_records = []
        for i in range(15):
            many_records.append({
                "conversation_id": f"conv_{i % 3}", "user_id": f"user_{i}",
                "user_name": f"User{i}", "role": "user" if i % 2 == 0 else "assistant",
                "content": f"message {i}", "timestamp": time.time() - i * 100,
            })

        mock_narrative = AsyncMock(return_value="叙事摘要内容")
        with (
            patch("memory.file_personality.generate_narrative_summary", mock_narrative),
            patch("memory.file_personality.os.replace"),
        ):
            await FilePersonalityMixin._update_personality_file(host, many_records, retention_days=90)
            mock_narrative.assert_awaited_once()


class TestExtractEntities(unittest.IsolatedAsyncioTestCase):
    """测试实体提取逻辑"""

    async def test_empty_summary_skips(self):
        from memory.file_personality import FilePersonalityMixin
        host = MagicMock()
        await FilePersonalityMixin._extract_entities_from_summary(host, "", "conv_1")

    async def test_disabled_entity_extraction(self):
        from memory.file_personality import FilePersonalityMixin
        host = MagicMock()
        host._get_cfg.return_value.memory_entity_extraction_enable = False
        await FilePersonalityMixin._extract_entities_from_summary(host, "some text", "conv_1")

    @patch("base.service_registry.Services.require_llm")
    async def test_entity_extraction_success(self, mock_require_llm):
        from memory.file_personality import FilePersonalityMixin
        mock_llm = AsyncMock()
        mock_llm.call.return_value = json.dumps({
            "entities": [{"name": "小明", "type": "person"}, {"name": "北京", "type": "location"}],
            "relations": [{"subject": "小明", "predicate": "住在", "object": "北京"}],
        })
        mock_require_llm.return_value = mock_llm

        conn = AsyncMock()
        cursor = AsyncMock()
        cursor.fetchone.return_value = [1]
        cursor.fetchall.return_value = []
        conn.execute.return_value = cursor
        conn.commit = AsyncMock()

        host = MagicMock()
        host._get_conn = AsyncMock(return_value=conn)
        host._get_cfg.return_value.memory_entity_extraction_enable = True
        host._get_cfg.return_value.memory_entity_extraction_prompt = "提取: {text}"
        host._get_cfg.return_value.memory_summary_model = "gpt-4o-mini"

        await FilePersonalityMixin._extract_entities_from_summary(host, "小明住在北京", "conv_1")
        self.assertGreaterEqual(conn.execute.await_count, 1)

    @patch("base.service_registry.Services.require_llm")
    async def test_invalid_json_handled(self, mock_require_llm):
        from memory.file_personality import FilePersonalityMixin
        mock_llm = AsyncMock()
        mock_llm.call.return_value = "invalid json"
        mock_require_llm.return_value = mock_llm

        host = MagicMock()
        host._get_cfg.return_value.memory_entity_extraction_enable = True
        host._get_cfg.return_value.memory_entity_extraction_prompt = "提取: {text}"
        host._get_cfg.return_value.memory_summary_model = "gpt-4o-mini"

        # Should not raise
        await FilePersonalityMixin._extract_entities_from_summary(host, "test", "conv_1")


class TestSearchByEntity(unittest.IsolatedAsyncioTestCase):
    """测试实体检索"""

    async def test_no_matching_entity(self):
        from memory.file_personality import FilePersonalityMixin
        conn = AsyncMock()
        conn.execute.return_value.fetchall.return_value = []
        host = MagicMock()
        host._get_conn = AsyncMock(return_value=conn)

        result = await FilePersonalityMixin.search_by_entity(host, "nonexistent", "conv_1")
        self.assertEqual(result, [])

    async def test_entity_with_relations(self):
        from memory.file_personality import FilePersonalityMixin
        conn = AsyncMock()
        cursor1 = AsyncMock()
        cursor1.fetchall.return_value = [(1, "小明")]
        cursor2 = AsyncMock()
        cursor2.fetchall.return_value = [
            ("小明", "住在", "北京", 0.95),
            ("小明", "喜欢", "音乐", 0.8),
        ]
        conn.execute.side_effect = [cursor1, cursor2]
        host = MagicMock()
        host._get_conn = AsyncMock(return_value=conn)

        result = await FilePersonalityMixin.search_by_entity(host, "小明", "conv_1", top_k=5)
        self.assertEqual(len(result), 2)
        self.assertIn("小明 住在 北京", result)


if __name__ == "__main__":
    unittest.main()
