# skills/ast_analysis.py
"""
Skill 源码 AST 静态分析（从 skills/registry.py 拆分）。

对齐 sandbox.py 中的 AST 常量（_AST_WHITELIST_NODES 等）：
注册时分析通过（ast_verified=True）的 Skill 在执行时跳过 AST 变换以优化性能。
"""

import ast

from utils.infra.logger import logger

# ── AST 静态分析常量 ──────────────────────────────────────────

# 白名单允许的 AST 节点类型
_AST_WHITELIST_NODES: set[type] = {
    # 模块与定义
    ast.Module,
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.Expr,
    # 语句
    ast.Assign,
    ast.AnnAssign,
    ast.AugAssign,
    ast.Delete,
    ast.Pass,
    ast.Break,
    ast.Continue,
    ast.Raise,
    ast.Assert,
    ast.Return,
    ast.Global,
    ast.Nonlocal,
    # 控制流
    ast.If,
    ast.IfExp,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.Try,
    ast.With,
    ast.AsyncWith,
    # 表达式
    ast.Call,
    ast.BinOp,
    ast.UnaryOp,
    ast.Compare,
    ast.BoolOp,
    ast.Lambda,
    ast.Yield,
    ast.YieldFrom,
    ast.Await,
    # 字面量与容器
    ast.Constant,
    ast.List,
    ast.Tuple,
    ast.Dict,
    ast.Set,
    # 变量与属性
    ast.Name,
    ast.Subscript,
    ast.Attribute,
    ast.Slice,
    ast.Starred,
    # 表达式上下文（ast.Name 等节点的 ctx 属性）
    ast.Load,
    ast.Store,
    ast.Del,
    # 函数参数
    ast.arguments,
    ast.arg,
    ast.keyword,
    # 推导式
    ast.comprehension,
    ast.ListComp,
    ast.DictComp,
    ast.SetComp,
    ast.GeneratorExp,
    # 二元运算符
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.FloorDiv,
    ast.Mod,
    ast.Pow,
    ast.LShift,
    ast.RShift,
    ast.BitOr,
    ast.BitXor,
    ast.BitAnd,
    # 一元运算符
    ast.UAdd,
    ast.USub,
    ast.Not,
    ast.Invert,
    # 比较运算符
    ast.Eq,
    ast.NotEq,
    ast.Lt,
    ast.LtE,
    ast.Gt,
    ast.GtE,
    ast.Is,
    ast.IsNot,
    ast.In,
    ast.NotIn,
    # 增强赋值
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.FloorDiv,
    ast.Mod,
    ast.Pow,
    ast.LShift,
    ast.RShift,
    ast.BitOr,
    ast.BitXor,
    ast.BitAnd,
    # Match 语句 (Python 3.10+)
    ast.Match,
    ast.MatchValue,
    ast.MatchSingleton,
    ast.MatchSequence,
    ast.MatchMapping,
    ast.MatchClass,
    ast.MatchStar,
    ast.MatchAs,
    ast.MatchOr,
}

# 白名单函数（纯计算函数，无副作用）
_WHITELIST_FUNCTIONS: set[str] = {
    # 内置纯计算函数
    "len", "range", "sum", "sorted", "map", "filter",
    "abs", "max", "min", "round",
    # 类型转换
    "int", "float", "str", "bool", "list", "dict", "tuple", "set",
    # 迭代/枚举
    "enumerate", "zip", "reversed",
    # 逻辑/聚合
    "any", "all",
    # 数学
    "pow", "divmod", "abs",
    # 反射（纯查询）
    "isinstance", "type", "hasattr",
    # 序列操作
    "slice", "next", "iter",
}

# 禁止调用的名称（直接名称，非属性访问）
_FORBIDDEN_NAMES: set[str] = {
    "exec",
    "eval",
    "__import__",
    "open",
    "compile",
    "globals",
    "locals",
    "vars",
    "input",
    "breakpoint",
}

# 禁止的属性访问模式（模块名 → 禁止的属性集合）
_FORBIDDEN_ATTRS: dict[str, set[str]] = {
    "os": {"system", "popen", "fork", "execv", "execve", "spawn*", "kill", "remove", "unlink", "rmdir", "mkdir", "chmod", "chown", "rename", "listdir", "walk", "environ"},
    "subprocess": {"*"},  # 禁止 subprocess 的所有属性
    "sys": {"exit", "setrecursionlimit", "settrace"},
    "shutil": {"*"},
    "pathlib": {"Path"},  # 禁止 Path 构造函数（文件操作）被调用
}


# ── AST 静态分析 ────────────────────────────────────────────


def perform_ast_analysis(source_code: str) -> bool:
    """对 Python 源码执行 AST 静态分析。

    检查规则：
      1. 所有 AST 节点类型必须在白名单 _AST_WHITELIST_NODES 中
      2. 函数调用中使用的简单名称必须在 _WHITELIST_FUNCTIONS 中
      3. 不能使用 _FORBIDDEN_NAMES 中的名称
      4. 禁止的属性访问模式（os.system, subprocess.* 等）
      5. import 语句已被白名单排除（ast.Import/ast.ImportFrom 不在白名单中）

    Args:
        source_code: Python 源码字符串

    Returns:
        True 表示分析通过，False 表示存在不安全的操作
    """
    try:
        tree = ast.parse(source_code)
    except SyntaxError as e:
        logger.warning(f"AST 解析失败: {e}")
        return False

    for node in ast.walk(tree):
        node_type = type(node)

        # 检查节点类型是否在白名单中
        if node_type not in _AST_WHITELIST_NODES:
            logger.warning(
                f"AST 分析: 禁止的节点类型 {node_type.__name__} "
                f"(行 {getattr(node, 'lineno', '?')})"
            )
            return False

        # 检查函数调用
        if isinstance(node, ast.Call):
            if not _check_call_safety(node):
                return False

        # 检查变量名称不能是禁止的
        if isinstance(node, ast.Name):
            if node.id in _FORBIDDEN_NAMES:
                logger.warning(
                    f"AST 分析: 禁止使用 '{node.id}' "
                    f"(行 {getattr(node, 'lineno', '?')})"
                )
                return False

    return True


def _check_call_safety(call_node: ast.Call) -> bool:
    """检查函数调用的安全性。

    Args:
        call_node: ast.Call 节点

    Returns:
        True 表示安全，False 表示存在禁止的操作
    """
    lineno = getattr(call_node, "lineno", "?")
    func = call_node.func

    # ── 简单名称调用：func(...) ──────────────────────────
    if isinstance(func, ast.Name):
        name = func.id
        if name in _FORBIDDEN_NAMES:
            logger.warning(
                f"AST 分析: 禁止调用 '{name}' (行 {lineno})"
            )
            return False
        if name not in _WHITELIST_FUNCTIONS:
            logger.warning(
                f"AST 分析: 未在白名单中的函数 '{name}' (行 {lineno})"
            )
            return False
        return True

    # ── 属性访问调用：obj.method(...) 或 module.func(...) ─
    if isinstance(func, ast.Attribute):
        dotted = _resolve_dotted_name(func)
        if dotted is None:
            # 无法解析完整名称（如动态属性），保守拒绝
            logger.warning(
                f"AST 分析: 无法解析的属性调用 (行 {lineno})"
            )
            return False

        # 检查禁止的属性模式
        parts = dotted.split(".")
        if len(parts) >= 2:
            module_name = parts[0]
            attr_name = parts[1]

            if module_name in _FORBIDDEN_ATTRS:
                forbidden = _FORBIDDEN_ATTRS[module_name]
                if "*" in forbidden or attr_name in forbidden:
                    logger.warning(
                        f"AST 分析: 禁止调用 '{dotted}' (行 {lineno})"
                    )
                    return False

        # 检查是否在白名单函数中（如 "math.sqrt"）
        if dotted not in _WHITELIST_FUNCTIONS:
            logger.warning(
                f"AST 分析: 未在白名单中的调用 '{dotted}' (行 {lineno})"
            )
            return False

        return True

    # ── 其他形式的调用（如 lambda, 类实例等）─ 放行，由节点类型检查兜底 ─
    return True


def _resolve_dotted_name(attr: ast.Attribute) -> str | None:
    """将 ast.Attribute 链解析为完整点分名称，如 os.path.join。

    Args:
        attr: ast.Attribute 节点

    Returns:
        点分名称字符串，无法解析时返回 None
    """
    parts: list[str] = []
    current = attr

    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value

    if isinstance(current, ast.Name):
        parts.append(current.id)
    else:
        # 不是简单的名称链（如 self.func, "".format 等），保守处理
        return None

    return ".".join(reversed(parts))
