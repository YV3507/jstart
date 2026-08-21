# core/services/skill_runner.py
"""
Skills 执行基础设施（skill 注册表 + 子进程池单例）。

Skill 是用户自定义的可执行代码片段，通过 SkillRegistry 发现和注册，
在隔离的 Worker 进程中执行以实现安全隔离。

本模块持有两个全局单例与配置辅助，**不是 Agent 工具**：
  - skill_registry       — SkillRegistry 全局单例（首次导入自动初始发现）
  - skill_process_pool   — SkillProcessPool 全局单例（lazy start，首次
                           async_execute 时自动派生 Worker）
  - get_skill_config()   — Skills 沙箱配置视图（热重载感知）
  - ensure_registry_dir()— 按配置重建注册表（SKILL_DIR 为需重启字段）

Agent 工具本体（SkillExecutionTool）位于 core/tools/skill_execution.py，
消费本模块的单例；进程退出 / 热重载时由 Application 调用
skill_process_pool.shutdown() 清理。
"""

from base.config_view_base import get_config_view
from core.config_view import SkillConfig
from skills.executor import SkillProcessPool
from skills.registry import SkillRegistry
from utils.infra.logger import logger

# ── 全局单例 ──────────────────────────────────────────────────────────

skill_registry: SkillRegistry = SkillRegistry()
"""SkillRegistry 全局单例。首次导入时自动执行一次初始发现。"""

skill_process_pool: SkillProcessPool = SkillProcessPool()
"""SkillProcessPool 全局单例（lazy start）。首次 async_execute 时自动派生 Worker。"""


def get_skill_config() -> SkillConfig:
    """Skills 沙箱配置视图（热重载感知，禁止在模块级调用）。"""
    return get_config_view(SkillConfig)


def ensure_registry_dir() -> None:
    """按配置应用 Skill 目录（SKILL_DIR 为需重启字段）。

    仅在首次执行时重建一次注册表：配置目录与当前注册表目录不一致时
    重建。非 SkillRegistry 实例（如测试注入的 Mock）直接跳过。
    """
    global skill_registry
    if not isinstance(skill_registry, SkillRegistry):
        return
    cfg_dir = str(get_skill_config().skill_dir or "").strip()
    if cfg_dir and str(skill_registry.skills_dir) != cfg_dir:
        logger.info(
            f"skill_runner: Skill 目录配置为 '{cfg_dir}'，"
            f"重建注册表（原 '{skill_registry.skills_dir}'）"
        )
        skill_registry = SkillRegistry(skills_dir=cfg_dir)
