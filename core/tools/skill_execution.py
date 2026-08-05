"""
SkillExecutionTool — Agent 工具，用于执行用户自定义 Skills。

Skill 是用户自定义的可执行代码片段，通过 SkillRegistry 发现和注册，
在隔离的 Worker 进程中执行以实现安全隔离。

依赖：
  - SkillRegistry（全局单例）：管理 Skill 元数据和源码
  - SkillProcessPool（全局单例，lazy start）：提供子进程执行能力

使用方式（Agent 自动调用）：
  LLM 生成工具调用请求 → Agent 执行 execute_skill → 返回结果
"""

import json
from typing import Any

from base.config_view_base import get_config_view
from core.config_view import SkillConfig
from core.tools.base import BaseTool
from skills.executor import SkillProcessPool
from skills.registry import SkillRegistry
from utils.infra.logger import logger

# ── 全局单例 ──────────────────────────────────────────────────────────

skill_registry: SkillRegistry = SkillRegistry()
"""SkillRegistry 全局单例。首次导入时自动执行一次初始发现。"""

skill_process_pool: SkillProcessPool = SkillProcessPool()
"""SkillProcessPool 全局单例（lazy start）。首次 async_execute 时自动派生 Worker。"""


def _get_cfg() -> SkillConfig:
    """Skills 沙箱配置视图（热重载感知，禁止在模块级调用）。"""
    return get_config_view(SkillConfig)


def _ensure_registry_dir() -> None:
    """按配置应用 Skill 目录（SKILL_DIR 为需重启字段）。

    仅在首次执行时重建一次注册表：配置目录与当前注册表目录不一致时
    重建。非 SkillRegistry 实例（如测试注入的 Mock）直接跳过。
    """
    global skill_registry
    if not isinstance(skill_registry, SkillRegistry):
        return
    cfg_dir = str(_get_cfg().skill_dir or "").strip()
    if cfg_dir and str(skill_registry.skills_dir) != cfg_dir:
        logger.info(
            f"SkillExecutionTool: Skill 目录配置为 '{cfg_dir}'，"
            f"重建注册表（原 '{skill_registry.skills_dir}'）"
        )
        skill_registry = SkillRegistry(skills_dir=cfg_dir)


class SkillExecutionTool(BaseTool):
    """执行用户自定义 Skills 的 Agent 工具。

    通过 SkillRegistry 查询 Skill 元数据和源码，
    调用 SkillProcessPool 在隔离 Worker 进程中执行。
    """

    name = "execute_skill"
    description = (
        "执行名为 {skill_name} 的技能（Skill）。"
        "Skill 是用户自定义的代码片段，可以处理文本、计算数据等。"
        "参数 args 为 JSON 字符串，传递给 Skill 的 main() 函数。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "skill_name": {
                "type": "string",
                "description": "要执行的技能名称",
            },
            "args": {
                "type": "string",
                "description": "传递给技能参数的 JSON 字符串，如 '{\"input\": \"hello\"}'",
                "default": "{}",
            },
        },
        "required": ["skill_name"],
    }

    # Skills 输出是自定义代码结果，RTK 通用裁剪可能破坏其格式和内容
    enable_rtk: bool = False

    DEFAULT_MAX_RESULT_CHARS: int = 5000
    """结果截断阈值。超过此字符数时输出预览摘要+截断提示。"""

    async def execute(self, skill_name: str, args: str = "{}", **kwargs) -> str:  # type: ignore[override]
        """执行指定的 Skill。

        Args:
            skill_name: 要执行的 Skill 名称
            args: 传递参数的 JSON 字符串

        Returns:
            执行结果文本或错误信息
        """
        # ── 0. 全局开关（SKILL_ENABLED，热重载生效）─────────────
        cfg = _get_cfg()
        if not cfg.skill_enabled:
            logger.warning(
                f"SkillExecutionTool: 拒绝执行技能 '{skill_name}' — "
                "Skill 沙箱执行已禁用（SKILL_ENABLED=False）"
            )
            return (
                "技能执行已被管理员禁用"
                "（配置 SKILL_ENABLED 为 False，关闭了 Skills 沙箱执行系统）"
            )

        # ── 1. 解析参数 ──────────────────────────────────────────
        args_dict: dict[str, Any]
        try:
            if isinstance(args, str):
                args_dict = json.loads(args) if args.strip() else {}
            else:
                args_dict = args
        except json.JSONDecodeError as e:
            logger.warning(f"SkillExecutionTool 参数解析失败: {e}")
            return (
                f"参数解析失败：args 不是有效的 JSON 字符串 — {e}\n"
                f'请确保 args 是合法的 JSON 格式，如 {{"input": "hello"}}'
            )

        if not isinstance(args_dict, dict):
            return (
                f"参数格式错误：args 解析后不是对象类型 (dict)，"
                f"实际类型为 {type(args_dict).__name__}"
            )

        # ── 2. 查询 SkillRegistry ──────────────────────────────
        global skill_registry
        # SKILL_DIR 为需重启字段：首次执行时按配置重建注册表
        _ensure_registry_dir()
        meta = skill_registry.get_skill(skill_name)
        if meta is None:
            # 尝试重新发现（应对首次调用时尚未扫描的场景）
            discovered = skill_registry.discover()
            logger.debug(
                f"SkillExecutionTool: 重新发现后新增 {discovered} 个 Skill"
            )
            meta = skill_registry.get_skill(skill_name)
            if meta is None:
                available = ", ".join(skill_registry.get_skill_names()) or "（无可用技能）"
                return (
                    f"未找到技能 '{skill_name}'。\n"
                    f"当前可用技能：{available}"
                )

        logger.info(
            f"SkillExecutionTool: 执行技能 '{skill_name}' "
            f"(模式={meta.mode}, 语言={meta.language}, 超时={meta.timeout}s)"
        )

        # ── 3. instruction 模式：直接返回 Markdown 内容 ──────────
        if meta.mode == "instruction":
            logger.info(
                f"SkillExecutionTool: 返回指令技能 '{skill_name}' 的 Markdown 内容"
            )
            content = skill_registry.get_skill_code(skill_name)
            if content is None:
                return f"无法读取技能 '{skill_name}' 的内容。"
            return content

        # ── 4. 获取源码（executable 模式） ──────────────────────
        code = skill_registry.get_skill_code(skill_name)
        if code is None:
            return f"无法读取技能 '{skill_name}' 的源码，请检查技能文件是否完整。"

        # ── 5. 应用安全沙箱（L1 AST 变换 / Shell 过滤 + L3 资源限制）──
        from skills.sandbox import apply_sandbox

        # 全局超时/内存上限（SKILL_WORKER_TIMEOUT / SKILL_WORKER_MEMORY_MB，
        # 热重载生效）：skill.json 指定值不得超过全局配置
        timeout = meta.timeout
        if cfg.skill_worker_timeout and cfg.skill_worker_timeout > 0:
            timeout = min(timeout, cfg.skill_worker_timeout)
        memory_mb = meta.memory_limit_mb
        if cfg.skill_worker_memory_mb and cfg.skill_worker_memory_mb > 0:
            memory_mb = min(memory_mb, cfg.skill_worker_memory_mb)
        safe_code = apply_sandbox(
            code=code,
            timeout=timeout,
            memory_mb=memory_mb,
            language=meta.language,
            ast_verified=meta.ast_verified,
        )

        # ── 6. 执行 ──────────────────────────────────────────────
        global skill_process_pool
        # SKILL_MAX_WORKERS 为需重启字段：池未启动时应用配置，启动后需重启
        skill_process_pool.apply_config(max_workers=cfg.skill_max_workers)
        result = await skill_process_pool.async_execute(
            code=safe_code,
            args=args_dict,
            timeout=timeout,
            # shell Skill 走 sh -c 执行分支；Python Skill 走 exec() 分支
            cmd_type="exec_shell" if meta.language == "shell" else "exec",
        )

        # ── 7. 处理执行结果 ──────────────────────────────────────
        if result.get("ok"):
            raw_output = result.get("result", "")
            output = str(raw_output) if raw_output is not None else "（无返回结果）"

            # 截断过长的输出
            if len(output) > self.DEFAULT_MAX_RESULT_CHARS:
                preview = output[: self.DEFAULT_MAX_RESULT_CHARS]
                output = (
                    f"{preview}\n\n"
                    f"...（结果已截断，共 {len(output)} 字符，"
                    f"仅显示前 {self.DEFAULT_MAX_RESULT_CHARS} 字符）"
                )
            return output
        error = result.get("error", "UnknownError")
        stderr = result.get("stderr", "")
        error_msg = f"技能执行失败：{error}"
        if stderr:
            # stderr 可能过长，做合理截断
            stderr_truncated = (
                stderr[:2000] + "\n...（错误信息已截断）"
                if len(stderr) > 2000
                else stderr
            )
            error_msg += f"\n错误详情：{stderr_truncated}"
        logger.warning(
            f"SkillExecutionTool: 技能 '{skill_name}' 执行失败 — {error}"
        )
        return error_msg


# 全局单例
skill_execution_tool = SkillExecutionTool()
