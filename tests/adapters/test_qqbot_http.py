# tests/adapters/test_qqbot_http.py
"""QQBot 共享 HTTP 客户端工厂的回归测试。

httpx 的默认超时是 5 秒且随版本变化，工厂必须把四个维度显式写死，
否则上传类请求会在默认值收紧后静默变慢/失败。
"""

from __future__ import annotations

import unittest

from adapters.qqbot._http import make_client


class TestQQBotHttpClient(unittest.IsolatedAsyncioTestCase):
    async def test_timeouts_are_explicit(self) -> None:
        client = make_client()
        try:
            timeout = client.timeout
            self.assertEqual(timeout.connect, 10.0)
            self.assertEqual(timeout.read, 30.0)
            self.assertEqual(timeout.write, 60.0)
            self.assertEqual(timeout.pool, 10.0)
        finally:
            await client.aclose()

    async def test_each_call_returns_independent_client(self) -> None:
        first = make_client()
        second = make_client()
        try:
            self.assertIsNot(first, second)
        finally:
            await first.aclose()
            await second.aclose()
