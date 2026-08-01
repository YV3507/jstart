"""
SkillRegistry — Skill 发现与注册。

Skill 是 Agent 可以执行的自定义代码单元，分为 Python 和 Shell 两种语言。
注册时对 Python Skill 做一次 AST 静态分析，通过后标记 ast_verified，
执行时跳过 AST 变换以优化性能。

Skill 包结构（推荐）：
    data/skills/my_skill/
        skill.json      # 元数据
        main.py         # 源码（Python）或 Shell 脚本

Skill 单文件格式（兼容）：
    data/skills/my_skill.py   # 内嵌元数据注释（见模块文档字符串约定）
"""

import ast
import json
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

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

# 轮询热加载默认间隔（秒）
_POLL_INTERVAL_DEFAULT = 2.0


# ── 异常 ──────────────────────────────────────────────────────


class SkillRegistryError(Exception):
    """SkillRegistry 相关错误的基类。"""


class SkillValidationError(SkillRegistryError):
    """Skill 元数据校验失败。"""


class SkillASTError(SkillRegistryError):
    """Skill AST 静态分析未通过。"""


class SkillNotFoundError(SkillRegistryError):
    """Skill 未找到。"""


# ── SkillMeta 数据模型 ──────────────────────────────────────


@dataclass
class SkillMeta:
    """Skill 元数据模型。

    从 skill.json / SKILL.md frontmatter 加载，结合源码路径和 AST 验证状态。

    Attributes:
        name: Skill 唯一名称
        description: 功能描述
        language: 语言类型 — "python" 或 "shell"（instruction 模式可为空）
        mode: 技能模式 — "executable"（可执行）或 "instruction"（纯指令/Markdown）
        parameters: JSON Schema 格式的参数定义 dict
        timeout: 单次执行超时秒数
        memory_limit_mb: 内存限制（MB）
        source_path: Skill 源码文件路径（自动填充）
        ast_verified: Python Skill 的 AST 静态分析是否通过
        skill_md_path: SKILL.md 文件路径（instruction 模式必填）
        user_invocable: 是否可由用户主动调用
        disable_model_invocation: 是否禁止模型自动调用
        description_zh: 中文描述
        description_ja: 日文描述
    """
    name: str
    description: str = ""
    language: str = "python"
    mode: str = "executable"
    parameters: dict[str, Any] = field(default_factory=lambda: {
        "type": "object",
        "properties": {},
    })
    timeout: int = 30
    memory_limit_mb: int = 64
    source_path: Path = field(default_factory=Path)
    ast_verified: bool = False
    skill_md_path: Path | None = None
    user_invocable: bool = True
    disable_model_invocation: bool = False
    description_zh: str = ""
    description_ja: str = ""

    @classmethod
    def from_json(cls, json_path: Path, source_path: Path) -> "SkillMeta":
        """从 skill.json 文件加载元数据。

        Args:
            json_path: skill.json 的路径
            source_path: 对应的源码文件路径

        Returns:
            解析后的 SkillMeta 实例

        Raises:
            SkillValidationError: JSON 格式无效或必填字段缺失
        """
        try:
            with open(json_path, encoding="utf-8") as f:
                data = json.load(f)
        except json.JSONDecodeError as e:
            raise SkillValidationError(f"skill.json 格式错误: {e}")
        except FileNotFoundError:
            raise SkillValidationError(f"文件不存在: {json_path}")
        except OSError as e:
            raise SkillValidationError(f"读取文件失败: {e}")

        return cls._from_dict(data, source_path)

    @classmethod
    def from_dict(cls, data: dict, source_path: Path) -> "SkillMeta":
        """从字典加载元数据（用于单文件格式的元数据提取）。

        Args:
            data: 包含元数据的字典
            source_path: 对应的源码文件路径

        Returns:
            解析后的 SkillMeta 实例
        """
        return cls._from_dict(data, source_path)

    @classmethod
    def _from_dict(cls, data: dict, source_path: Path) -> "SkillMeta":
        """从字典构建 SkillMeta 实例（内部实现）。"""
        name = data.get("name", "")
        if not name:
            # 如果未指定 name，从文件名推断
            name = source_path.stem

        mode = data.get("mode", "executable")
        # language 在 instruction 模式下可为空
        language = data.get("language", "python") if mode == "executable" else ""
        parameters = data.get("parameters", {
            "type": "object",
            "properties": {},
        })

        return cls(
            name=name,
            description=data.get("description", ""),
            language=language,
            mode=mode,
            parameters=parameters,
            timeout=data.get("timeout", 30),
            memory_limit_mb=data.get("memory_limit_mb", 64),
            source_path=source_path,
            skill_md_path=data.get("_skill_md_path"),
            user_invocable=data.get("user_invocable", True),
            disable_model_invocation=data.get("disable_model_invocation", False),
            description_zh=data.get("description_zh", ""),
            description_ja=data.get("description_ja", ""),
        )

    def to_dict(self) -> dict[str, Any]:
        """将元数据序列化为字典。"""
        d: dict[str, Any] = {
            "name": self.name,
            "description": self.description,
            "mode": self.mode,
            "language": self.language if self.mode == "executable" else "",
            "parameters": self.parameters,
            "timeout": self.timeout,
            "memory_limit_mb": self.memory_limit_mb,
        }
        if self.skill_md_path:
            d["_skill_md_path"] = str(self.skill_md_path)
        if self.description_zh:
            d["description_zh"] = self.description_zh
        if self.description_ja:
            d["description_ja"] = self.description_ja
        return d


# ── 元数据校验 ──────────────────────────────────────────────


def validate_skill_meta(meta: SkillMeta) -> None:
    """校验 SkillMeta 的必填字段和合法性。

    Args:
        meta: 待校验的 SkillMeta 实例

    Raises:
        SkillValidationError: 校验失败时抛出，包含具体原因
    """
    # 必填字段检查
    if not meta.name or not meta.name.strip():
        raise SkillValidationError("缺少必填字段: name")

    if meta.mode == "executable":
        if not meta.language:
            raise SkillValidationError("executable 模式缺少必填字段: language")
        if meta.language not in ("python", "shell"):
            raise SkillValidationError(
                f"不支持的 language: '{meta.language}'，仅支持 python/shell"
            )

        # 参数 Schema 合法性
        _validate_parameters_schema(meta.parameters)

        # 超时限制
        if meta.timeout < 1:
            raise SkillValidationError("timeout 必须 >= 1")
        if meta.timeout > 300:
            raise SkillValidationError("timeout 不能超过 300 秒")

        # 内存限制
        if meta.memory_limit_mb < 16:
            raise SkillValidationError("memory_limit_mb 必须 >= 16")
        if meta.memory_limit_mb > 1024:
            raise SkillValidationError("memory_limit_mb 不能超过 1024")

    elif meta.mode == "instruction":
        # instruction 模式不需要 language / parameters / timeout / memory 校验
        if meta.skill_md_path is None:
            raise SkillValidationError("instruction 模式缺少 skill_md_path")
    else:
        raise SkillValidationError(f"不支持的 mode: '{meta.mode}'")


def _validate_parameters_schema(parameters: Any) -> None:
    """校验 parameters 是否为有效的 JSON Schema 对象。

    Args:
        parameters: 待校验的参数定义

    Raises:
        SkillValidationError: 格式不合法
    """
    if not isinstance(parameters, dict):
        raise SkillValidationError("parameters 必须是 JSON Schema 对象 (dict)")

    if parameters.get("type") != "object":
        raise SkillValidationError("parameters.type 必须为 'object'")

    properties = parameters.get("properties")
    if properties is not None and not isinstance(properties, dict):
        raise SkillValidationError("parameters.properties 必须是 dict")

    required = parameters.get("required")
    if required is not None:
        if not isinstance(required, list):
            raise SkillValidationError("parameters.required 必须是 list")
        if properties is not None:
            for field_name in required:
                if field_name not in properties:
                    raise SkillValidationError(
                        f"parameters.required 中的 '{field_name}' 未在 properties 中定义"
                    )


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


# ── SkillRegistry 注册表 ────────────────────────────────────

# 更改通知回调类型
SkillChangeCallback = Callable[[str, str], None]
# 回调参数：(skill_name: str, event_type: str)
# event_type: "added" | "removed" | "updated"


class SkillRegistry:
    """Skill 注册表 — Skill 发现、注册、查询与热加载。

    自动扫描 data/skills/ 目录（或自定义目录），加载所有有效 Skill。
    支持包结构（skill.json + main.py）和单文件（.py）两种格式。
    注册时对 Python Skill 执行一次 AST 静态分析。

    使用方式：
        registry = SkillRegistry()
        registry.discover()

        meta = registry.get_skill("my_skill")
        code = registry.get_skill_code("my_skill")
        all_skills = registry.list_skills()
    """

    def __init__(
        self,
        skills_dir: str | None = None,
        poll_interval: float = _POLL_INTERVAL_DEFAULT,
        on_change: SkillChangeCallback | None = None,
    ):
        """初始化 SkillRegistry。

        Args:
            skills_dir: Skill 目录路径，默认 "data/skills"
            poll_interval: 轮询间隔（秒）
            on_change: 变更回调，参数 (skill_name, event_type)
        """
        self._skills_dir: Path = Path(skills_dir) if skills_dir else Path("data/skills")
        self._poll_interval: float = poll_interval
        self._on_change: SkillChangeCallback | None = on_change

        # 内部状态
        self._skills: dict[str, SkillMeta] = {}
        # 缓存单文件 Skill 的纯净源码（去除元数据头后的代码）
        self._clean_codes: dict[str, str] = {}
        # 缓存最后一次扫描的文件时间戳（用于轮询热加载）
        self._file_mtimes: dict[str, float] = {}
        # 热加载线程
        self._watcher_thread: threading.Thread | None = None
        self._watcher_stop_event: threading.Event = threading.Event()
        # 并发锁：串行化 discover() 与 _has_directory_changed()
        # （watchdog/轮询线程 + skill_execution 事件循环可同时触发，
        #  不加锁时 _skills/_clean_codes 会被并发覆盖产生竞态）
        self._lock: threading.RLock = threading.RLock()

        logger.debug(
            f"SkillRegistry 初始化, 目录: {self._skills_dir}"
        )

    @property
    def skills_dir(self) -> Path:
        """当前 Skill 目录（配置接线用，启动后固定）。"""
        return self._skills_dir

    # ── 发现与加载 ──────────────────────────────────────────

    def discover(self) -> int:
        """执行一次完整的 Skill 发现和加载。

        扫描 skills_dir 目录，加载所有有效 Skill。
        已注册的 Skill 如果存在同名但更优格式的版本会被更新。

        并发安全：通过 threading.RLock 串行化调用——热加载线程
        （watchdog/轮询）与事件循环（skill_execution 等）可能同时触发
        discover，不加锁时 _skills/_clean_codes 会被交错覆盖。

        Returns:
            本次发现的 Skill 数量
        """
        with self._lock:
            return self._discover_impl()

    def _discover_impl(self) -> int:
        """discover 的加锁实现（调用方须已持有 self._lock）。"""
        if not self._skills_dir.exists():
            logger.info(f"Skill 目录不存在，创建: {self._skills_dir}")
            self._skills_dir.mkdir(parents=True, exist_ok=True)
            return 0

        count_before = len(self._skills)
        discovered: dict[str, SkillMeta] = {}
        self._clean_codes.clear()

        entries = sorted(self._skills_dir.iterdir(), key=lambda p: p.name)

        # ── 第一遍：扫描包（目录 + skill.json） ──────────────
        for entry in entries:
            if entry.is_dir() and not entry.name.startswith("_"):
                try:
                    meta = self._load_skill_package(entry)
                    if meta is not None:
                        discovered[meta.name] = meta
                except Exception as e:
                    logger.warning(f"加载 Skill 包失败 '{entry.name}': {e}")

        # ── 第二遍：扫描 SKILL.md 目录包 ────────────────────
        loaded_package_names = set(discovered.keys())
        for entry in entries:
            if entry.is_dir() and not entry.name.startswith("_"):
                if entry.name in loaded_package_names:
                    continue  # 已有更优格式的包（含 skill.json），跳过
                try:
                    meta = self._load_skill_markdown_package(entry)
                    if meta is not None:
                        discovered[meta.name] = meta
                except Exception as e:
                    logger.warning(f"加载 SKILL.md 包失败 '{entry.name}': {e}")

        # ── 第三遍：扫描单文件 ──────────────────────────────
        loaded_names_after_2nd = set(discovered.keys())
        for entry in entries:
            if entry.is_file() and entry.suffix == ".py" and entry.stem != "__init__":
                # 如果同名包已存在，跳过（包优先）
                if entry.stem in loaded_names_after_2nd:
                    continue
                try:
                    meta = self._load_skill_single_file(entry)
                    if meta is not None:
                        discovered[meta.name] = meta
                except Exception as e:
                    logger.warning(f"加载 Skill 文件失败 '{entry.name}': {e}")

        # ── 更新注册表 ──────────────────────────────────────
        old_names = set(self._skills.keys())
        new_names = set(discovered.keys())

        self._skills = discovered

        # ── 更新文件时间戳缓存 ──────────────────────────────
        self._refresh_mtime_cache()

        # ── 触发变更回调 ────────────────────────────────────
        if self._on_change:
            for name in new_names - old_names:
                self._on_change(name, "added")
            for name in old_names - new_names:
                self._on_change(name, "removed")

        discovered_count = len(self._skills) - count_before
        if discovered_count > 0:
            pkg_count = sum(
                1 for m in self._skills.values()
                if m.source_path.parent != self._skills_dir
            )
            md_count = sum(1 for m in self._skills.values() if m.mode == "instruction")
            file_count = len(self._skills) - pkg_count
            logger.info(
                f"Skill 目录 {self._skills_dir}: 发现 {len(self._skills)} 个 Skill "
                f"(可执行 {pkg_count + file_count - md_count} / 指令 {md_count})"
            )
        else:
            logger.debug(f"Skill 目录 {self._skills_dir}: 未发现新 Skill")

        return len(self._skills) - count_before

    def _refresh_mtime_cache(self) -> None:
        """刷新文件修改时间缓存（与 _has_directory_changed 的 rglob 范围对齐）。"""
        self._file_mtimes.clear()
        for _, meta in self._skills.items():
            if meta.source_path.exists():
                self._file_mtimes[str(meta.source_path)] = meta.source_path.stat().st_mtime
            # 也跟踪 SKILL.md 文件
            if meta.skill_md_path and meta.skill_md_path.exists():
                self._file_mtimes[str(meta.skill_md_path)] = meta.skill_md_path.stat().st_mtime

        # 使用 rglob 兜底捕获目录下所有 .py / .json / .md 文件，
        # 与 _has_directory_changed 的 rglob 范围一致，避免反复触发变化检测
        if self._skills_dir.exists():
            for entry in self._skills_dir.rglob("*"):
                if entry.is_file() and entry.suffix in (".py", ".json", ".md"):
                    key = str(entry)
                    if key not in self._file_mtimes:
                        try:
                            self._file_mtimes[key] = entry.stat().st_mtime
                        except OSError:
                            pass

    # ── YAML Frontmatter 解析 ──────────────────────────────────

    @staticmethod
    def _extract_yaml_frontmatter(
        content: str, filepath: Path
    ) -> tuple[SkillMeta, str]:
        """从 Markdown 文件中提取 YAML frontmatter，返回 (SkillMeta, 正文)。

        解析格式：
            ---
            name: "my-skill"
            description: "Does X"
            ---
            # Skill body
            ...

        如果没有有效的 YAML frontmatter，使用默认值，全文作为正文。

        Args:
            content: 文件全文
            filepath: 文件路径

        Returns:
            (SkillMeta 实例, 去除 frontmatter 后的 Markdown 正文)
        """
        data: dict[str, Any] = {
            "name": filepath.stem,
        }

        lines = content.split("\n")
        body_start = 0

        if lines and lines[0].strip() == "---":
            end_idx = -1
            for i in range(1, len(lines)):
                if lines[i].strip() == "---":
                    end_idx = i
                    break

            if end_idx > 0:
                fm_lines = lines[1:end_idx]
                SkillRegistry._parse_yaml_lines(fm_lines, data)
                body_start = end_idx + 1
            else:
                # 有开始 --- 但无结束 ---，跳过首行，剩余全当正文
                body_start = 1

        # 提取正文
        body = "\n".join(lines[body_start:]).strip()

        meta = SkillMeta.from_dict(data, filepath)
        return meta, body

    @staticmethod
    def _parse_yaml_lines(fm_lines: list[str], data: dict[str, Any]) -> None:
        """解析 YAML 键值对行到 data 字典。

        支持简单 key: value 格式，不带嵌套结构。
        值支持：无引号字符串、双引号字符串、单引号字符串、布尔值、数字。
        """
        bool_map = {"true": True, "false": False, "yes": True, "no": False}
        for line in fm_lines:
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if ":" not in stripped:
                continue

            key, _, raw_val = stripped.partition(":")
            key = key.strip().replace("-", "_")  # YAML key 中的连字符转下划线
            val = raw_val.strip()

            if not val:
                data[key] = ""
                continue

            # 去除引号
            if (val.startswith('"') and val.endswith('"')) or \
               (val.startswith("'") and val.endswith("'")):
                val = val[1:-1]
            elif val.lower() in bool_map:
                val = bool_map[val.lower()]
            else:
                try:
                    val = int(val)
                except ValueError:
                    try:
                        val = float(val)
                    except ValueError:
                        pass

            data[key] = val

    # ── SKILL.md 包加载 ────────────────────────────────────────

    def _load_skill_markdown_package(self, skill_dir: Path) -> SkillMeta | None:
        """从只有 SKILL.md 的目录加载 Skill 包（instruction 模式）。

        检测 skill_dir 下是否存在 SKILL.md / skill.md，
        解析 YAML frontmatter 构建 metadata。

        Args:
            skill_dir: 包含 SKILL.md 的目录

        Returns:
            SkillMeta 实例（mode=instruction），加载失败返回 None
        """
        skill_md_path = skill_dir / "SKILL.md"
        if not skill_md_path.exists():
            skill_md_path = skill_dir / "skill.md"
            if not skill_md_path.exists():
                return None

        content = self._read_source(skill_md_path)
        if content is None:
            return None

        # 解析 YAML frontmatter
        meta, md_body = self._extract_yaml_frontmatter(content, skill_md_path)

        # 设置为 instruction 模式
        meta.mode = "instruction"
        meta.language = ""
        meta.skill_md_path = skill_md_path

        # 如果未取名，使用目录名
        if not meta.name:
            meta.name = skill_dir.name

        # 缓存纯净 Markdown 正文（供 get_skill_code 返回）
        self._clean_codes[meta.name] = md_body

        # 校验
        try:
            validate_skill_meta(meta)
        except SkillValidationError as e:
            logger.warning(f"SKILL.md 包 '{skill_dir.name}' 校验失败: {e}")
            return None

        logger.info(
            f"Skill 已注册: {meta.name} (instruction)"
            f" — {meta.description or '无描述'}"
        )
        return meta

    def _load_skill_package(self, skill_dir: Path) -> SkillMeta | None:
        """从包目录加载 Skill（data/skills/my_skill/skill.json + main.py）。

        Args:
            skill_dir: Skill 包目录的 Path

        Returns:
            SkillMeta 实例，加载失败返回 None
        """
        json_path = skill_dir / "skill.json"
        if not json_path.exists():
            logger.debug(f"跳过目录 '{skill_dir.name}'：缺少 skill.json")
            return None

        # 查找源码文件
        source_path: Path | None = None
        for candidate in ("main.py", f"{skill_dir.name}.py"):
            candidate_path = skill_dir / candidate
            if candidate_path.exists():
                source_path = candidate_path
                break

        if source_path is None:
            logger.warning(f"Skill 包 '{skill_dir.name}' 缺少源码文件 (main.py)")
            return None

        # 加载元数据
        try:
            meta = SkillMeta.from_json(json_path, source_path)
        except SkillValidationError as e:
            logger.warning(f"Skill 包 '{skill_dir.name}' 元数据加载失败: {e}")
            return None

        # 如果 skill.json 未指定 name，使用目录名
        if not meta.name:
            meta.name = skill_dir.name

        # ── SKILL.md frontmatter 增强（可选） ──────────────
        skill_md_candidates = [skill_dir / "SKILL.md", skill_dir / "skill.md"]
        for md_path in skill_md_candidates:
            if md_path.exists():
                md_content = self._read_source(md_path)
                if md_content is not None:
                    fm_data: dict[str, Any] = {}
                    lines = md_content.split("\n")
                    if lines and lines[0].strip() == "---":
                        end_idx = -1
                        for i in range(1, len(lines)):
                            if lines[i].strip() == "---":
                                end_idx = i
                                break
                        if end_idx > 0:
                            self._parse_yaml_lines(lines[1:end_idx], fm_data)
                            # 只覆盖辅助字段，不覆盖 skill.json 的核心字段；
                            # frontmatter 未写的键保留 skill.json 已配置的值
                            meta.description = fm_data.get("description", meta.description)
                            meta.description_zh = fm_data.get("description_zh", meta.description_zh)
                            meta.description_ja = fm_data.get("description_ja", meta.description_ja)
                            meta.user_invocable = fm_data.get("user_invocable", meta.user_invocable)
                            meta.disable_model_invocation = fm_data.get(
                                "disable_model_invocation", meta.disable_model_invocation
                            )
                    # 仅在内容成功读取后才设置 skill_md_path
                    meta.skill_md_path = md_path
                break

        # 校验元数据
        try:
            validate_skill_meta(meta)
        except SkillValidationError as e:
            logger.warning(f"Skill 包 '{meta.name}' 校验失败: {e}")
            return None

        # AST 分析（仅 Python）
        if meta.language == "python":
            meta.ast_verified = self._perform_ast_analysis_for_meta(meta)

        logger.info(
            f"Skill 已注册: {meta.name} ({meta.language})"
            f"{' [AST 已验证]' if meta.ast_verified else ' [AST 未验证]'}"
            f" — {meta.description or '无描述'}"
        )
        return meta

    def _load_skill_single_file(self, filepath: Path) -> SkillMeta | None:
        """从单文件加载 Skill（data/skills/my_skill.py）。

        单文件格式使用文件头部 JSON 注释块来定义元数据：
            # skill.json
            # { "name": "my_skill", "language": "python", ... }
            ---
            def main(args):
                ...

        如果未发现元数据注释，使用默认值填充。

        Args:
            filepath: .py 文件的 Path

        Returns:
            SkillMeta 实例，加载失败返回 None
        """
        source_code = self._read_source(filepath)
        if source_code is None:
            return None

        # 尝试从文件头部提取元数据注释，同时获取纯净源码
        meta, clean_code = self._extract_meta_from_comments(source_code, filepath)

        # 校验元数据
        try:
            validate_skill_meta(meta)
        except SkillValidationError as e:
            logger.warning(f"Skill 文件 '{filepath.name}' 校验失败: {e}")
            return None

        # 缓存纯净源码
        self._clean_codes[meta.name] = clean_code

        # AST 分析（仅 Python，使用纯净源码）
        if meta.language == "python":
            meta.ast_verified = perform_ast_analysis(clean_code)

        logger.info(
            f"Skill 已注册: {meta.name} ({meta.language})"
            f"{' [AST 已验证]' if meta.ast_verified else ' [AST 未验证]'}"
            f" — {meta.description or '无描述'}"
        )
        return meta

    def _extract_meta_from_comments(self, source_code: str, filepath: Path) -> tuple:
        """从源码头部注释中提取元数据，并返回纯净源码。

        解析格式：
            # skill.json
            # { "name": "...", "language": "...", ... }
            ---  # 分隔符，之后的为源码

        如果未找到元数据注释，使用默认值。

        Args:
            source_code: 源码文本
            filepath: 文件路径

        Returns:
            (SkillMeta 实例, 纯净源码字符串)
        """
        # 默认元数据
        data: dict[str, Any] = {
            "name": filepath.stem,
            "language": "python",
        }

        lines = source_code.split("\n")
        in_meta = False
        meta_lines: list[str] = []
        header_end_line = 0  # 元数据头结束的行号

        for i, line in enumerate(lines):
            stripped = line.strip()

            if stripped == "# skill.json":
                in_meta = True
                continue

            if in_meta:
                if stripped.startswith("---"):
                    header_end_line = i + 1  # 跳过 --- 这一行
                    break
                if stripped.startswith("# "):
                    meta_lines.append(stripped[2:])
                elif stripped.startswith("#"):
                    meta_lines.append(stripped[1:])
                elif stripped == "":
                    continue  # 允许元数据块中的空行
                else:
                    # 不是注释行也不是空行，结束元数据解析
                    header_end_line = i
                    break

        if meta_lines:
            meta_text = "\n".join(meta_lines)
            try:
                parsed = json.loads(meta_text)
                if isinstance(parsed, dict):
                    data.update(parsed)
            except json.JSONDecodeError:
                logger.debug(f"Skill 文件 '{filepath.name}' 元数据注释解析失败，使用默认值")

        # 提取纯净源码（去除元数据头）
        clean_code = source_code
        if header_end_line > 0:
            clean_lines = lines[header_end_line:]
            clean_code = "\n".join(clean_lines).strip()

        meta = SkillMeta.from_dict(data, filepath)
        return meta, clean_code

    # ── AST 分析入口 ────────────────────────────────────────

    def _perform_ast_analysis_for_meta(self, meta: SkillMeta) -> bool:
        """对 SkillMeta 对应的源码执行 AST 静态分析。

        Args:
            meta: 待分析的 SkillMeta

        Returns:
            True 表示通过分析
        """
        source_code = self._read_source(meta.source_path)
        if source_code is None:
            return False

        try:
            result = perform_ast_analysis(source_code)
            if result:
                logger.debug(f"AST 分析通过: {meta.name}")
            else:
                logger.warning(f"AST 分析未通过: {meta.name}")
            return result
        except Exception as e:
            logger.warning(f"AST 分析异常 [{meta.name}]: {e}")
            return False

    # ── 查询接口 ────────────────────────────────────────────

    def get_skill(self, name: str) -> SkillMeta | None:
        """根据名称获取已注册的 Skill 元数据。

        Args:
            name: Skill 名称

        Returns:
            SkillMeta 实例，未找到返回 None
        """
        return self._skills.get(name)

    def list_skills(self) -> list[SkillMeta]:
        """返回所有已注册的 Skill 元数据列表。"""
        return list(self._skills.values())

    def get_skill_code(self, name: str) -> str | None:
        """获取指定 Skill 的源码文本。

        Args:
            name: Skill 名称

        Returns:
            源码字符串，未找到 Skill 或读取失败返回 None
        """
        meta = self._skills.get(name)
        if meta is None:
            return None

        # 优先使用缓存的纯净源码（单文件格式已去除元数据头）
        if name in self._clean_codes:
            return self._clean_codes[name]

        # 包格式直接从文件读取
        return self._read_source(meta.source_path)

    def get_skill_names(self) -> list[str]:
        """返回所有已注册的 Skill 名称列表。"""
        return list(self._skills.keys())

    # ── 热加载 ──────────────────────────────────────────────

    def start_watcher(self) -> None:
        """启动热加载监听器。

        优先尝试使用 watchdog（如果已安装），否则使用轮询方式。
        监听 skills_dir 目录的文件变化，自动重新发现 Skill。
        """
        if self._watcher_thread is not None and self._watcher_thread.is_alive():
            logger.debug("Skill 热加载监听器已在运行")
            return

        self._watcher_stop_event.clear()

        # 尝试使用 watchdog
        if self._try_start_watchdog():
            return

        # 回退到轮询方式
        logger.info(
            f"Skill 热加载: 启用轮询模式 (间隔 {self._poll_interval}s)"
        )
        self._watcher_thread = threading.Thread(
            target=self._polling_loop,
            name="skill-watcher-poll",
            daemon=True,
        )
        self._watcher_thread.start()

    def _try_start_watchdog(self) -> bool:
        """尝试使用 watchdog 库启动文件系统监听。

        Returns:
            True 表示成功使用 watchdog 启动
        """
        try:
            from watchdog.events import (  # type: ignore[import]
                FileSystemEventHandler,
            )
            from watchdog.observers import Observer  # type: ignore[import]
        except ImportError:
            logger.debug("watchdog 库未安装，使用轮询模式")
            return False

        class SkillDirHandler(FileSystemEventHandler):
            def __init__(self, registry: "SkillRegistry"):
                self.registry = registry
                self._interested_suffixes: tuple[str, ...] = (".py", ".json", ".md")

            def on_modified(self, event):
                if not event.is_directory and str(event.src_path).endswith(self._interested_suffixes):
                    logger.debug(f"Skill 文件变化: {event.src_path}")
                    self.registry.discover()

            def on_created(self, event):
                if not event.is_directory and str(event.src_path).endswith(self._interested_suffixes):
                    logger.debug(f"Skill 文件创建: {event.src_path}")
                    self.registry.discover()
                elif event.is_directory:
                    # 新 skill 包目录（SKILL.md 包）创建，触发重新发现
                    dir_name = Path(str(event.src_path)).name
                    if not dir_name.startswith("_"):
                        logger.debug(f"Skill 目录创建: {event.src_path}")
                        self.registry.discover()

            def on_deleted(self, event):
                if not event.is_directory and str(event.src_path).endswith(self._interested_suffixes):
                    logger.debug(f"Skill 文件删除: {event.src_path}")
                    self.registry.discover()
                elif event.is_directory:
                    # skill 包目录删除，触发重新发现
                    dir_name = Path(str(event.src_path)).name
                    if not dir_name.startswith("_"):
                        logger.debug(f"Skill 目录删除: {event.src_path}")
                        self.registry.discover()

        try:
            event_handler = SkillDirHandler(self)
            self._watchdog_observer = Observer()
            self._watchdog_observer.schedule(
                event_handler,
                str(self._skills_dir),
                recursive=True,
            )
            self._watchdog_observer.start()
            logger.info("Skill 热加载: 已启用 watchdog 监听")
            return True
        except Exception as e:
            logger.warning(f"watchdog 启动失败，回退到轮询: {e}")
            return False

    def _polling_loop(self) -> None:
        """轮询监听线程主循环。

        定期检查技能目录中文件的变化时间戳，
        若有变化则触发重新发现。
        """
        while not self._watcher_stop_event.is_set():
            if self._has_directory_changed():
                logger.debug("Skill 目录变化，触发重新发现")
                try:
                    self.discover()
                except Exception as e:
                    logger.error(f"Skill 热加载重新发现失败: {e}")
            self._watcher_stop_event.wait(self._poll_interval)

    def _has_directory_changed(self) -> bool:
        """检查 skills_dir 目录是否有文件变化。

        Returns:
            True 表示有变化
        """
        # 与 discover 共用锁：两者都会写 _file_mtimes，
        # 不加锁时轮询线程与 discover 交错会触发 dict 并发修改异常
        with self._lock:
            if not self._skills_dir.exists():
                return False

            current_mtimes: dict[str, float] = {}

            # 收集目录下所有 .py / .json / .md 文件以及子目录的修改时间
            for entry in self._skills_dir.rglob("*"):
                if entry.is_file() and entry.suffix in (".py", ".json", ".md"):
                    try:
                        current_mtimes[str(entry)] = entry.stat().st_mtime
                    except OSError:
                        continue

            # 比较与缓存的时间戳
            if set(current_mtimes.keys()) != set(self._file_mtimes.keys()):
                self._file_mtimes = current_mtimes
                return True

            for path_key, mtime in current_mtimes.items():
                if self._file_mtimes.get(path_key) != mtime:
                    self._file_mtimes = current_mtimes
                    return True

            return False

    def stop_watcher(self) -> None:
        """停止热加载监听器。"""
        # 停止 watchdog（如果已启动）
        if hasattr(self, "_watchdog_observer"):
            try:
                self._watchdog_observer.stop()
                self._watchdog_observer.join(timeout=3)
                logger.info("Skill 热加载: watchdog 已停止")
            except Exception as e:
                logger.warning(f"停止 watchdog 失败: {e}")

        # 停止轮询线程
        if self._watcher_thread is not None:
            self._watcher_stop_event.set()
            self._watcher_thread.join(timeout=3)
            self._watcher_thread = None
            logger.info("Skill 热加载: 轮询已停止")

    # ── 辅助方法 ────────────────────────────────────────────

    @staticmethod
    def _read_source(source_path: Path) -> str | None:
        """读取源码文件内容。

        Args:
            source_path: 文件路径

        Returns:
            文件内容字符串，读取失败返回 None
        """
        try:
            return source_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            logger.debug(f"源码文件不存在: {source_path}")
            return None
        except OSError as e:
            logger.warning(f"读取源码文件失败 {source_path}: {e}")
            return None

    def __len__(self) -> int:
        return len(self._skills)

    def __contains__(self, name: str) -> bool:
        return name in self._skills
