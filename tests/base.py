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
PROJECT_ROOT = Path(__file__).parent.parent.resolve()
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# ---------- 异步测试基类（兼容 Python 3.8+） ----------
class AsyncTestCase(unittest.IsolatedAsyncioTestCase):
    """支持 async/await 的测试用例基类"""
    pass

# ---------- 常用 Mock 工具 ----------
def create_autospec_async_mock(spec_class, **kwargs):
    """
    创建一个支持异步方法的自动规格 Mock 对象。
    用法：mock_bot = create_autospec_async_mock(Bot, get_login_info=AsyncMock(return_value={"nickname": "test"}))
    """
    mock = MagicMock(spec=spec_class, **kwargs)
    for name, value in kwargs.items():
        setattr(mock, name, value)
    return mock

def async_return(value):
    """返回一个异步可等待的结果"""
    f = asyncio.Future()
    f.set_result(value)
    return f

def async_exception(exc):
    """返回一个异步抛出的异常"""
    f = asyncio.Future()
    f.set_exception(exc)
    return f