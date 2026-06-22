#!/usr/bin/env python3
"""
配置项文档覆盖检查脚本

功能：
1. 验证 config/fields/*.py 中每个配置项是否具有文档注释
2. 验证 dev-guide.md 中引用的代码符号在当前代码库中仍然存在

在 CI 中运行，发现未文档化的配置项时返回非零退出码。
"""

import argparse
import ast
import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FIELDS_DIR = PROJECT_ROOT / "config" / "fields"
DEV_GUIDE_DOC = PROJECT_ROOT / "docs" / "dev-guide.md"
CODE_DIRS = [
    "base", "core", "pipeline", "commands", "handlers", "memory",
    "utils", "adapters", "webui", "config", "webui-frontend/src",
]


# ════════════════════════════════════════════════════════════════
# 字段解析
# ════════════════════════════════════════════════════════════════


def parse_config_fields(filepath: Path) -> dict[str, str]:
    """解析单个 config/fields/*.py 文件，返回 {字段名: 注释文本} 映射。"""
    source = filepath.read_text(encoding="utf-8")
    tree = ast.parse(source)

    fields: dict[str, str] = {}

    for i, node in enumerate(tree.body):
        if not isinstance(node, ast.Assign):
            continue

        for target in node.targets:
            if not (isinstance(target, ast.Name) and target.id.isupper()):
                continue

            field_name = target.id
            if field_name.startswith("_"):
                continue
            doc = ""

            if i > 0:
                prev = tree.body[i - 1]
                if isinstance(prev, ast.Expr) and isinstance(prev.value, ast.Constant) and isinstance(prev.value.value, str):
                    doc = prev.value.value.strip()

            fields[field_name] = doc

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


def check_field_docstring(doc: str) -> bool:
    """检查字段是否有非空的文档注释。"""
    return bool(doc and len(doc) > 3)


# ════════════════════════════════════════════════════════════════
# dev-guide.md 代码引用校验
# ════════════════════════════════════════════════════════════════

_KNOWN_FALSE_POSITIVES = {
    "True", "False", "None", "JSON", "HTML", "URL", "URI", "API", "JWT",
    "SHA256", "SQLite", "FTS", "FTS5", "RTK", "OCR", "LLM", "RAG",
    "YAML", "Base64", "PNG", "MD", "CI", "OOM", "CJK",
    "ClassVar", "Optional", "List", "Dict", "Any", "Callable", "Awaitable",
    "TYPE_CHECKING", "Protocol", "runtime_checkable",
    "int", "str", "float", "bool", "async", "await",
    "OpenAI", "FastAPI", "NoneBot", "Pydantic", "SQLAlchemy",
    "Ant Design", "React", "TypeScript", "Vite", "Axios", "React Router",
    "OneBot", "NapCat", "LLOneBot", "WebSocket", "Docker",
    "DeepSeek", "DashScope", "ChromaDB",
    "useStatus", "useTableHeight",
    "ProtectedRoute", "AppLayout", "Hitokoto", "TestPanelLayout",
    "GenericResultCard", "MemoryRankWeights", "RoleBonusSlider",
    "ResizableHeader",
    "init", "main",
}

_KNOWN_EXISTING = {
    "search_memory", "web_search", "fetch_url", "system_time",
    "query_oni_wiki", "oni_rag_search", "rtk_filter",
    "output_filter", "requires_conversation_id", "warm_cache_chars_threshold",
    "context_window_size", "auto_compact_pct", "water_level_yellow_ratio",
    "agent_tool_timeout", "enable_search_memory", "enable_web_search",
    "test_llm", "test_embedding", "test_rerank", "test_proxy", "test_baidu_token",
    "memory_fts", "memory_meta", "memory_entities", "memory_relations",
    "file_memory_reconciliation_interval", "file_memory_reconciliation_max_scan",
    "memes", "tags", "meme_tags",
    "getConfigs", "updateConfigs",
    "CompactionHistoryEntry",
    "green", "yellow", "red",
    "GET", "POST", "PUT", "DELETE",
    "MERMAID_RENDER_SERVICE",
    "mermaid",
}


def _collect_code_symbols() -> dict[str, set[str]]:
    """收集代码库中所有 Python 类名和函数名。"""
    classes: set[str] = set()
    functions: set[str] = set()
    for dir_name in CODE_DIRS:
        dir_path = PROJECT_ROOT / dir_name
        if not dir_path.exists():
            continue
        for py_file in dir_path.rglob("*.py"):
            if "__pycache__" in str(py_file):
                continue
            try:
                source = py_file.read_text(encoding="utf-8", errors="ignore")
                tree = ast.parse(source)
                for node in ast.walk(tree):
                    if isinstance(node, ast.ClassDef):
                        classes.add(node.name)
                    elif isinstance(node, ast.FunctionDef):
                        functions.add(node.name)
                    elif isinstance(node, ast.AsyncFunctionDef):
                        functions.add(node.name)
            except (SyntaxError, Exception):
                continue
    return {"classes": classes, "functions": functions}


def check_dev_guide_references() -> list[str]:
    """扫描 dev-guide.md 中的代码引用，验证其在代码库中是否存在。"""
    if not DEV_GUIDE_DOC.exists():
        return []

    errors = []
    text = DEV_GUIDE_DOC.read_text(encoding="utf-8")

    symbols = _collect_code_symbols()
    all_classes = symbols["classes"]
    all_functions = symbols["functions"]

    backtick_refs = set(re.findall(r'`([^`]+)`', text))

    for ref in sorted(backtick_refs):
        ref = ref.strip()
        if len(ref) < 2:
            continue
        if ref in _KNOWN_FALSE_POSITIVES:
            continue
        if ref in _KNOWN_EXISTING:
            continue

        # 文件路径检查
        if ref.endswith((".py", ".ts", ".tsx", ".json", ".yaml", ".yml")):
            found = False
            if (PROJECT_ROOT / ref).exists():
                found = True
            elif (PROJECT_ROOT / ref.lstrip("../")).exists():
                found = True
            elif (PROJECT_ROOT / "docs" / ref).exists():
                found = True
            elif (PROJECT_ROOT / "scripts" / ref).exists():
                found = True
            if not found:
                matches = list(PROJECT_ROOT.rglob(ref))
                if matches:
                    found = True
            if not found:
                errors.append(f"dev-guide.md: `{ref}` — 文件路径在代码库中不存在")
            continue

        # 类型标注
        if re.match(r'^[A-Z]\w+\[.*\]$', ref):
            base_type = ref.split("[")[0]
            if base_type in {"List", "Dict", "Optional", "Tuple", "Set"} | _KNOWN_FALSE_POSITIVES:
                continue

        # 函数调用检查（以 () 结尾）
        if ref.endswith("()"):
            if "." in ref or "[" in ref:
                continue
            func_name = ref[:-2]
            if func_name in _KNOWN_EXISTING:
                continue
            if func_name in all_functions:
                continue
            errors.append(
                f"dev-guide.md: `{ref}` — 函数 `{func_name}` 在代码库中未找到"
            )
            continue

        # 类名/符号名检查
        if re.match(r'^[A-Z][a-zA-Z0-9_]+$', ref) or re.match(r'^[a-z][a-z0-9_]+$', ref):
            if ref in all_classes or ref in all_functions:
                continue
            path_refs = list(PROJECT_ROOT.rglob(f"*/{ref}.py")) + list(PROJECT_ROOT.rglob(f"*/{ref}.ts"))
            if path_refs:
                continue
            errors.append(
                f"dev-guide.md: `{ref}` — 符号在代码库中未找到（类/函数/文件）"
            )
            continue

    return errors


# ════════════════════════════════════════════════════════════════
# 主入口
# ════════════════════════════════════════════════════════════════


def run_coverage_check() -> bool:
    """运行文档覆盖检查，返回 True 表示通过。"""
    errors: list[str] = []

    # 1. 收集所有 fields 文件中的配置项
    all_fields: dict[str, tuple[str, str]] = {}
    for f in sorted(FIELDS_DIR.glob("*.py")):
        fields = parse_config_fields(f)
        for name, doc in fields.items():
            all_fields[name] = (f.name, doc)

    # 2. 检查每个字段是否有文档注释
    for field_name in sorted(all_fields.keys()):
        source_file, doc = all_fields[field_name]
        if not check_field_docstring(doc):
            errors.append(
                f"{source_file}: {field_name} — 缺少文档注释"
            )

    total = len(all_fields)
    error_count = len(errors)

    print(f"\n配置项文档覆盖检查: {total} 项, {error_count} 项问题\n", file=sys.stderr)

    if errors:
        for err in errors:
            print(f"  ❌ {err}", file=sys.stderr)
        print(file=sys.stderr)

    # 3. dev-guide.md 代码引用检查
    print("\n── dev-guide.md 代码引用校验 ──\n", file=sys.stderr)
    dev_errors = check_dev_guide_references()
    if dev_errors:
        for err in dev_errors:
            print(f"  ❌ {err}", file=sys.stderr)
        errors.extend(dev_errors)
        print(file=sys.stderr)
    else:
        print("  ✅ dev-guide.md 中所有代码引用均存在于代码库中\n", file=sys.stderr)

    return len(errors) == 0


def main():
    parser = argparse.ArgumentParser(description="配置项文档覆盖检查工具")
    args = parser.parse_args()

    passed = run_coverage_check()
    if not passed:
        sys.exit(1)
    print("  ✅ 所有检查通过\n", file=sys.stderr)


if __name__ == "__main__":
    main()
