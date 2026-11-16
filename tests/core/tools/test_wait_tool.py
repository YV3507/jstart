# tests/core/tools/test_wait_tool.py
"""wait 工具测试：等待上限强制、返回结构、异常参数。"""

import json
import unittest
from unittest.mock import AsyncMock, patch

from core.tools.wait import WaitTool


class TestWaitTool(unittest.IsolatedAsyncioTestCase):
    async def test_waits_requested_seconds(self):
        with (
            patch("core.tools.wait._max_wait_seconds", return_value=30.0),
            patch("core.tools.wait.asyncio.sleep", new=AsyncMock()) as sleep_mock,
        ):
            result = json.loads(await WaitTool().execute(seconds=3.5))
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], "waited")
        self.assertEqual(result["waited_ms"], 3500)
        sleep_mock.assert_awaited_once_with(3.5)

    async def test_wait_clamped_to_config_max(self):
        with (
            patch("core.tools.wait._max_wait_seconds", return_value=2.0),
            patch("core.tools.wait.asyncio.sleep", new=AsyncMock()) as sleep_mock,
        ):
            result = json.loads(await WaitTool().execute(seconds=10))
        self.assertEqual(result["waited_ms"], 2000)
        sleep_mock.assert_awaited_once_with(2.0)

    async def test_zero_or_negative_wait_does_not_sleep(self):
        with (
            patch("core.tools.wait._max_wait_seconds", return_value=30.0),
            patch("core.tools.wait.asyncio.sleep", new=AsyncMock()) as sleep_mock,
        ):
            result = json.loads(await WaitTool().execute(seconds=-5))
        self.assertEqual(result["waited_ms"], 0)
        sleep_mock.assert_not_awaited()

    async def test_invalid_seconds_returns_bad_argument(self):
        result = json.loads(await WaitTool().execute(seconds="abc"))
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "bad_argument")

    def test_tool_metadata(self):
        self.assertEqual(WaitTool.name, "wait")
        self.assertFalse(WaitTool.enable_rtk)
        self.assertIn("seconds", WaitTool.parameters["properties"])
        self.assertNotIn("human_like", WaitTool.parameters["properties"])


if __name__ == "__main__":
    unittest.main()
