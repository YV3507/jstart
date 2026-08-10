# skills/meta.py
"""
Skill 元数据模型与校验（从 skills/registry.py 拆分）。

收敛 registry.py 中独立的职责：异常类、SkillMeta 数据模型、
元数据校验（validate_skill_meta）。AST 静态分析见 ast_analysis.py。
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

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
            raise SkillValidationError(f"skill.json 格式错误: {e}") from None
        except FileNotFoundError:
            raise SkillValidationError(f"文件不存在: {json_path}") from None
        except OSError as e:
            raise SkillValidationError(f"读取文件失败: {e}") from None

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
        """序列化为字典（用于 skill.json 输出，不包含内部字段）。"""
        d = {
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
