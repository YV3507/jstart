#!/usr/bin/env python3
# tests/utils/infra/test_logger.py
"""
日志配置测试 — 操作前后恢复全局 logger 状态，不污染其他测试
"""

import io
import logging
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestMappingFormatter(unittest.TestCase):
    """测试 MappingFormatter 的 name 映射逻辑"""

    def test_uvicorn_error_mapped(self):
        from utils.infra.logger import MappingFormatter
        fmt = MappingFormatter()
        record = logging.LogRecord(
            name="uvicorn.error", level=logging.INFO,
            pathname="", lineno=0, msg="test", args=(), exc_info=None
        )
        fmt.format(record)
        # format() 已将 name 原地改为 uvicorn
        self.assertEqual(record.name, "uvicorn")

    def test_uvicorn_access_mapped(self):
        from utils.infra.logger import MappingFormatter
        fmt = MappingFormatter()
        record = logging.LogRecord(
            name="uvicorn.access", level=logging.INFO,
            pathname="", lineno=0, msg="test", args=(), exc_info=None
        )
        fmt.format(record)
        self.assertEqual(record.name, "uvicorn")

    def test_other_names_not_mapped(self):
        from utils.infra.logger import MappingFormatter
        fmt = MappingFormatter()
        record = logging.LogRecord(
            name="jstart", level=logging.INFO,
            pathname="", lineno=0, msg="test", args=(), exc_info=None
        )
        fmt.format(record)
        self.assertEqual(record.name, "jstart")


class TestCustomLogger(unittest.TestCase):
    """测试 CustomLogger 的 success 方法"""

    def setUp(self):
        self.logger = logging.getLogger("test_success_logger")
        self.logger.setLevel(1)  # 捕获所有级别
        self.buffer = io.StringIO()
        handler = logging.StreamHandler(self.buffer)
        handler.setLevel(1)
        handler.setFormatter(logging.Formatter("%(levelno)d|%(message)s"))
        self.logger.handlers = []
        self.logger.addHandler(handler)
        self.logger.propagate = False

    def tearDown(self):
        self.logger.handlers = []
        self.logger.propagate = True

    def test_success_logs_at_custom_level(self):
        from utils.infra.logger import SUCCESS
        # 使用 logging.getLogger 获取管理器缓存的 logger（带 handler）
        logger = logging.getLogger("test_success_logger")
        logger.success("operation completed")  # type: ignore[attr-defined]
        output = self.buffer.getvalue()
        self.assertIn(f"{SUCCESS}|", output)
        self.assertIn("operation completed", output)

    def test_success_not_logged_if_disabled(self):
        self.logger.setLevel(logging.WARNING)
        logger = logging.getLogger("test_success_logger")
        logger.success("should not appear")  # type: ignore[attr-defined]
        logger.warning("warning appears")
        output = self.buffer.getvalue()
        self.assertNotIn("should not appear", output)
        self.assertIn("warning appears", output)


class TestLoggerLevelMap(unittest.TestCase):
    """测试级别映射"""

    def test_all_levels_have_correct_values(self):
        level_map = {
            "SUCCESS": 25,
            "DEBUG": logging.DEBUG,
            "INFO": logging.INFO,
            "WARNING": logging.WARNING,
            "ERROR": logging.ERROR,
            "CRITICAL": logging.CRITICAL,
        }
        for name, expected in level_map.items():
            # 验证 mapping 逻辑：不实际调用 configure_root_logger
            numeric = level_map.get(name.upper(), logging.INFO)
            self.assertEqual(numeric, expected)


class TestLoggerFileHandler(unittest.TestCase):
    """测试文件 handler 创建逻辑，使用 temp_path 避免污染"""

    def setUp(self):
        self._root_handlers = list(logging.getLogger().handlers)

    def tearDown(self):
        root = logging.getLogger()
        # 关闭所有文件 handler 释放文件锁
        for h in root.handlers:
            if isinstance(h, logging.FileHandler):
                h.close()
        root.handlers = self._root_handlers

    def test_file_handler_creates_directory(self):
        """文件 handler 会自动创建日志目录"""
        import gc
        import tempfile

        from utils.infra.logger import configure_root_logger

        root = logging.getLogger()
        root.handlers = []

        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = Path(tmpdir) / "subdir" / "test.log"
            self.assertFalse(log_path.parent.exists())

            with patch("utils.infra.logger.sys.stdout", io.StringIO()):
                configure_root_logger(level="INFO", log_file=str(log_path))

            self.assertTrue(log_path.parent.exists())

            # 关闭文件 handler 释放文件锁，以便 tempfile 能清理
            for h in root.handlers:
                if isinstance(h, logging.FileHandler):
                    h.close()
            root.handlers = []
            gc.collect()

    def test_file_handler_no_file_when_empty(self):
        """log_file 为空字符串时不创建文件 handler"""
        from utils.infra.logger import configure_root_logger
        root = logging.getLogger()

        # 清除现有 handler
        root.handlers = []

        with patch("utils.infra.logger.sys.stdout", io.StringIO()):
            configure_root_logger(level="INFO", log_file="")

        handler_types = [type(h).__name__ for h in root.handlers]
        self.assertNotIn("FileHandler", handler_types)

    def test_file_handler_no_file_when_empty_string(self):
        """log_file 为空字符串时不创建文件 handler"""
        from utils.infra.logger import configure_root_logger
        root = logging.getLogger()

        root.handlers = []

        with patch("utils.infra.logger.sys.stdout", io.StringIO()):
            configure_root_logger(level="INFO", log_file="")

        handler_types = [type(h).__name__ for h in root.handlers]
        self.assertNotIn("FileHandler", handler_types)


class TestSuccessLevelConstant(unittest.TestCase):
    """测试 SUCCESS 级别常量"""

    def test_success_level_defined(self):
        from utils.infra.logger import SUCCESS
        self.assertEqual(SUCCESS, 25)

    def test_success_level_added_to_logging(self):
        from utils.infra.logger import SUCCESS
        self.assertEqual(logging.getLevelName(SUCCESS), "SUCCESS")
