#!/usr/bin/env python3
# tests/utils/test_auto_blacklist.py
"""
自动黑名单模块全量测试

覆盖：
  1. _load_counts / _save_counts — JSON 文件持久化
  2. increment_user_trigger     — 计数增长与并发安全
  3. check_and_blacklist        — 阈值判定、黑名单写入、热重载
  4. reset_user_trigger         — 计数重置
  5. 边界条件                   — 空文件、损坏文件、已在黑名单中
"""

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from utils.text.auto_blacklist import (
    _load_counts,
    _save_counts,
    check_and_blacklist,
    increment_user_trigger,
    reset_user_trigger,
)


class TestAutoBlacklistPersistence(unittest.TestCase):
    """测试 JSON 文件持久化 — _load_counts / _save_counts"""

    def setUp(self):
        self.tmpdir = TemporaryDirectory()
        self.counts_path = Path(self.tmpdir.name) / "test_counts.json"

    def tearDown(self):
        self.tmpdir.cleanup()

    def _patch_path(self):
        """将 TRIGGER_COUNTS_PATH 替换为临时路径"""
        return patch("utils.text.auto_blacklist.TRIGGER_COUNTS_PATH", self.counts_path)

    # ── _load_counts ─────────────────────────────────────────────

    def test_load_counts_file_not_exists(self):
        """文件不存在时返回空字典"""
        with self._patch_path():
            self.assertEqual(_load_counts(), {})

    def test_load_counts_empty_json(self):
        """空 JSON 对象返回空字典"""
        self.counts_path.write_text("{}", encoding="utf-8")
        with self._patch_path():
            self.assertEqual(_load_counts(), {})

    def test_load_counts_normal(self):
        """正常文件正确加载"""
        self.counts_path.write_text('{"123": 3, "456": 7}', encoding="utf-8")
        with self._patch_path():
            result = _load_counts()
            self.assertEqual(result, {"123": 3, "456": 7})

    def test_load_counts_corrupted(self):
        """损坏文件返回空字典，不抛异常"""
        self.counts_path.write_text("not json", encoding="utf-8")
        with self._patch_path():
            self.assertEqual(_load_counts(), {})

    # ── _save_counts ─────────────────────────────────────────────

    def test_save_counts_normal(self):
        """正常写入"""
        with self._patch_path():
            _save_counts({"123": 5, "456": 2})
            self.assertTrue(self.counts_path.exists())
            data = json.loads(self.counts_path.read_text(encoding="utf-8"))
            self.assertEqual(data, {"123": 5, "456": 2})

    def test_save_counts_twice(self):
        """多次写入正确覆盖"""
        with self._patch_path():
            _save_counts({"123": 1})
            _save_counts({"123": 2})
            data = json.loads(self.counts_path.read_text(encoding="utf-8"))
            self.assertEqual(data["123"], 2)

    def test_save_counts_empty(self):
        """写入空字典"""
        with self._patch_path():
            _save_counts({})
            self.assertTrue(self.counts_path.exists())
            data = json.loads(self.counts_path.read_text(encoding="utf-8"))
            self.assertEqual(data, {})

    def test_save_counts_atomic_write(self):
        """验证原子写入（先写 .tmp 后 rename，清理 .tmp）"""
        with self._patch_path():
            self.assertFalse(self.counts_path.with_suffix(".tmp").exists())
            _save_counts({"123": 1})
            self.assertFalse(self.counts_path.with_suffix(".tmp").exists())


class TestAutoBlacklistIncrement(unittest.IsolatedAsyncioTestCase):
    """测试 increment_user_trigger"""

    def setUp(self):
        self.tmpdir = TemporaryDirectory()
        self.counts_path = Path(self.tmpdir.name) / "test_counts.json"

    def tearDown(self):
        self.tmpdir.cleanup()

    def _patch_path(self):
        return patch("utils.text.auto_blacklist.TRIGGER_COUNTS_PATH", self.counts_path)

    async def test_increment_first_time(self):
        """首次触发 +1 返回 1"""
        with self._patch_path():
            result = await increment_user_trigger(123)
            self.assertEqual(result, 1)

    async def test_increment_multiple_times(self):
        """多次触发累计正确"""
        with self._patch_path():
            r1 = await increment_user_trigger(123)
            r2 = await increment_user_trigger(123)
            r3 = await increment_user_trigger(123)
            self.assertEqual(r1, 1)
            self.assertEqual(r2, 2)
            self.assertEqual(r3, 3)

    async def test_increment_multiple_users(self):
        """不同用户计数互不干扰"""
        with self._patch_path():
            await increment_user_trigger(100)
            await increment_user_trigger(200)
            await increment_user_trigger(100)
            r1 = await increment_user_trigger(100)
            r2 = await increment_user_trigger(200)
            self.assertEqual(r1, 3)
            self.assertEqual(r2, 2)

    async def test_increment_persistence(self):
        """计数在多次调用间保持持久化"""
        with self._patch_path():
            await increment_user_trigger(999)
        with self._patch_path():
            result = await increment_user_trigger(999)
            self.assertEqual(result, 2)


class TestAutoBlacklistCheck(unittest.IsolatedAsyncioTestCase):
    """测试 check_and_blacklist"""

    def setUp(self):
        self.tmpdir = TemporaryDirectory()
        self.counts_path = Path(self.tmpdir.name) / "test_counts.json"
        self.counts_path.write_text('{"123": 5}', encoding="utf-8")

        # mock global_config (避免 _ConfigProxy 的 __setattr__ 限制)
        self.config_patcher = patch("utils.text.auto_blacklist.global_config")
        self.mock_config = self.config_patcher.start()
        self.mock_config.blacklist_user_ids = []

        # mock write_json_settings 和 reload_settings
        self.write_patcher = patch("utils.text.auto_blacklist.write_json_settings")
        self.mock_write = self.write_patcher.start()

        self.reload_patcher = patch("utils.text.auto_blacklist.reload_settings")
        self.mock_reload = self.reload_patcher.start()

    def tearDown(self):
        self.config_patcher.stop()
        self.write_patcher.stop()
        self.reload_patcher.stop()
        self.tmpdir.cleanup()

    def _patch_path(self):
        return patch("utils.text.auto_blacklist.TRIGGER_COUNTS_PATH", self.counts_path)

    async def test_below_threshold_no_action(self):
        """未达到阈值时不触发黑名单"""
        with self._patch_path():
            result = await check_and_blacklist(123, threshold=10, notify_message="您已被拉黑")
            self.assertEqual(result, "")
            self.mock_write.assert_not_called()
            self.mock_reload.assert_not_called()

    async def test_exact_threshold_triggers(self):
        """达到阈值时触发黑名单"""
        with self._patch_path():
            result = await check_and_blacklist(123, threshold=5, notify_message="您已被拉黑")
            self.assertEqual(result, "您已被拉黑")
            self.mock_write.assert_called_once_with({"blacklist_user_ids": [123]})
            self.mock_reload.assert_called_once()

    async def test_above_threshold_triggers(self):
        """超过阈值时触发黑名单"""
        self.counts_path.write_text('{"123": 7}', encoding="utf-8")
        with self._patch_path():
            await check_and_blacklist(123, threshold=5)
            self.mock_write.assert_called_once()

    async def test_silent_when_notify_empty(self):
        """通知消息留空时静默添加"""
        with self._patch_path():
            result = await check_and_blacklist(123, threshold=5, notify_message="")
            self.assertEqual(result, "")
            self.mock_write.assert_called_once()

    async def test_already_in_blacklist_skip(self):
        """已在黑名单中的用户不再重复添加，计数清零"""
        self.mock_config.blacklist_user_ids = [123]
        with self._patch_path():
            result = await check_and_blacklist(123, threshold=5)
            self.assertEqual(result, "")
            self.mock_write.assert_not_called()
            counts = _load_counts()
            self.assertNotIn("123", counts)

    async def test_count_cleared_after_blacklist(self):
        """加入黑名单后计数清零"""
        with self._patch_path():
            await check_and_blacklist(123, threshold=5)
            counts = _load_counts()
            self.assertNotIn("123", counts)

    async def test_reset_user_trigger(self):
        """reset_user_trigger 正确清零"""
        with self._patch_path():
            await reset_user_trigger(123)
            counts = _load_counts()
            self.assertNotIn("123", counts)

    async def test_concurrent_safety(self):
        """并发场景下计数不丢失"""
        import asyncio
        self.counts_path.write_text('{"123": 0}', encoding="utf-8")
        with self._patch_path():
            tasks = [increment_user_trigger(123) for _ in range(10)]
            results = await asyncio.gather(*tasks)
            self.assertEqual(results[-1], 10)
            self.assertEqual(_load_counts().get("123"), 10)


class TestAutoBlacklistEdgeCases(unittest.IsolatedAsyncioTestCase):
    """边界条件测试"""

    def setUp(self):
        self.tmpdir = TemporaryDirectory()
        self.counts_path = Path(self.tmpdir.name) / "test_counts.json"

        # mock global_config
        self.config_patcher = patch("utils.text.auto_blacklist.global_config")
        self.mock_config = self.config_patcher.start()
        self.mock_config.blacklist_user_ids = []

        self.write_patcher = patch("utils.text.auto_blacklist.write_json_settings")
        self.mock_write = self.write_patcher.start()

        self.reload_patcher = patch("utils.text.auto_blacklist.reload_settings")
        self.mock_reload = self.reload_patcher.start()

    def tearDown(self):
        self.config_patcher.stop()
        self.write_patcher.stop()
        self.reload_patcher.stop()
        self.tmpdir.cleanup()

    def _patch_path(self):
        return patch("utils.text.auto_blacklist.TRIGGER_COUNTS_PATH", self.counts_path)

    async def test_threshold_zero_always_trigger(self):
        """threshold=0 时 count>=0 即触发（验证 write 被调用）"""
        self.counts_path.write_text('{"1": 1}', encoding="utf-8")
        with self._patch_path():
            result = await check_and_blacklist(1, threshold=0)
            # notify_message="" 时静默返回 ""，但 write 应被调用
            self.assertEqual(result, "")
            self.mock_write.assert_called_once()

    async def test_large_user_id(self):
        """大数值 QQ 号正常处理"""
        large_id = 2 ** 31
        self.counts_path.write_text(json.dumps({str(large_id): 5}), encoding="utf-8")
        with self._patch_path():
            result = await check_and_blacklist(large_id, threshold=5)
            self.assertIsInstance(result, str)

    async def test_negative_user_id(self):
        """负数 user_id 防异常"""
        self.counts_path.write_text('{"-1": 5}', encoding="utf-8")
        with self._patch_path():
            result = await check_and_blacklist(-1, threshold=5)
            self.assertIsInstance(result, str)

    async def test_unknown_user_no_counts(self):
        """计数文件中不存在的用户不触发"""
        with self._patch_path():
            result = await check_and_blacklist(999, threshold=1)
            self.assertEqual(result, "")
            self.mock_write.assert_not_called()


if __name__ == "__main__":
    unittest.main()
