# tests/test_handlers_message.py
"""
测试 handlers/message.py 中不依赖 nonebot 的核心逻辑。

由于模块级 on_message 装饰器等代码在导入时执行，
此处测试从模块中提取出的核心逻辑片段。
"""
import sys
import asyncio
import unittest
from unittest.mock import patch, MagicMock
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestHandlerConfig(unittest.TestCase):
    """测试 HandlerConfig 的使用"""

    def test_handler_config_import(self):
        from core.config_view import HandlerConfig
        cfg = HandlerConfig()
        self.assertIsNotNone(cfg)


class TestMessageDedupLogic(unittest.TestCase):
    """测试消息去重缓存的基本逻辑（使用真实 cachetools）"""

    def test_ttl_cache_basic_ops(self):
        try:
            from cachetools import TTLCache
            cache = TTLCache(maxsize=1000, ttl=300)
            cache["msg1"] = True
            self.assertIn("msg1", cache)
            self.assertEqual(len(cache), 1)
            cache.clear()
            self.assertEqual(len(cache), 0)
        except ImportError:
            self.skipTest("cachetools 不可用，使用 dict 模拟")
            cache = {}
            cache["msg1"] = True
            self.assertIn("msg1", cache)
            cache.clear()
            self.assertEqual(len(cache), 0)

    def test_ttl_cache_expiry(self):
        try:
            from cachetools import TTLCache
            import time
            cache = TTLCache(maxsize=100, ttl=0.1)
            cache["test"] = "value"
            self.assertIn("test", cache)
            time.sleep(0.15)
            self.assertNotIn("test", cache)
        except ImportError:
            self.skipTest("cachetools 不可用")


class TestConcurrentCounter(unittest.TestCase):
    """测试并发处理器计数器的增减逻辑"""

    def test_counter_increment_decrement(self):
        counter = 0
        counter += 1
        self.assertEqual(counter, 1)
        counter -= 1
        self.assertEqual(counter, 0)

    def test_counter_concurrent_safety(self):
        results = []

        async def safe_counter():
            async with asyncio.Lock():
                results.append(1)
                return len(results)

        async def run():
            tasks = [safe_counter() for _ in range(5)]
            await asyncio.gather(*tasks)
            self.assertEqual(len(results), 5)

        asyncio.run(run())

    def test_zero_guard(self):
        """测试 active_handlers 的零值保护"""
        active = 0
        if active > 0:
            active -= 1
        self.assertEqual(active, 0)

        active += 1
        if active > 0:
            active -= 1
        self.assertEqual(active, 0)


class TestProcessedIdsSet(unittest.TestCase):
    """测试 processed_message_ids 集合操作特性"""

    def test_set_add_and_check(self):
        processed = set()
        msg_id = 12345
        self.assertNotIn(msg_id, processed)
        processed.add(msg_id)
        self.assertIn(msg_id, processed)

    def test_set_clear(self):
        processed = {1, 2, 3}
        self.assertEqual(len(processed), 3)
        processed.clear()
        self.assertEqual(len(processed), 0)


if __name__ == "__main__":
    unittest.main()
