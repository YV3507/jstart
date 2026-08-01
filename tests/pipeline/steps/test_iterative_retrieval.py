"""
测试多轮迭代式记忆检索 (P2-4)

验证：
  - LLM 返回"充分"时停止迭代
  - LLM 返回"不充分"时继续迭代
  - 达到最大轮数后停止
  - 辅助函数的边界情况
"""

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))



class TestIterativeUtils(unittest.TestCase):
    """测试迭代检索辅助函数"""
