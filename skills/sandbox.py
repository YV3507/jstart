"""
Sandbox — Skill 执行的安全沙箱层（L1 & L3）。

L1 - AST 变换安全层：在 Worker 进程内对 Python 代码做 AST 变换，
强制移除/替换不安全的节点，确保即使注册时分析漏过，执行时也能兜底。

L3 - 资源限流：在 Worker 进程中设置 CPU 时间片和内存限制，
防止恶意或异常 Skill 消耗过多系统资源。

对齐 ast_analysis.py 中的 AST 常量（_AST_WHITELIST_NODES 等）。
"""

from __future__ import annotations

import ast
import re
import sys
import textwrap

from skills.ast_analysis import (
    _AST_WHITELIST_NODES,
    _FORBIDDEN_ATTRS,
    _FORBIDDEN_NAMES,
    _WHITELIST_FUNCTIONS,
)
from utils.infra.logger import logger

# ── Shell 危险模式正则 ──────────────────────────────────────────

# 禁止的 Shell 命令模式
_SHELL_DANGEROUS_PATTERNS: list[re.Pattern] = [
    # rm -rf / 等递归强制删除
    re.compile(r"\brm\s+(?:-[rf]+\s*)+[/~]", re.IGNORECASE),
    # sudo 提权
    re.compile(r"\bsudo\b", re.IGNORECASE),
    # dd 直接磁盘写入（dd if=）
    re.compile(r"\bdd\s+if=", re.IGNORECASE),
    # fork 炸弹（:(){ :|:& };:）
    re.compile(r":\(\)\s*\{", re.IGNORECASE),
    # 写入 /dev/sda 等块设备
    re.compile(r">\s*/dev/(?:sd[a-z]|hd[a-z]|nvme\d)", re.IGNORECASE),
    # 挂载/卸载
    re.compile(r"\bmount\b|\bumount\b", re.IGNORECASE),
    # 修改系统关键文件
    re.compile(r"(?:>|>>)\s*/etc/(?:passwd|shadow|sudoers|group)", re.IGNORECASE),
    # chmod / chown 递归
    re.compile(r"\bchmod\s+-R\b|\bchown\s+-R\b", re.IGNORECASE),
    # mkfs / fdisk 格式化
    re.compile(r"\bmkfs\b|\bfdisk\b", re.IGNORECASE),
    # wget/curl 管道到 bash/sh（远程下载执行）
    re.compile(r"\bwget\b.*\|\s*(?:sudo\s+)?\b(?:ba)?sh\b|\bcurl\b.*\|\s*(?:sudo\s+)?\b(?:ba)?sh\b", re.IGNORECASE),
    # 反弹 shell
    re.compile(r"bash\s+-i\s*>\s*&?\s*/dev/tcp/", re.IGNORECASE),
    # python/python3 -c 内联执行（可能用于绕过限制）
    re.compile(r"\bpython(?:3(?:\.\d+)?)?\s+-c\b", re.IGNORECASE),
]

# 注入到代码头部的阻断函数，用于替换不安全调用
_SANDBOX_BLOCKED_FUNC = textwrap.dedent("""\
def _sandbox_blocked(name):
    raise RuntimeError(f"Sandbox: 禁止调用 '{{name}}'")
""")


# ══════════════════════════════════════════════════════════════════
# L1 — AST 变换（执行时安全包装）
# ══════════════════════════════════════════════════════════════════


class ASTSanitizer(ast.NodeTransformer):
    """AST 节点变换器 —— 强制使代码符合安全策略。

    与 registry.py 中的 AST 分析共享同一套白名单常量，
    但职责不同：
    - 分析（registry.perform_ast_analysis）：检查代码是否安全，返回布尔值
    - 变换（ASTSanitizer）：修改 AST，移除/替换不安全节点，返回安全 AST

    对已标记 ast_verified 的 Skill 可跳过变换（由调用方判断）。
    """

    def visit(self, node: ast.AST) -> ast.AST | None:
        """重写 visit 方法：首先检查节点类型是否在白名单中。

        不在白名单中的节点类型直接移除。
        """
        node_type = type(node)

        if node_type not in _AST_WHITELIST_NODES:
            logger.warning(
                f"AST 变换: 移除禁止的节点类型 {node_type.__name__} "
                f"(行 {getattr(node, 'lineno', '?')})"
            )
            return None

        return super().visit(node)

    def visit_Call(self, node: ast.Call) -> ast.AST:
        """检查函数调用是否安全，不安全则替换为 _sandbox_blocked(...)。

        注意：安全检查在 generic_visit 之前执行，避免 visit_Name 先将
        禁止名称（如 exec, eval）变换为 None 导致误判。
        """
        lineno = getattr(node, "lineno", "?")

        # 先检查函数调用的安全性（在变换子节点之前）
        replacement = self._check_call_safety(node, lineno)
        if replacement is not None:
            return replacement

        # 安全调用：正常处理子节点
        self.generic_visit(node)
        return node

    def _check_call_safety(
        self, node: ast.Call, lineno: int | str
    ) -> ast.AST | None:
        """检查 Call 节点的安全性。不安全时返回替换节点，安全时返回 None。"""
        func = node.func

        # ── 简单名称调用：func(...) ──────────────────────────
        if isinstance(func, ast.Name):
            name = func.id

            # 沙箱内部函数，始终放行
            if name == "_sandbox_blocked":
                return None

            if name in _FORBIDDEN_NAMES:
                logger.warning(
                    f"AST 变换: 替换禁止调用 '{name}' (行 {lineno})"
                )
                return self._make_sandbox_blocked(name)
            if name not in _WHITELIST_FUNCTIONS:
                logger.warning(
                    f"AST 变换: 替换未在白名单中的函数 '{name}' (行 {lineno})"
                )
                return self._make_sandbox_blocked(name)
            return None

        # ── 属性访问调用：obj.method(...) 或 module.func(...) ─
        if isinstance(func, ast.Attribute):
            return self._check_attribute_call(func, lineno)

        # ── 其他形式的调用（如直接调用 lambda）— 保守替换 ─
        logger.warning(
            f"AST 变换: 替换非标准函数调用形式 (行 {lineno})"
        )
        return self._make_sandbox_blocked("<dynamic call>")

    def _check_attribute_call(
        self, func: ast.Attribute, lineno: int | str
    ) -> ast.AST | None:
        """检查属性访问形式的函数调用安全性。"""
        dotted = _resolve_dotted_name(func)
        if dotted is None:
            logger.warning(
                f"AST 变换: 替换无法解析的属性调用 (行 {lineno})"
            )
            return self._make_sandbox_blocked("<unresolved attribute>")

        # 检查禁止的属性模式（os.system, subprocess.* 等）
        parts = dotted.split(".")
        if len(parts) >= 2:
            module_name = parts[0]
            attr_name = parts[1]

            if module_name in _FORBIDDEN_ATTRS:
                forbidden = _FORBIDDEN_ATTRS[module_name]
                if "*" in forbidden or attr_name in forbidden:
                    logger.warning(
                        f"AST 变换: 替换禁止调用 '{dotted}' (行 {lineno})"
                    )
                    return self._make_sandbox_blocked(dotted)

        # 检查是否在白名单函数中
        if dotted not in _WHITELIST_FUNCTIONS:
            logger.warning(
                f"AST 变换: 替换未在白名单中的调用 '{dotted}' (行 {lineno})"
            )
            return self._make_sandbox_blocked(dotted)

        return None

    def visit_Name(self, node: ast.Name) -> ast.AST:
        """检查变量名是否在禁止列表中。

        仅在 Load 上下文中替换（使用名称时），
        Store/Del 上下文中禁止名称作为赋值目标不影响安全性。
        """
        if node.id in _FORBIDDEN_NAMES and isinstance(node.ctx, ast.Load):
            logger.warning(
                f"AST 变换: 替换禁止名称 '{node.id}' "
                f"(行 {getattr(node, 'lineno', '?')})"
            )
            # 替换为 None 以防止被用于间接调用
            return ast.Name(id="None", ctx=ast.Load())
        return node

    # ── 公开接口 ──────────────────────────────────────────────

    def sanitize(self, tree: ast.AST) -> ast.AST:
        """对 AST 执行安全变换。

        Args:
            tree: 解析后的 AST

        Returns:
            变换后的安全 AST
        """
        transformed = self.visit(tree)
        if transformed is None:
            transformed = ast.Module(body=[], type_ignores=[])
        ast.fix_missing_locations(transformed)
        return transformed

    def sanitize_code(self, code: str) -> str:
        """对 Python 源码执行安全变换。

        解析 → AST 变换 → 反编译为源码。

        Args:
            code: 原始 Python 源码

        Returns:
            变换后的安全 Python 源码
        """
        try:
            tree = ast.parse(code)
        except SyntaxError as e:
            logger.warning(f"AST 解析失败: {e}")
            return _make_fallback_code(f"AST 解析失败: {e}")

        safe_tree = self.sanitize(tree)

        try:
            safe_code = ast.unparse(safe_tree)
        except Exception as e:
            logger.warning(f"AST 反编译失败: {e}")
            return _make_fallback_code(f"AST 反编译失败: {e}")

        # 注入 _sandbox_blocked 辅助函数
        safe_code = _SANDBOX_BLOCKED_FUNC + safe_code

        return safe_code

    # ── 辅助方法 ──────────────────────────────────────────────

    @staticmethod
    def _make_sandbox_blocked(name: str) -> ast.Call:
        """构造 _sandbox_blocked("name") 的 AST 节点。

        使用函数调用而非 raise 语句，确保替换结果在任何上下文
        （表达式/语句位置）中都合法。
        """
        return ast.Call(
            func=ast.Name(id="_sandbox_blocked", ctx=ast.Load()),
            args=[ast.Constant(value=name)],
            keywords=[],
        )


def _resolve_dotted_name(attr: ast.Attribute) -> str | None:
    """将 ast.Attribute 链解析为完整点分名称，如 os.path.join。

    与 registry.py 中的 _resolve_dotted_name 逻辑保持一致。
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


def _make_fallback_code(error_msg: str) -> str:
    """构造一个安全的回退代码（直接抛出异常）。"""
    safe_msg = error_msg.replace("'", "\\'")
    return textwrap.dedent(f"""\
    def main(args):
        raise RuntimeError('Sandbox: {safe_msg}')
    """)


# ══════════════════════════════════════════════════════════════════
# L3 — 资源限流
# ══════════════════════════════════════════════════════════════════


class ResourceLimiter:
    """资源限流 — 在 Worker 进程内设置 CPU 时间和内存限制。

    Linux: 使用 resource.setrlimit 设置 RLIMIT_CPU 和 RLIMIT_AS
    Windows: 不设置 rlimit（不支持），仅提供日志记录
    """

    @staticmethod
    def apply_limits(timeout: int, memory_mb: int) -> None:
        """在 Worker 进程内应用资源限制。

        Args:
            timeout: CPU 时间限制（秒）
            memory_mb: 内存限制（MB）
        """
        if sys.platform == "win32":
            logger.debug(
                f"ResourceLimiter: Windows 不支持 setrlimit，"
                f"跳过资源限制 (timeout={timeout}s, memory={memory_mb}MB)"
            )
            return

        try:
            import resource
        except ImportError:
            logger.debug("ResourceLimiter: resource 模块不可用，跳过资源限制")
            return

        try:
            # CPU 时间限制（软限制 + 硬限制）
            resource.setrlimit(
                resource.RLIMIT_CPU,
                (timeout, timeout + 1),
            )

            # 内存限制（地址空间）
            memory_bytes = memory_mb * 1024 * 1024
            resource.setrlimit(
                resource.RLIMIT_AS,
                (memory_bytes, memory_bytes),
            )

            logger.debug(
                f"ResourceLimiter: 已设置资源限制 "
                f"(timeout={timeout}s, memory={memory_mb}MB)"
            )
        except (OSError, ValueError, PermissionError) as e:
            logger.warning(f"ResourceLimiter: 设置资源限制失败: {e}")


# ══════════════════════════════════════════════════════════════════
# Sandbox 编排 — 注入到 Worker 进程内的代码
# ══════════════════════════════════════════════════════════════════


def _inject_resource_limits_code(timeout: int, memory_mb: int) -> str:
    """生成在 Worker 进程内设置资源限制的代码片段。

    此代码段会被注入到 Skill 源码头部，在 exec() 之前执行。
    Windows 下跳过 rlimit 设置（仅日志）。
    """
    code = textwrap.dedent(f"""\
    import sys as _rs_sys
    # 预绑定为 None：Windows 下不会执行 import resource，
    # 若 _rs_resource 未绑定，末尾的 del 会抛 NameError 导致 Skill 代码无法执行
    _rs_resource = None
    if _rs_sys.platform != "win32":
        try:
            import resource as _rs_resource  # noqa: PLC0415
            _rs_resource.setrlimit(_rs_resource.RLIMIT_CPU, ({timeout}, {timeout + 1}))
            _rs_resource.setrlimit(
                _rs_resource.RLIMIT_AS,
                ({memory_mb * 1024 * 1024}, {memory_mb * 1024 * 1024}),
            )
        except Exception:
            pass
    del _rs_sys, _rs_resource

    """)
    return code


def apply_resource_limits(timeout: int, memory_mb: int) -> None:
    """便捷函数 — 在 Worker 进程内调用 ResourceLimiter。

    可直接被 Worker bootstrap 代码调用（当 bootstrap 被修改为
    导入此函数时使用），也可以作为独立 API 使用。

    Args:
        timeout: CPU 时间限制（秒）
        memory_mb: 内存限制（MB）
    """
    ResourceLimiter.apply_limits(timeout, memory_mb)


# ══════════════════════════════════════════════════════════════════
# Shell 安全过滤
# ══════════════════════════════════════════════════════════════════


def _sanitize_shell(code: str) -> str:
    """对 Shell 代码进行安全过滤。

    使用正则匹配检测危险命令模式，检测到危险模式时返回
    安全回退脚本（仅输出错误信息）。

    Args:
        code: 原始 Shell 脚本

    Returns:
        安全的 Shell 脚本（或回退脚本）
    """
    for i, pattern in enumerate(_SHELL_DANGEROUS_PATTERNS):
        match = pattern.search(code)
        if match:
            matched_text = match.group(0)[:80]  # 截断过长匹配
            logger.warning(
                f"Shell 安全过滤: 检测到危险模式 #{i} "
                f"'{matched_text}...'"
            )
            # 返回安全回退脚本
            return (
                f"#!/bin/sh\n"
                f"echo 'Sandbox: Shell 脚本包含被禁止的命令模式'\n"
                f"echo '  Pattern #{i}: {matched_text}'\n"
                f"exit 1\n"
            )

    return code


# ══════════════════════════════════════════════════════════════════
# 统一入口
# ══════════════════════════════════════════════════════════════════


def apply_sandbox(
    code: str,
    timeout: int,
    memory_mb: int,
    language: str,
    ast_verified: bool = False,
) -> str:
    """对 Skill 代码应用完整的安全沙箱。

    处理流程：
      1. 根据语言选择安全策略（Python AST 变换 / Shell 正则过滤）
      2. 注入资源限制代码（L3）
      3. 返回处理后的安全代码

    Args:
        code: 原始 Skill 源码
        timeout: 超时秒数（用于资源限制注入）
        memory_mb: 内存限制 MB（用于资源限制注入）
        language: 语言类型（"python" 或 "shell"）
        ast_verified: 是否已通过注册时的 AST 验证
                      （已验证的 Python Skill 跳过 AST 变换）

    Returns:
        处理后的安全代码（可直接发送给 Worker 进程执行）

    Raises:
        ValueError: 不支持的 language 类型
    """
    if language == "python":
        # L1 — AST 变换（未验证时执行）
        if not ast_verified:
            sanitizer = ASTSanitizer()
            code = sanitizer.sanitize_code(code)
        else:
            # 已验证的 Skill，仍注入 _sandbox_blocked 保留
            code = _SANDBOX_BLOCKED_FUNC + code

        # L3 — 注入资源限制代码
        code = _inject_resource_limits_code(timeout, memory_mb) + code

    elif language == "shell":
        # Shell 安全过滤
        code = _sanitize_shell(code)

    elif language == "":
        # instruction 模式无可执行代码，返回空字符串
        return ""

    else:
        raise ValueError(f"不支持的 language: '{language}'")

    return code
