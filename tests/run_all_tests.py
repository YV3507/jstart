#!/usr/bin/env python3
# tests/utils/run_all_tests.py
"""
统一测试运行器
- 自动发现当前目录下所有 test_*.py 脚本
- 使用子进程隔离运行，互不影响
- 打印每个测试的简要输出和耗时
- 返回汇总统计，全部通过则退出码为 0，否则为 1
"""

import os
import sys
import subprocess
import time
from pathlib import Path

# 颜色定义（支持 ANSI 的终端）
GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
RESET = "\033[0m"

def discover_test_files(directory: Path):
    """返回所有 test_*.py 文件的排序列表（递归，含子目录）"""
    return sorted(directory.rglob("test_*.py"))

def run_test_script(script_path: Path, timeout: int = 120):
    """
    执行单个测试脚本
    返回: (成功标志, 输出文本, 运行耗时秒数)
    """
    start = time.time()
    try:
        # 使用当前 Python 解释器运行脚本，捕获标准输出和标准错误
        result = subprocess.run(
            [sys.executable, str(script_path)],
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=script_path.parent,          # 保证脚本内相对路径正确
            env=os.environ.copy()
        )
        success = (result.returncode == 0)
        stdout = result.stdout
        if result.stderr:
            stdout += "\n[STDERR]:\n" + result.stderr
    except subprocess.TimeoutExpired as e:
        success = False
        stdout = f"测试超时 (>{e.timeout}秒)"
    except Exception as e:
        success = False
        stdout = f"运行异常: {e}"
    elapsed = time.time() - start
    return success, stdout, elapsed

def main():
    test_dir = Path(__file__).parent
    test_files = discover_test_files(test_dir)

    if not test_files:
        print(f"{YELLOW}⚠️  未发现任何 test_*.py 测试脚本。请确认文件命名正确。{RESET}")
        return 0

    print(f"{YELLOW}🔍 发现 {len(test_files)} 个测试脚本:\n")
    results = []

    for script in test_files:
        print(f"{YELLOW}>>> 正在运行: {script.name}{RESET}")
        success, output, elapsed = run_test_script(script)
        status = f"{GREEN}✅ 通过{RESET}" if success else f"{RED}❌ 失败{RESET}"
        print(f"{status} 耗时 {elapsed:.2f}s")
        if output:
            # 限制输出长度，避免刷屏
            short_output = output.strip()
            if len(short_output) > 800:
                short_output = short_output[:800] + f"\n{RESET}[输出过长，已截断]"
            print(short_output)
        print("-" * 60)
        results.append((script.name, success, elapsed))

    # 汇总报告
    print("\n" + "=" * 60)
    total = len(results)
    passed = sum(1 for _, succ, _ in results if succ)
    failed = total - passed

    print(f"{GREEN}✅ 通过: {passed}{RESET}  {RED}❌ 失败: {failed}{RESET}  总计: {total}")
    if failed > 0:
        print(f"\n{RED}📋 失败列表:{RESET}")
        for name, succ, _ in results:
            if not succ:
                print(f"   - {name}")
        return 1
    else:
        print(f"\n{GREEN}🎉 所有测试均通过！{RESET}")
        return 0

if __name__ == "__main__":
    sys.exit(main())