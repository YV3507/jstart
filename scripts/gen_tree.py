#!/usr/bin/env python3
# scripts/gen_tree.py
"""
生成项目结构树，自动读取 .gitignore 排除规则。

用法:
    python scripts/gen_tree.py                          # 打印到终端
    python scripts/gen_tree.py > project_structure.txt  # 输出到文件
    python scripts/gen_tree.py /path/to/project         # 指定路径
"""

import fnmatch
import os
import sys


def parse_gitignore(path: str) -> list[tuple[str, bool, bool]]:
    """
    解析 .gitignore，返回 (pattern, is_dir_only, is_negation) 列表。

    支持的功能：
      - 注释 (#) 与空行跳过
      - 行尾空格去除
      - 尾随 / 标记目录模式
      - 前导 ! 取反
      - 前导 / 锚定到根目录
      - ** 多级通配
    """
    rules = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue

                is_negation = line.startswith("!")
                if is_negation:
                    line = line[1:]

                is_dir_only = line.endswith("/")
                if is_dir_only:
                    line = line.rstrip("/")

                # 如果模式中有路径分隔符，直接从根匹配；否则 basename 匹配
                rules.append((line, is_dir_only, is_negation))
    except FileNotFoundError:
        pass
    return rules


def matches(pattern: str, rel_path: str, is_dir: bool) -> bool:
    """判断 rel_path 是否匹配 gitignore 模式。"""
    # 目录模式只匹配目录
    if pattern.endswith("/"):
        if not is_dir:
            return False
        pattern = pattern[:-1]

    # 处理 ** 通配符：展开成两层 fnmatch
    if "**" in pattern:
        # 简单处理：** 匹配任意中间路径
        parts = pattern.split("**")
        if len(parts) == 2:
            left, right = parts
            if rel_path.startswith(left) and rel_path.endswith(right):
                return True
        return False

    # 锚定模式（以 / 开头）—— 必须前缀匹配
    anchored = pattern.startswith("/")
    if anchored:
        pattern = pattern[1:]

    if "/" in pattern:
        # 包含路径分隔符：从任意位置匹配路径
        if anchored:
            return fnmatch.fnmatch(rel_path, pattern)
        # 不锚定：匹配路径的任意后缀
        return fnmatch.fnmatch(rel_path, pattern) or (
            "/" + pattern in rel_path and fnmatch.fnmatch(
                rel_path[rel_path.rfind("/") + 1:], pattern
            )
        )
    else:
        # 纯文件名/目录名模式：匹配 basename
        basename = os.path.basename(rel_path)
        return fnmatch.fnmatch(basename, pattern)


def build_excluder(gitignore_path: str):
    """根据 .gitignore 构建排除判定函数。"""
    rules = parse_gitignore(gitignore_path)

    def should_exclude(rel_path: str, is_dir: bool) -> bool:
        # 始终排除 .git（git 隐式忽略，不出现在 .gitignore 中）
        if rel_path == ".git" or rel_path.startswith(".git/"):
            return True
        if not rules:
            return False
        excluded = False
        for pattern, is_dir_only, is_negation in rules:
            if is_dir_only and not is_dir:
                continue
            if matches(pattern, rel_path, is_dir):
                excluded = not is_negation
        return excluded

    return should_exclude


def gen_tree(root: str, should_exclude, project_root: str = "", prefix: str = "") -> list[str]:
    """
    递归生成树结构。

    root — 当前扫描的目录
    project_root — 项目根目录（固定），用于计算相对路径匹配 .gitignore
    """
    lines = []
    try:
        entries = sorted(os.listdir(root))
    except PermissionError:
        return lines

    # 先过滤再排序
    filtered = []
    for name in entries:
        path = os.path.join(root, name)
        is_dir = os.path.isdir(path)
        if project_root:
            rel_path = os.path.relpath(path, project_root).replace("\\", "/")
        else:
            rel_path = name
        if not should_exclude(rel_path, is_dir):
            filtered.append((name, is_dir))

    for i, (name, is_dir) in enumerate(filtered):
        is_last = i == len(filtered) - 1
        connector = "└── " if is_last else "├── "
        lines.append(prefix + connector + name)
        if is_dir:
            path = os.path.join(root, name)
            extension = "    " if is_last else "│   "
            lines.extend(gen_tree(path, should_exclude, project_root, prefix + extension))
    return lines


if __name__ == "__main__":
    root = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
    if not os.path.isdir(root):
        root = os.path.dirname(os.path.abspath(__file__))
        root = os.path.dirname(root)

    gitignore_path = os.path.join(root, ".gitignore")
    if os.path.exists(gitignore_path):
        exclude_fn = build_excluder(gitignore_path)
    else:
        # 没有 .gitignore 时的保守后备规则
        _FALLBACK_EXCLUDE = {
            ".venv", "__pycache__", ".ruff_cache", ".pytest_cache",
            ".benchmarks", ".git", ".idea", "node_modules", ".mypy_cache",
        }

        def exclude_fn(rel_path, is_dir):
            name = rel_path.rstrip("/").split("/")[-1]
            return name in _FALLBACK_EXCLUDE

    project_name = os.path.basename(root)
    print(f"{project_name}/")
    for line in gen_tree(root, exclude_fn, project_root=root):
        print(line)
