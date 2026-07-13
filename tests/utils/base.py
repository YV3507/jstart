#!/usr/bin/env python3
# tests/utils/base.py
"""
测试基类和公共辅助函数
"""
import sys
import asyncio
from pathlib import Path
from unittest.mock import MagicMock, AsyncMock
import unittest

# ---------- 确保项目根目录在 sys.path 中 ----------
PROJECT_ROOT = Path(__file__).parent.parent.parent.resolve()
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# ---------- 异步测试基类（兼容 Python 3.8+） ----------
class AsyncTestCase(unittest.IsolatedAsyncioTestCase):
    """支持 async/await 的测试用例基类"""
    pass
