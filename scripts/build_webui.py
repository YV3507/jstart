#!/usr/bin/env python3
# scripts/build_webui.py
"""
构建 WebUI 前端并复制产物到后端托管的静态目录（替代手动 4 条命令，跨平台）。

流程：检查 Node 版本 → npm install → npm run build → 复制 webui-frontend/dist/* 到 webui/static/

用法：
    python scripts/build_webui.py            # 完整构建
    python scripts/build_webui.py --skip-install   # 跳过 npm install（依赖已装时）

要求：Node.js >= 20.19（Vite 8 要求）。仅使用 Python 标准库。
"""

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "webui-frontend"
DIST = FRONTEND / "dist"
STATIC = ROOT / "webui" / "static"
MIN_NODE = (20, 19)


def parse_node_version(output: str) -> tuple:
    """'v20.19.0' -> (20, 19)"""
    version = output.strip().lstrip("v")
    parts = version.split(".")
    try:
        return (int(parts[0]), int(parts[1]))
    except (IndexError, ValueError):
        return (0, 0)


def check_node() -> str | None:
    """检查 Node.js 是否可用且版本 >= 20.19（Vite 8 要求）。

    Returns:
        node 可执行文件路径，不满足要求时返回 None
    """
    node = shutil.which("node")
    if not node:
        print("错误：未找到 Node.js。请先安装 Node.js >= 20.19：https://nodejs.org/")
        return None
    try:
        out = subprocess.run([node, "--version"], capture_output=True, text=True, check=True)
        major, minor = parse_node_version(out.stdout)
    except (subprocess.CalledProcessError, OSError):
        print("错误：无法执行 node --version。")
        return None
    if (major, minor) < MIN_NODE:
        print(f"错误：Node.js 版本过低（{major}.{minor}），Vite 8 要求 >= 20.19。请升级后重试。")
        return None
    print(f"✓ Node.js {major}.{minor}（>= 20.19）")
    return node


def run_npm(npm: str, cwd: Path, *args: str) -> bool:
    """在指定目录执行 npm 命令。

    Args:
        npm: npm 可执行文件路径
        cwd: 命令工作目录
        *args: 传给 npm 的参数

    Returns:
        True 表示执行成功
    """
    print(f"\n> npm {' '.join(args)}（在 {cwd.name}/ 目录）")
    try:
        subprocess.run([npm, *args], cwd=cwd, check=True)
        return True
    except subprocess.CalledProcessError:
        print(f"错误：npm {' '.join(args)} 失败。请检查上方输出。")
        return False


def copy_dist() -> bool:
    """复制 webui-frontend/dist/ 下所有产物到 webui/static/（先清空同名目录）。

    Returns:
        True 表示复制成功
    """
    if not DIST.exists():
        print(f"错误：构建产物目录 {DIST} 不存在（构建可能未成功）。")
        return False
    STATIC.mkdir(parents=True, exist_ok=True)
    for item in DIST.iterdir():
        dst = STATIC / item.name
        if item.is_dir():
            shutil.rmtree(dst, ignore_errors=True)
            shutil.copytree(item, dst)
        else:
            shutil.copy2(item, dst)
    print(f"✓ 构建产物已复制到 {STATIC}")
    return True


def main() -> int:
    """构建 WebUI 前端（可选 --skip-install）并复制产物到 webui/static/。

    Returns:
        0 表示成功，1 表示失败
    """
    parser = argparse.ArgumentParser(description="构建 WebUI 前端并复制到 webui/static/")
    parser.add_argument("--skip-install", action="store_true", help="跳过 npm install（依赖已安装时）")
    args = parser.parse_args()

    if not (FRONTEND / "package.json").exists():
        print(f"错误：未找到 {FRONTEND / 'package.json'}，请确认在项目根目录运行。")
        return 1

    node = check_node()
    if not node:
        return 1

    npm = shutil.which("npm")
    if not npm:
        print("错误：未找到 npm。请确认 Node.js 安装完整。")
        return 1

    if not args.skip_install and not run_npm(npm, FRONTEND, "install"):
        return 1
    if not run_npm(npm, FRONTEND, "run", "build"):
        return 1
    if not copy_dist():
        return 1

    print("\n构建完成。重启机器人（python bot.py）后访问 http://<服务器IP>:8080/webui 即可看到登录页。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
