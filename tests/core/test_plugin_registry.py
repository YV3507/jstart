#!/usr/bin/env python3
# tests/core/test_plugin_registry.py
"""
测试插件注册表（core/plugins/registry.py）。

覆盖范围：
  - 手动注册/获取/注销
  - 获取不存在的插件返回 None
  - 启用/禁用过滤（白名单、黑名单、组合）
  - 列表查询
  - 目录发现（包格式、单文件格式、同名优先级）
  - 不存在的目录安全处理
  - name 自动推断
"""
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from typing import Optional
from core.plugins.base import AgentPlugin
from core.plugins.registry import PluginRegistry


# ── 测试用辅助插件 ─────────────────────────────────────────────

class AlphaPlugin(AgentPlugin):
    name = "alpha"
    description = "Alpha 插件"


class BetaPlugin(AgentPlugin):
    name = "beta"
    description = "Beta 插件"


class GammaPlugin(AgentPlugin):
    name = "gamma"
    description = "Gamma 插件"


# ── 核心注册表功能 ─────────────────────────────────────────────

class TestPluginRegistryCore(unittest.TestCase):
    """注册表基本功能测试"""

    def setUp(self):
        from core.plugins.registry import PluginRegistry
        self.registry = PluginRegistry()
        self.registry.register(AlphaPlugin())
        self.registry.register(BetaPlugin())

    def test_register_and_get(self):
        """register + get 验证注册和获取"""
        alpha = self.registry.get("alpha")
        self.assertIsNotNone(alpha)
        self.assertIsInstance(alpha, AlphaPlugin)

    def test_get_nonexistent_returns_none(self):
        """获取不存在的插件返回 None"""
        result = self.registry.get("nonexistent")
        self.assertIsNone(result)

    def test_list_plugins(self):
        """list_plugins 返回所有已注册插件"""
        plugins = self.registry.list_plugins()
        names = {p.name for p in plugins}
        self.assertIn("alpha", names)
        self.assertIn("beta", names)
        self.assertEqual(len(plugins), 2)

    def test_get_enabled_all(self):
        """get_enabled 无过滤时返回全部"""
        enabled = self.registry.get_enabled()
        self.assertEqual(len(enabled), 2)

    def test_unregister(self):
        """unregister 移除插件"""
        self.registry.unregister("alpha")
        self.assertIsNone(self.registry.get("alpha"))
        self.assertEqual(len(self.registry.list_plugins()), 1)

    def test_register_overwrites(self):
        """同名插件注册会覆盖旧实例"""

        class AlphaV2(AgentPlugin):
            name = "alpha"
            version = "2.0.0"

        self.registry.register(AlphaV2())
        alpha = self.registry.get("alpha")
        assert alpha is not None
        self.assertEqual(alpha.version, "2.0.0")


# ── 启用/禁用过滤 ──────────────────────────────────────────────

class TestPluginRegistryFiltering(unittest.TestCase):
    """白名单/黑名单过滤"""

    def setUp(self):
        self.registry = PluginRegistry()
        self.registry.register(AlphaPlugin())
        self.registry.register(BetaPlugin())
        self.registry.register(GammaPlugin())

    def test_enable_list_filters(self):
        """白名单仅返回指定插件"""
        registry = PluginRegistry(enable_list=["alpha", "gamma"])
        registry.register(AlphaPlugin())
        registry.register(BetaPlugin())
        registry.register(GammaPlugin())

        enabled = registry.get_enabled()
        names = {p.name for p in enabled}
        self.assertEqual(names, {"alpha", "gamma"})
        self.assertEqual(len(enabled), 2)

    def test_disable_list_filters(self):
        """黑名单排除指定插件"""
        registry = PluginRegistry(disable_list=["beta"])
        registry.register(AlphaPlugin())
        registry.register(BetaPlugin())
        registry.register(GammaPlugin())

        enabled = registry.get_enabled()
        names = {p.name for p in enabled}
        self.assertEqual(names, {"alpha", "gamma"})
        self.assertEqual(len(enabled), 2)

    def test_disable_overrides_enable(self):
        """黑名单优先级高于白名单"""
        registry = PluginRegistry(
            enable_list=["alpha", "beta"],
            disable_list=["beta"],
        )
        registry.register(AlphaPlugin())
        registry.register(BetaPlugin())
        registry.register(GammaPlugin())

        enabled = registry.get_enabled()
        names = {p.name for p in enabled}
        self.assertEqual(names, {"alpha"})
        self.assertEqual(len(enabled), 1)

    def test_empty_enable_list_returns_all(self):
        """空白名单 = 全部允许"""
        registry = PluginRegistry(enable_list=[])
        registry.register(AlphaPlugin())
        registry.register(BetaPlugin())
        self.assertEqual(len(registry.get_enabled()), 2)

    def test_all_disabled_returns_empty(self):
        """全部被禁用时返回空列表"""
        registry = PluginRegistry(disable_list=["alpha", "beta"])
        registry.register(AlphaPlugin())
        registry.register(BetaPlugin())
        self.assertEqual(len(registry.get_enabled()), 0)


# ── 目录发现 ───────────────────────────────────────────────────

class TestPluginRegistryDiscovery(unittest.TestCase):
    """目录发现功能测试"""

    def setUp(self):
        from core.plugins.registry import PluginRegistry
        self.registry = PluginRegistry()

    def _create_package_plugin(self, tmpdir: Path, name: str, class_name: Optional[str] = None):
        """在 tmpdir 下创建包格式插件：name/__init__.py"""
        pkg_dir = tmpdir / name
        pkg_dir.mkdir(exist_ok=True)
        init_file = pkg_dir / "__init__.py"

        if class_name is None:
            class_name = name.capitalize() + "Plugin"

        init_file.write_text(f"""
from core.plugins.base import AgentPlugin

class {class_name}(AgentPlugin):
    name = "{name}"
    description = "Discovered plugin {name}"
""")
        return pkg_dir

    def _create_file_plugin(self, tmpdir: Path, name: str, class_name: Optional[str] = None):
        """在 tmpdir 下创建单文件插件：name.py"""
        py_file = tmpdir / f"{name}.py"
        if class_name is None:
            class_name = name.capitalize() + "Plugin"

        py_file.write_text(f"""
from core.plugins.base import AgentPlugin

class {class_name}(AgentPlugin):
    name = "{name}"
    description = "File plugin {name}"
""")
        return py_file

    def test_discover_package_format(self):
        """包格式插件被正确发现和注册"""
        with tempfile.TemporaryDirectory() as td:
            tmpdir = Path(td)
            self._create_package_plugin(tmpdir, "hello")
            self._create_package_plugin(tmpdir, "stats")

            import asyncio
            asyncio.run(self.registry.discover_from_directory(str(tmpdir)))

            self.assertIsNotNone(self.registry.get("hello"))
            self.assertIsNotNone(self.registry.get("stats"))
            self.assertEqual(len(self.registry.list_plugins()), 2)

    def test_discover_file_format(self):
        """单文件插件被正确发现和注册"""
        with tempfile.TemporaryDirectory() as td:
            tmpdir = Path(td)
            self._create_file_plugin(tmpdir, "simple")
            self._create_file_plugin(tmpdir, "tiny")

            import asyncio
            asyncio.run(self.registry.discover_from_directory(str(tmpdir)))

            self.assertIsNotNone(self.registry.get("simple"))
            self.assertIsNotNone(self.registry.get("tiny"))
            self.assertEqual(len(self.registry.list_plugins()), 2)

    def test_package_priority_over_file(self):
        """同名包和文件并存时，包优先（文件被忽略）"""
        with tempfile.TemporaryDirectory() as td:
            tmpdir = Path(td)
            # 同时创建包和文件
            self._create_package_plugin(tmpdir, "dual", "DualPackagePlugin")
            self._create_file_plugin(tmpdir, "dual", "DualFilePlugin")

            import asyncio
            asyncio.run(self.registry.discover_from_directory(str(tmpdir)))

            plugin = self.registry.get("dual")
            self.assertIsNotNone(plugin)
            # 应该是包版本（class_name 为 DualPackagePlugin）
            self.assertIsInstance(plugin, AgentPlugin)
            # 验证是包版本的类（通过元数据）
            self.assertEqual(type(plugin).__name__, "DualPackagePlugin")

    def test_discover_nonexistent_directory(self):
        """不存在的目录安全处理，不报错"""
        import asyncio
        try:
            asyncio.run(
                self.registry.discover_from_directory("/nonexistent/path")
            )
        except Exception as e:
            self.fail(f"不存在的目录应安全跳过，不应抛出异常: {e}")

    def test_discover_empty_directory(self):
        """空目录不注册任何插件"""
        with tempfile.TemporaryDirectory() as td:
            import asyncio
            asyncio.run(self.registry.discover_from_directory(str(Path(td))))
            self.assertEqual(len(self.registry.list_plugins()), 0)

    def test_discover_package_with_submodule(self):
        """包格式插件内包含相对导入的子模块"""

        with tempfile.TemporaryDirectory() as td:
            tmpdir = Path(td)
            pkg_dir = tmpdir / "multi_file"
            pkg_dir.mkdir()

            # __init__.py 导入同目录下的 utils
            (pkg_dir / "__init__.py").write_text("""
from core.plugins.base import AgentPlugin
from . import utils

class MultiFilePlugin(AgentPlugin):
    name = "multi_file"
    description = utils.DESCRIPTION
""", encoding="utf-8")
            (pkg_dir / "utils.py").write_text("""
DESCRIPTION = "Multi-file plugin demo"
""", encoding="utf-8")

            import asyncio
            asyncio.run(self.registry.discover_from_directory(str(tmpdir)))

            plugin = self.registry.get("multi_file")
            self.assertIsNotNone(plugin)
            assert plugin is not None
            self.assertEqual(plugin.description, "Multi-file plugin demo")


# ── name 自动推断 ──────────────────────────────────────────────

class TestPluginNameAutoDetect(unittest.TestCase):
    """插件 name 自动推断"""

    def setUp(self):
        from core.plugins.registry import PluginRegistry
        self.registry = PluginRegistry()

    def test_name_from_class_name(self):
        """未设置 name 时从类名推断"""

        class GreetingPlugin(AgentPlugin):
            pass

        self.registry.register(GreetingPlugin())
        plugin = self.registry.get("greeting")
        self.assertIsNotNone(plugin)

    def test_name_explicit_override(self):
        """显式设置 name 时使用显式值"""

        class CustomNamePlugin(AgentPlugin):
            name = "my_custom_name"

        self.registry.register(CustomNamePlugin())
        plugin = self.registry.get("my_custom_name")
        self.assertIsNotNone(plugin)
        # 不应从类名推断
        self.assertIsNone(self.registry.get("custom_name"))


if __name__ == "__main__":
    unittest.main()
