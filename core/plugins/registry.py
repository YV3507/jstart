# core/plugins/registry.py
"""
插件注册表 — 插件发现、注册与生命周期管理。

插件格式（按优先级）：
  1. 包（推荐）  data/plugins/my_plugin/__init__.py  ← 主格式，支持多文件
  2. 单文件     data/plugins/my_plugin.py            ← 兼容格式，仅限极简插件

设计原则：
  - 一个插件 == 一个目录：复制目录 = 添加插件，删除目录 = 卸载插件
  - 零耦合：插件包只需导入 core.plugins.AgentPlugin，不依赖任何业务服务
  - 异常隔离：单个插件的加载失败不影响其他插件

使用示例：
    # 从目录自动发现（包优先）
    registry = PluginRegistry()
    await registry.discover_from_directory("data/plugins")

    # 手动注册（用于内置插件）
    registry.register(MyPlugin())

    # 获取启用的插件
    for plugin in registry.get_enabled():
        await plugin.on_before_llm(messages, ctx)
"""

import importlib
import importlib.util
import inspect
import sys
import types
from pathlib import Path

from core.plugins.base import AgentPlugin
from utils.infra.logger import logger

# 插件统一挂载到保留命名空间下，避免：
#   1. 裸顶层模块名（如 utils/json/config）与核心模块冲突导致静默不加载
#   2. 将插件目录插入 sys.path[0] 劫持后续核心模块的导入
_PLUGIN_NAMESPACE = "_jstart_plugins"


class PluginRegistry:
    """插件注册表。

    管理插件的注册、发现、启用/禁用。
    包优先：同名目录和文件并存时，目录（包）优先。

    Attributes:
        _plugins: 插件名称 → 插件实例 的映射
        _enable_list: 白名单（空=全部允许）
        _disable_list: 黑名单（优先级高于白名单）
    """

    def __init__(
        self,
        enable_list: list[str] | None = None,
        disable_list: list[str] | None = None,
    ):
        self._plugins: dict[str, AgentPlugin] = {}
        self._enable_list: set[str] = set(enable_list or [])
        self._disable_list: set[str] = set(disable_list or [])

    # ── 注册与发现 ──────────────────────────────────────────────

    def register(self, plugin: AgentPlugin) -> None:
        """手动注册一个插件实例。

        用于内置插件或不想走目录发现的场景。

        Args:
            plugin: 继承自 AgentPlugin 的插件实例
        """
        if not plugin.name:
            plugin.name = type(plugin).__name__.replace("Plugin", "").lower()
        self._plugins[plugin.name] = plugin
        logger.info(
            f"插件已注册: {plugin.name} v{plugin.version}"
            f" — {plugin.description or '无描述'}"
        )

    async def discover_from_directory(self, directory: str) -> None:
        """从目录自动发现并注册插件。

        发现规则（按优先级）：
          1. 子目录含 __init__.py → 作为包加载（推荐，支持多文件）
          2. 单文件 .py → 作为模块加载（兼容，仅限单文件插件）

        Args:
            directory: 插件目录的路径（相对或绝对）
        """
        dir_path = Path(directory)
        if not dir_path.exists():
            logger.debug(f"插件目录不存在，跳过扫描: {directory}")
            return

        # 建立插件命名空间包：目录作为其 __path__，插件以 _jstart_plugins.<name>
        # 导入，支持包内相对导入，同时避免污染 sys.path 与顶层模块命名空间
        ns = sys.modules.get(_PLUGIN_NAMESPACE)
        if ns is None:
            ns = types.ModuleType(_PLUGIN_NAMESPACE)
            ns.__path__ = []
            sys.modules[_PLUGIN_NAMESPACE] = ns
        scan_root = str(dir_path.resolve())
        if scan_root not in ns.__path__:
            ns.__path__.append(scan_root)

        count_before = len(self._plugins)
        entries = list(dir_path.iterdir())

        # ── 第一遍：扫描包（目录 + __init__.py） ──────────────
        packages = {}
        for entry in entries:
            if entry.is_dir() and entry.stem != "__pycache__":
                init_file = entry / "__init__.py"
                if init_file.exists():
                    packages[entry.stem] = entry

        # ── 第二遍：扫描单文件（排除包同名的 .py 文件） ───────
        files = {}
        for entry in entries:
            if entry.suffix == ".py" and entry.stem != "__init__":
                # 如果同名包已存在，跳过该文件（包优先）
                if entry.stem not in packages:
                    files[entry.stem] = entry

        # 加载包（按名称排序保证确定性顺序）
        for pkg_name in sorted(packages):
            try:
                self._load_from_package(packages[pkg_name])
            except Exception as e:
                logger.warning(f"加载插件包失败 {pkg_name}: {e}")

        # 加载单文件（按名称排序）
        for file_stem in sorted(files):
            try:
                self._load_from_file(files[file_stem])
            except Exception as e:
                logger.warning(f"加载插件文件失败 {file_stem}: {e}")

        discovered = len(self._plugins) - count_before
        if discovered > 0:
            logger.info(
                f"插件目录 {directory}: 发现 {discovered} 个插件 "
                f"(包 {len(packages)} / 文件 {len(files)})"
            )
        else:
            logger.debug(f"插件目录 {directory}: 未发现插件")

    def _evict_plugin_modules(self, prefix: str) -> None:
        """从 sys.modules 移除指定插件及其全部子模块，保证重复 discover 能加载新代码。"""
        for mod_name in list(sys.modules):
            if mod_name == prefix or mod_name.startswith(prefix + "."):
                sys.modules.pop(mod_name, None)

    def _load_from_package(self, pkg_path: Path) -> None:
        """从包目录加载插件（data/plugins/my_plugin/__init__.py）。

        使用 importlib.import_module 确保包属性（__path__、__package__）
        正确设置，使插件内的相对导入（from . import utils）正常工作。
        插件统一挂载到 _jstart_plugins 命名空间，避免与顶层模块冲突。

        Args:
            pkg_path: 插件包目录的 Path 对象
        """
        module_name = f"{_PLUGIN_NAMESPACE}.{pkg_path.stem}"
        try:
            # 先移除旧缓存，确保磁盘上的新代码被重新加载
            self._evict_plugin_modules(module_name)
            module = importlib.import_module(module_name)
        except Exception as e:
            logger.warning(
                f"导入插件包 '{pkg_path.stem}' 失败: {e}"
            )
            return
        self._register_from_module(module)

    def _load_from_file(self, filepath: Path) -> None:
        """从单文件加载插件（data/plugins/my_plugin.py）。

        使用 spec_from_file_location 加载独立的 .py 文件。
        该格式不支持相对导入，适合极简插件。

        Args:
            filepath: .py 文件的 Path 对象
        """
        module_name = f"{_PLUGIN_NAMESPACE}.{filepath.stem}"
        spec = importlib.util.spec_from_file_location(module_name, filepath)
        if spec is None or spec.loader is None:
            logger.warning(f"无法解析插件文件: {filepath}")
            return

        # 先移除旧缓存，确保重复 discover 时新代码生效
        self._evict_plugin_modules(module_name)

        module = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(module)
        except Exception as e:
            logger.warning(f"执行插件文件 '{filepath.stem}' 失败: {e}")
            return
        self._register_from_module(module)

    def _register_from_module(self, module) -> None:
        """从已加载的模块中查找 AgentPlugin 子类并注册。

        扫描模块的所有属性，找到 AgentPlugin 的非抽象子类，
        实例化并注册到注册表。

        Args:
            module: 已加载的 Python module 对象
        """
        for attr_name in dir(module):
            obj = getattr(module, attr_name)
            if (
                inspect.isclass(obj)
                and issubclass(obj, AgentPlugin)
                and obj is not AgentPlugin
            ):
                try:
                    instance = obj()
                    if not instance.name:
                        # 默认从类名推断：MyPlugin → my
                        instance.name = (
                            attr_name.replace("Plugin", "").lower()
                        )
                    self.register(instance)
                except Exception as e:
                    logger.warning(
                        f"实例化插件 {attr_name} 失败: {e}"
                    )

    # ── 查询 ────────────────────────────────────────────────────

    def get(self, name: str) -> AgentPlugin | None:
        """根据名称获取已注册的插件。

        Args:
            name: 插件名称

        Returns:
            插件实例，未找到时返回 None
        """
        return self._plugins.get(name)

    def get_enabled(self) -> list[AgentPlugin]:
        """获取当前启用的插件列表。

        同时受 enable_list（白名单）和 disable_list（黑名单）控制：
        - 白名单非空：只返回白名单中的插件
        - 黑名单优先：白名单中的插件如果在黑名单中也会被排除

        Returns:
            启用的插件实例列表
        """
        plugins = list(self._plugins.values())

        if self._enable_list:
            plugins = [p for p in plugins if p.name in self._enable_list]

        if self._disable_list:
            plugins = [p for p in plugins if p.name not in self._disable_list]

        return plugins

    def list_plugins(self) -> list[AgentPlugin]:
        """返回所有已注册的插件。"""
        return list(self._plugins.values())

    def unregister(self, name: str) -> None:
        """注销指定名称的插件。"""
        self._plugins.pop(name, None)
        logger.info(f"插件已注销: {name}")
