#!/usr/bin/env python3
# tests/test_config_view_coverage.py
"""
测试所有 ConfigView 类与其客户端模块的字段覆盖完整性。

每个模块通过 _get_cfg().xxx 或 cfg = _get_cfg(); cfg.xxx 访问的字段
必须在对应的 ConfigView 类中声明。防止类似 NetworkConfig 缺失
container_host_home_map 的 Bug 再次发生。
"""

import re
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from base.config_views.service_configs import (
    AgentServiceConfig,
    AuditServiceConfig,
    ImageCaptionServiceConfig,
    LLMServiceConfig,
    MemoryServiceConfig,
    OCRServiceConfig,
)
from base.config_views.system_configs import (
    ContextConfig,
    ContextManagerConfig,
    EntryConfig,
    HandlerConfig,
    MessageContextConfig,
    NetworkConfig,
    SecurityScanConfig,
    SkillConfig,
    ToolConfig,
    WebUIConfig,
)

# =============================================================================
# ConfigView → 客户端模块映射表
# 每个条目：ConfigView 类 → 该 ConfigView 的客户端模块文件列表（相对项目根）
# =============================================================================

CONFIG_VIEW_CLIENTS: dict[type, list[Path]] = {
    NetworkConfig: [
        Path("utils/text/meme_utils.py"),
        Path("utils/media/media.py"),
        Path("utils/throttle/throttle.py"),
        Path("utils/network/rerank.py"),
        Path("utils/network/aliyun_iqs.py"),
        Path("pipeline/steps/image_processing.py"),
    ],
    ToolConfig: [
        Path("core/tools/web_search.py"),
        Path("core/tools/search_memory.py"),
        Path("core/tools/generate_image.py"),
        Path("core/services/agent.py"),
    ],
    SkillConfig: [
        Path("core/tools/skill_execution.py"),
    ],
    LLMServiceConfig: [
        Path("core/services/llm.py"),
    ],
    MemoryServiceConfig: [
        Path("core/services/memory.py"),
        Path("memory/base.py"),
        Path("memory/chroma_backend.py"),
        Path("memory/file_backend.py"),
        Path("memory/file_maintenance.py"),
    ],
    ContextConfig: [
        Path("pipeline/parser.py"),
        Path("pipeline/message_sender.py"),
        Path("commands/meme_user.py"),
    ],
    MessageContextConfig: [
        Path("pipeline/message_context.py"),
    ],
    ContextManagerConfig: [
        Path("pipeline/manager.py"),
    ],
    AgentServiceConfig: [
        Path("core/services/agent.py"),
    ],
    OCRServiceConfig: [
        Path("core/services/ocr.py"),
    ],
    AuditServiceConfig: [
        Path("core/services/audit.py"),
    ],
    ImageCaptionServiceConfig: [
        Path("core/services/image_caption.py"),
    ],
    SecurityScanConfig: [
        Path("pipeline/security.py"),
    ],
    HandlerConfig: [
        Path("handlers/message.py"),
        Path("handlers/collector.py"),
        Path("handlers/poke.py"),
        Path("commands/actions.py"),
        Path("commands/meme_admin.py"),
        Path("utils/infra/decorators.py"),
    ],
    EntryConfig: [
        Path("config/logging_config.py"),
        Path("bot.py"),
        Path("commands/meme_user.py"),
    ],
    WebUIConfig: [
        Path("webui/api/status.py"),
        Path("webui/api/meme.py"),
        Path("webui/api/auth.py"),
        Path("webui/server.py"),
        Path("webui/api/test_endpoints.py"),
        Path("webui/api/app_version.py"),
    ],
}

ALL_CONFIG_VIEWS: list[type] = list(CONFIG_VIEW_CLIENTS.keys())


def get_declared_fields(config_view_cls: type) -> set[str]:
    """获取 ConfigView 通过 _FIELD_NAMES 声明的所有字段名"""
    if config_view_cls._FIELD_NAMES is None:  # type: ignore[attr-defined]
        return set()
    return set(config_view_cls._FIELD_NAMES)


def _find_get_cfg_vars(content: str) -> set[str]:
    """找出所有从 _get_cfg() 或 self._get_cfg() 赋值的变量名"""
    vars_set = set()
    # 匹配: xxx = _get_cfg() 或 xxx = self._get_cfg()
    for m in re.finditer(
        r"(?:^|\n)\s*(\w+)\s*=\s*(?:self\.)?_get_cfg\(\)",
        content,
    ):
        vars_set.add(m.group(1))
    return vars_set


def _extract_direct_fields(content: str) -> set[str]:
    """从 _get_cfg().xxx 和 self._get_cfg().xxx 模式中提取字段名"""
    fields = set()
    for m in re.finditer(r"(?:self\.)?_get_cfg\(\)\.(\w+)", content):
        fields.add(m.group(1))
    return fields


def _extract_indirect_fields(content: str, var_names: set[str]) -> set[str]:
    """
    从间接模式中提取字段名。
    对于每个 var_name，找到所有 var_name.xxx 的访问（排除方法调用如 var_name.xxx()）。
    使用 (?<!from ) 负向后顾排除 import 语句（如 from core.config_view import ...）。
    """
    fields = set()
    for var_name in var_names:
        for m in re.finditer(rf"(?<!from )\b{re.escape(var_name)}\.(\w+)\b(?!\s*\()", content):
            fields.add(m.group(1))
    return fields


def get_accessed_fields(filepath: Path) -> set[str]:
    """
    扫描模块文件，找出所有通过 _get_cfg() 的字段访问。
    包括：_get_cfg().xxx, self._get_cfg().xxx, cfg.xxx（cfg = _get_cfg()）
    """
    if not filepath.exists():
        return set()

    content = filepath.read_text(encoding="utf-8")

    # 1. 直接访问: _get_cfg().xxx, self._get_cfg().xxx
    direct_fields = _extract_direct_fields(content)

    # 2. 间接访问: 找到所有变量绑定，然后找变量.field
    cfg_vars = _find_get_cfg_vars(content)
    indirect_fields = _extract_indirect_fields(content, cfg_vars)

    return direct_fields | indirect_fields


def get_all_settings_fields() -> set[str]:
    """获取全局 Settings 的所有字段名"""
    from config.config_loader import Settings
    return set(Settings.model_fields.keys())


# =============================================================================
# 测试用例
# =============================================================================

class TestConfigViewFieldCoverage(unittest.TestCase):
    """验证所有模块通过 _get_cfg() 访问的字段都在对应 ConfigView 中声明。"""

    def test_all_modules_field_coverage(self):
        """
        每个客户端模块的字段访问必须在其关联的 ConfigView 中有声明。

        关联规则：一个模块可能使用多个 ConfigView（如 agent.py 同时使用
        AgentServiceConfig 和 ToolConfig）。扫描到的字段只要在任意一个
        关联 ConfigView 中声明即视为合法。
        """
        # 构建 file → [config_view_cls, ...] 的反向映射
        file_to_views: dict[Path, list[type]] = {}
        for config_view_cls, client_modules in CONFIG_VIEW_CLIENTS.items():
            for module_rel in client_modules:
                if module_rel not in file_to_views:
                    file_to_views[module_rel] = []
                file_to_views[module_rel].append(config_view_cls)

        errors: list[str] = []
        for module_rel, config_view_classes in file_to_views.items():
            filepath = PROJECT_ROOT / module_rel
            if not filepath.exists():
                errors.append(f"文件不存在: {module_rel}")
                continue

            accessed = get_accessed_fields(filepath)
            if not accessed:
                continue

            # 该文件关联的所有 ConfigView 的字段并集
            all_declared: set[str] = set()
            for cv_cls in config_view_classes:
                all_declared |= get_declared_fields(cv_cls)

            missing = accessed - all_declared
            if missing:
                viewed_name = " / ".join(cv.__name__ for cv in config_view_classes)
                errors.append(
                    f"[{viewed_name}] {module_rel} 访问了 ConfigView 未声明的字段: "
                    + ", ".join(sorted(missing))
                )

        if errors:
            self.fail(
                f"发现 {len(errors)} 个 ConfigView 字段覆盖问题:\n"
                + "\n".join(errors)
            )


class TestConfigViewFieldsInSettings(unittest.TestCase):
    """验证所有 ConfigView 中声明的字段在全局 Settings 中都有对应字段。"""

    def test_all_configview_fields_exist_in_settings(self):
        """每个 ConfigView 字段必须在 Settings.model_fields 中存在。"""
        settings_fields = get_all_settings_fields()
        errors: list[str] = []

        for config_view_cls in ALL_CONFIG_VIEWS:
            view_name = config_view_cls.__name__
            declared = get_declared_fields(config_view_cls)
            missing = declared - settings_fields
            if missing:
                errors.append(
                    f"[{view_name}] 以下字段在 Settings 中不存在: "
                    + ", ".join(sorted(missing))
                )

        if errors:
            self.fail(
                f"发现 {len(errors)} 个 ConfigView 字段在 Settings 中缺失:\n"
                + "\n".join(errors)
            )


class TestConfigViewSmoke(unittest.TestCase):
    """ConfigView 类的冒烟测试。"""

    def test_network_config_has_container_fields(self):
        """特别验证 NetworkConfig 有容器路径相关字段。"""
        declared = get_declared_fields(NetworkConfig)
        for required in ("container_host_home_map", "meme_storage_path"):
            self.assertIn(
                required, declared,
                f"NetworkConfig 缺少必要字段: {required}"
            )

    def test_all_configviews_instantiate_via_from_global(self):
        """所有 ConfigView 可以通过 from_global() 正常实例化。"""
        for config_view_cls in ALL_CONFIG_VIEWS:
            view_name = config_view_cls.__name__
            try:
                instance = config_view_cls.from_global()
                self.assertIsInstance(instance, config_view_cls)
            except AttributeError as e:
                self.fail(
                    f"[{view_name}] from_global() 失败，可能 Settings 缺少对应字段: {e}"
                )
            except Exception as e:
                self.fail(f"[{view_name}] from_global() 异常: {e}")


class TestAllGetCfgModulesCovered(unittest.TestCase):
    """验证所有定义了 _get_cfg() 的模块都被 CONFIG_VIEW_CLIENTS 覆盖。"""

    def test_all_get_cfg_modules_listed(self):
        """确保不存在未被测试覆盖的 _get_cfg() 定义模块。"""
        # 收集所有已覆盖的模块路径
        covered_modules: set[Path] = set()
        for modules in CONFIG_VIEW_CLIENTS.values():
            covered_modules.update(modules)

        # 扫描整个项目查找 _get_cfg() 定义
        pattern = re.compile(
            r"^def _get_cfg\(\)",
            re.MULTILINE,
        )
        unlisted: list[Path] = []
        src_dirs = [
            PROJECT_ROOT / "config",
            PROJECT_ROOT / "core",
            PROJECT_ROOT / "utils",
            PROJECT_ROOT / "webui",
        ]
        for src_dir in src_dirs:
            if not src_dir.exists():
                continue
            for pyfile in src_dir.rglob("*.py"):
                try:
                    content = pyfile.read_text(encoding="utf-8")
                except Exception:
                    continue
                if pattern.search(content):
                    rel_path = pyfile.relative_to(PROJECT_ROOT)
                    if rel_path not in covered_modules:
                        # 跳过 __init__.py
                        if rel_path.name == "__init__.py":
                            continue
                        unlisted.append(rel_path)

        if unlisted:
            self.fail(
                "以下模块定义了 _get_cfg() 但未在 CONFIG_VIEW_CLIENTS 中覆盖:\n"
                + "\n".join(f"  - {p}" for p in sorted(unlisted))
            )


class TestGetattrFallbacksDeclared(unittest.TestCase):
    """验证 ``getattr(cfg, "xxx", 默认值)`` 依赖的开关在 ConfigView 中有声明。

    ``getattr(..., 默认值)`` 不会因为 ConfigView 漏声明而报错，默认值会
    静默生效（agent_only_fallback_send 曾因此被误放进 ToolConfig，
    HandlerConfig 读不到、配置页也无法关闭）。此处静态扫描 runner
    中的 getattr 开关，要求 HandlerConfig 真实声明。
    """

    _GETATTR_RE = re.compile(r'getattr\(\s*cfg\s*,\s*"([a-z_][a-z0-9_]*)"')

    def test_runner_getattr_switches_declared_in_config_views(self):
        runner = PROJECT_ROOT / "pipeline" / "runner.py"
        content = runner.read_text(encoding="utf-8")
        keys = set(self._GETATTR_RE.findall(content))
        self.assertTrue(keys, "pipeline/runner.py 未扫描到 getattr(cfg, ...) 开关")
        declared = get_declared_fields(HandlerConfig) | get_declared_fields(MessageContextConfig)
        missing = keys - declared
        self.assertFalse(
            missing,
            "pipeline/runner.py 通过 getattr(cfg, ...) 读取但 HandlerConfig/MessageContextConfig 未声明: "
            + ", ".join(sorted(missing)),
        )

    def test_agent_only_fallback_send_in_handler_config(self):
        """runner 通过 HandlerConfig 读取兜底开关，必须声明在 HandlerConfig。"""
        self.assertIn("agent_only_fallback_send", get_declared_fields(HandlerConfig))


if __name__ == "__main__":
    unittest.main()
