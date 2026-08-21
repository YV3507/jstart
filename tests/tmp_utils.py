#!/usr/bin/env python3
# tests/tmp_utils.py
"""
测试临时目录工具。

沙箱 / 受限环境下的两类坑（Windows 实测）：
  1. 系统临时目录（tempfile 默认位置）的递归删除（shutil.rmtree）可能被拒绝
     （WinError 5），导致 tempfile.TemporaryDirectory 清理阶段抛 PermissionError；
  2. tempfile.mkdtemp 创建的目录在沙箱下**不可写入**（PermissionError 13），
     而手动 os.makedirs 创建的目录可正常读写。

因此本工具在工作区内手动创建一次性临时目录（workspace-write 权限下
读写删除均正常），跨平台一致（Linux CI 同样可用）。

用法：
    from tests.tmp_utils import workspace_tmpdir
    with workspace_tmpdir() as tmpdir:
        ...  # tmpdir 为字符串路径
"""

import contextlib
import shutil
import uuid
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# 工作区内测试临时根目录（已在 .gitignore 中忽略）
_TMP_ROOT = PROJECT_ROOT / "tests" / ".tmp"


@contextlib.contextmanager
def workspace_tmpdir(prefix: str = "oni_"):
    """在工作区内创建一次性临时目录，退出时尽力清理。

    Yields:
        临时目录路径（str）
    """
    _TMP_ROOT.mkdir(parents=True, exist_ok=True)
    # 手动创建唯一目录：不使用 tempfile.mkdtemp（沙箱下其目录不可写）
    path = _TMP_ROOT / f"{prefix}{uuid.uuid4().hex[:12]}"
    path.mkdir(parents=True, exist_ok=False)
    try:
        yield str(path)
    finally:
        shutil.rmtree(path, ignore_errors=True)
