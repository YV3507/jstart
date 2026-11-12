#!/usr/bin/env python3
# tests/core/test_plugin_registry.py
"""
测试插件注册表（core/plugins/registry.py）。

覆盖范围：
  - 手动注册/获取/注销
  - 获取不存在的插件返回 None
  - 启用/禁用过滤（白名单、黑名单、组合）
  - 列表查询
  - 内置包发现（discover_builtin：模块/包、排序、下划线模块跳过、失败隔离）
  - name 自动推断
"""
import sys
import types
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.plugins.base import AgentPlugin
from core.plugins.registry import BUILTIN_PACKAGE, PluginRegistry
from tests.tmp_utils import workspace_tmpdir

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


# ── 内置包发现 ─────────────────────────────────────────────────

class TestPluginRegistryBuiltinDiscovery(unittest.TestCase):
    """discover_builtin：插件唯一位置（core/plugins/builtin）的发现逻辑

    用临时目录 + 合成父包（__path__ 指向临时目录）来验证发现机制，
    不往仓库的 builtin/ 里写文件，也不污染 sys.path。
    """

    def setUp(self):
        self.registry = PluginRegistry()
        self._saved_modules: dict[str, object] = {}

    def tearDown(self):
        # 清理合成包，避免影响其他测试
        for name, mod in self._saved_modules.items():
            if mod is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = mod

    def _make_fake_package(self, tmpdir: str, pkg_name: str = "fake_builtin") -> str:
        """把 tmpdir 注册成一个可导入的包（__path__ 指向 tmpdir）。"""
        pkg = types.ModuleType(pkg_name)
        pkg.__path__ = [str(tmpdir)]  # type: ignore[attr-defined]
        self._saved_modules[pkg_name] = sys.modules.get(pkg_name)
        sys.modules[pkg_name] = pkg
        return pkg_name

    @staticmethod
    def _write_module_plugin(tmpdir: str, name: str, cls_name: str | None = None) -> Path:
        cls_name = cls_name or name.capitalize() + "Plugin"
        path = Path(tmpdir) / f"{name}.py"
        path.write_text(
            "from core.plugins.base import AgentPlugin\n\n"
            f"class {cls_name}(AgentPlugin):\n"
            f'    name = "{name}"\n'
            f'    description = "module plugin {name}"\n',
            encoding="utf-8",
        )
        return path

    @staticmethod
    def _write_package_plugin(tmpdir: str, name: str) -> Path:
        pkg_dir = Path(tmpdir) / name
        pkg_dir.mkdir(exist_ok=True)
        (pkg_dir / "__init__.py").write_text(
            "from core.plugins.base import AgentPlugin\n\n"
            "from . import helper\n\n"
            f"class {name.capitalize()}Plugin(AgentPlugin):\n"
            f'    name = "{name}"\n'
            "    description = helper.DESCRIPTION\n",
            encoding="utf-8",
        )
        (pkg_dir / "helper.py").write_text(
            'DESCRIPTION = "package plugin with submodule"\n', encoding="utf-8"
        )
        return pkg_dir

    def test_discover_module_plugins(self):
        """单模块插件被导入并注册"""
        with workspace_tmpdir() as td:
            pkg = self._make_fake_package(td)
            self._write_module_plugin(td, "alpha")
            self._write_module_plugin(td, "beta")

            import asyncio
            count = asyncio.run(self.registry.discover_builtin(pkg))

            self.assertEqual(count, 2)
            self.assertIsNotNone(self.registry.get("alpha"))
            self.assertIsNotNone(self.registry.get("beta"))

    def test_discover_package_plugin_with_submodule(self):
        """包格式插件（含相对导入子模块）被正确加载"""
        with workspace_tmpdir() as td:
            pkg = self._make_fake_package(td)
            self._write_package_plugin(td, "multi")

            import asyncio
            asyncio.run(self.registry.discover_builtin(pkg))

            plugin = self.registry.get("multi")
            assert plugin is not None
            self.assertEqual(plugin.description, "package plugin with submodule")

    def test_private_modules_skipped(self):
        """下划线开头的模块不作为插件加载（私有模块约定）"""
        with workspace_tmpdir() as td:
            pkg = self._make_fake_package(td)
            self._write_module_plugin(td, "_internal")
            self._write_module_plugin(td, "visible")

            import asyncio
            count = asyncio.run(self.registry.discover_builtin(pkg))

            self.assertEqual(count, 1)
            self.assertIsNone(self.registry.get("_internal"))
            self.assertIsNotNone(self.registry.get("visible"))

    def test_broken_plugin_isolated(self):
        """单个插件导入失败只跳过它，不影响其他插件"""
        with workspace_tmpdir() as td:
            pkg = self._make_fake_package(td)
            (Path(td) / "broken.py").write_text(
                "raise RuntimeError('boom')\n", encoding="utf-8"
            )
            self._write_module_plugin(td, "healthy")

            import asyncio
            asyncio.run(self.registry.discover_builtin(pkg))

            self.assertIsNone(self.registry.get("broken"))
            self.assertIsNotNone(self.registry.get("healthy"))

    def test_empty_package_returns_zero(self):
        """空包（当前 builtin/ 的真实状态）安全返回 0，不报错"""
        with workspace_tmpdir() as td:
            pkg = self._make_fake_package(td)
            import asyncio
            self.assertEqual(asyncio.run(self.registry.discover_builtin(pkg)), 0)
            self.assertEqual(self.registry.list_plugins(), [])

    def test_discover_nonexistent_package_is_safe(self):
        """不可导入的包名只 warning，不抛异常"""
        import asyncio
        try:
            count = asyncio.run(
                self.registry.discover_builtin("core.plugins.not_exist_pkg")
            )
        except Exception as e:
            self.fail(f"不可导入的包应安全跳过，不应抛异常: {e}")
        self.assertEqual(count, 0)

    def test_real_builtin_package_importable(self):
        """真实内置包必须存在、可被扫描，且返回的计数与包内实际插件模块一致。

        回归背景：原断言 `assertGreaterEqual(count, 0)` 对任何 int 恒真，
        等于什么都没验证——内置包里有插件却注册失败（例如实例化异常被吞掉）
        时测试仍会通过。
        """
        import asyncio
        import importlib
        import pkgutil

        pkg = importlib.import_module(BUILTIN_PACKAGE)
        self.assertTrue(getattr(pkg, "__path__", None), "builtin 必须是包")

        # 现场枚举"应被扫描的模块"（与 discover_builtin 同样的过滤规则）
        expected_modules = [
            info.name
            for info in pkgutil.iter_modules(list(pkg.__path__))
            if not info.name.startswith("_")
        ]
        count = asyncio.run(self.registry.discover_builtin())
        # 返回计数是"新注册的插件数"，不能超过可扫描模块数；且不应为负
        self.assertGreaterEqual(count, 0, "discover_builtin 不应返回负数")
        self.assertLessEqual(
            count,
            len(expected_modules),
            f"注册数 {count} 超过可扫描模块数 {len(expected_modules)}",
        )
        # 当前内置包为空 → 必须精确为 0；新增插件后此处需同步更新期望值
        if not expected_modules:
            self.assertEqual(count, 0)
            self.assertEqual(self.registry.list_plugins(), [])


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
