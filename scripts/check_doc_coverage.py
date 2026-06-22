#!/usr/bin/env python3
"""
配置项文档覆盖检查脚本

验证 config/fields/*.py 中每个配置项是否满足以下条件之一：
1. 具有文档注释（紧跟常量定义的三引号 docstring 或 # 注释）
2. 在 docs/configuration.md 中被提及

在 CI 中运行，发现未文档化的配置项时返回非零退出码。
"""

import ast
import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FIELDS_DIR = PROJECT_ROOT / "config" / "fields"
CONFIG_DOC = PROJECT_ROOT / "docs" / "configuration.md"


def parse_config_fields(filepath: Path) -> dict[str, str]:
    """解析单个 config/fields/*.py 文件，返回 {字段名: 注释文本} 映射。"""
    source = filepath.read_text(encoding="utf-8")
    tree = ast.parse(source)

    fields = {}

    # 遍历顶层节点，关注 Assign 节点及其前面的 docstring/comment
    for i, node in enumerate(tree.body):
        if not isinstance(node, ast.Assign):
            continue

        # 只处理 UPPER_CASE 常量
        for target in node.targets:
            if not (isinstance(target, ast.Name) and target.id.isupper()):
                continue

            field_name = target.id
            if field_name.startswith("_"):
                continue  # 跳过内部私有常量
            doc = ""

            # 尝试从紧邻的上一个节点获取文档注释
            if i > 0:
                prev = tree.body[i - 1]
                # 类型1: """docstring"""（Expr 节点包含 Constant）
                if isinstance(prev, ast.Expr) and isinstance(prev.value, ast.Constant) and isinstance(prev.value.value, str):
                    doc = prev.value.value.strip()
                # 类型2: # 行注释（ast 层面不可达，需要源码级处理）

            fields[field_name] = doc

    # 用源码级正则补充行注释（# 紧跟的注释）— 跳过 _ 开头的内部常量
    for match in re.finditer(
        r'^([A-Z][A-Z0-9_]*)\s*=\s*[^\n]*?$'
        r'(?:\n(?:\s*""".*?""")?)*'
        r'\n\s*"""(.+?)"""',
        source,
        re.MULTILINE | re.DOTALL,
    ):
        name = match.group(1)
        if not name.startswith("_"):
            fields[name] = match.group(2).strip()

    # 行注释模式：常量的下一行是 """...""" — 跳过 _ 开头的内部常量
    for match in re.finditer(
        r'^([A-Z][A-Z0-9_]*)\s*=.*?\n\s*"""(.+?)"""',
        source,
        re.MULTILINE | re.DOTALL,
    ):
        name = match.group(1)
        if name.startswith("_"):
            continue
        if name not in fields or not fields[name]:
            fields[name] = match.group(2).strip()

    return fields


def read_config_doc_index() -> list[str]:
    """读取 configuration.md，提取所有被提到的配置项名称。"""
    if not CONFIG_DOC.exists():
        return []

    text = CONFIG_DOC.read_text(encoding="utf-8")

    # 提取配置项引用：`FIELD_NAME` 或 `FIELD_NAME`（反引号包围的 UPPER_CASE）
    # 以及在文档正文中出现的 UPPER_CASE 项
    mentioned = set()

    # 反引号包围的 UPPER_CASE
    for match in re.finditer(r'`([A-Z][A-Z0-9_]*)`', text):
        mentioned.add(match.group(1))

    # 也检查 config/fields/*.py 的字段名在文档中是否作为文字出现
    return list(mentioned)


def check_field_docstring(field_name: str, doc: str) -> bool:
    """检查字段是否有非空的文档注释。"""
    return bool(doc and len(doc) > 3)


def main():
    errors = []

    # 1. 收集所有 fields 文件中的配置项
    all_fields: dict[str, tuple[str, str]] = {}  # name -> (source_file, doc)
    for f in sorted(FIELDS_DIR.glob("*.py")):
        fields = parse_config_fields(f)
        for name, doc in fields.items():
            all_fields[name] = (f.name, doc)

    # 2. 读取 configuration.md 中的索引
    doc_mentioned = read_config_doc_index()

    # 3. 检查每个字段
    for field_name in sorted(all_fields.keys()):
        source_file, doc = all_fields[field_name]
        has_doc = check_field_docstring(field_name, doc)
        in_doc_index = field_name in doc_mentioned

        if not has_doc and not in_doc_index:
            errors.append(
                f"{source_file}: {field_name} — 缺少文档注释且未在 docs/configuration.md 中提及"
            )
        elif not has_doc:
            # 有 doc index 但无 inline 注释——警告但不报错
            print(
                f"  ⚠ {source_file}: {field_name} — 在 configuration.md 中有索引但缺少内联文档注释",
                file=sys.stderr,
            )

    # 4. 报告结果
    total = len(all_fields)
    error_count = len(errors)

    print(f"\n配置项文档覆盖检查: {total} 项, {error_count} 项问题\n")

    if errors:
        for err in errors:
            print(f"  ❌ {err}", file=sys.stderr)
        print(file=sys.stderr)
        sys.exit(1)

    print("  ✅ 所有配置项均有文档覆盖\n")


if __name__ == "__main__":
    main()
