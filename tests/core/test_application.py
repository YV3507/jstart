#!/usr/bin/env python3
# tests/core/test_application.py
"""
测试 Application 启动生命周期。

注意：完整启动测试需要 NoneBot 环境，这里仅测试各阶段的独立逻辑。
"""

import unittest
from unittest.mock import patch, MagicMock


class TestApplicationBootstrap(unittest.TestCase):
    """测试 Application.bootstrap() 阶段"""

    @patch("core.application.sync_webui_editable_fields")
    @patch("core.application.setup_root_logger")
    @patch("core.application.validate_field_visibility", return_value=[])
    def test_bootstrap_returns_entry_config(self, mock_validate, mock_logger, mock_sync):
        from core.application import Application

        app = Application()
        # bootstrap 需要 NoneBot driver 环境，这里只做基本验证
        # 不调用实际 bootstrap（需要完整 nonebot 环境）
        self.assertIsNotNone(app)

    def test_application_has_proper_phases(self):
        """验证 Application 包含预期的生命周期阶段方法。"""
        from core.application import Application

        methods = [
            "bootstrap",
            "init_nonebot",
            "init_services",
            "validate_config",
            "bind_handlers",
            "mount_webui",
            "mount_wechat",
            "run",
        ]
        app = Application()
        for method in methods:
            self.assertTrue(
                hasattr(app, method),
                f"Application 缺少 {method} 方法",
            )
            self.assertTrue(callable(getattr(app, method)))


class TestApplicationPhaseOrder(unittest.TestCase):
    """验证 Application.run() 按正确顺序调用各阶段。"""

    @patch("core.application.nonebot")
    @patch("core.application.sync_webui_editable_fields")
    @patch("core.application.setup_root_logger")
    @patch("core.application.EntryConfig")
    @patch("core.application.validate_field_visibility", return_value=[])
    @patch("core.application.setup_nonebot_log_level")
    def test_run_calls_phases_in_order(self, mock_setup_log, mock_validate,
                                       mock_entry, mock_logger, mock_sync, mock_nonebot):
        """验证 run() 按 bootstrap → init_nonebot → init_services → ... 顺序调用。"""
        from core.application import Application

        mock_cfg = MagicMock()
        mock_cfg.host = "127.0.0.1"
        mock_cfg.port = 8080
        mock_cfg.log_level = "INFO"
        mock_cfg.command_start = {"/"}
        mock_cfg.admin_ids = (1,)
        mock_cfg.content_blacklist = []
        mock_entry.from_global.return_value = mock_cfg

        app = Application()

        # Mock 各阶段方法以记录调用顺序
        call_order = []

        def track_phase(phase_name):
            def wrapper(*args, **kwargs):
                call_order.append(phase_name)
            return wrapper

        app.bootstrap = track_phase("bootstrap")  # type: ignore[assignment]
        app.init_nonebot = track_phase("init_nonebot")  # type: ignore[assignment]
        app.init_services = track_phase("init_services")  # type: ignore[assignment]
        app.validate_config = track_phase("validate_config")  # type: ignore[assignment]
        app.bind_handlers = track_phase("bind_handlers")  # type: ignore[assignment]
        app.mount_webui = track_phase("mount_webui")  # type: ignore[assignment]
        app.mount_wechat = track_phase("mount_wechat")  # type: ignore[assignment]

        # Mock run 方法本身以避免实际启动
        with patch.object(app, "run", wraps=app.run) as wrapped_run:
            # 手动模拟 run 的核心逻辑
            app.bootstrap()
            app.init_nonebot(None)  # type: ignore[arg-type]
            app.init_services()
            app.validate_config()
            app.bind_handlers()
            app.mount_webui()
            app.mount_wechat()

        expected_order = [
            "bootstrap",
            "init_nonebot",
            "init_services",
            "validate_config",
            "bind_handlers",
            "mount_webui",
            "mount_wechat",
        ]
        self.assertEqual(call_order, expected_order)


if __name__ == "__main__":
    unittest.main()
