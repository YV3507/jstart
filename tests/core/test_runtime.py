#!/usr/bin/env python3
# tests/core/test_runtime.py
"""测试 NoneBotRuntime 生命周期钩子（on_startup / on_shutdown 的暂存与注册）。"""

import asyncio
import unittest
from unittest.mock import MagicMock, patch


class TestNoneBotRuntimeLifecycleHooks(unittest.TestCase):
    """生命周期钩子注册逻辑。

    与 on_startup 相同的语义：init() 之前调用时暂存到列表，init() 时统一注册到
    driver；init() 之后调用时直接注册到 driver。
    """

    def test_on_startup_before_init_is_stored(self):
        from core.runtime import NoneBotRuntime

        rt = NoneBotRuntime()

        async def cb():
            pass

        rt.on_startup(cb)
        self.assertEqual(len(rt._startup_hooks), 1)
        self.assertIs(rt._startup_hooks[0], cb)

    def test_on_shutdown_before_init_is_stored(self):
        from core.runtime import NoneBotRuntime

        rt = NoneBotRuntime()

        async def cb():
            pass

        rt.on_shutdown(cb)
        self.assertEqual(len(rt._shutdown_hooks), 1)
        self.assertIs(rt._shutdown_hooks[0], cb)

    def test_on_shutdown_after_init_registers_driver(self):
        from core.runtime import NoneBotRuntime

        rt = NoneBotRuntime()
        mock_driver = MagicMock()
        rt.driver = mock_driver

        async def cb():
            pass

        rt.on_shutdown(cb)
        mock_driver.on_shutdown.assert_called_once()

    def test_init_registers_stored_shutdown_hooks(self):
        from core.runtime import NoneBotRuntime

        rt = NoneBotRuntime()
        called = []

        async def cb():
            called.append(1)

        rt.on_shutdown(cb)

        mock_driver = MagicMock()
        cfg = MagicMock()
        cfg.host = "127.0.0.1"
        cfg.port = 8080
        cfg.log_level = "INFO"
        cfg.command_start = {"/"}
        with (
            patch("nonebot.init"),
            patch("nonebot.get_driver", return_value=mock_driver),
            patch("core.runtime.setup_nonebot_log_level"),
            patch("core.runtime.loguru_logger.add"),
            patch("core.runtime.ONEBOT_V11_ADAPTER"),
        ):
            rt.init(cfg)

        # 暂存的关闭钩子在 init 时被注册到 driver.on_shutdown 并执行
        registered = mock_driver.on_shutdown.call_args[0][0]
        asyncio.run(registered())
        self.assertEqual(called, [1])
        self.assertEqual(rt._shutdown_hooks, [])


if __name__ == "__main__":
    unittest.main()
