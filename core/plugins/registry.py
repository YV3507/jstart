# core/plugins/registry.py
"""
插件注册表 — 内置插件的发现、注册与启用过滤。

插件位置（**唯一**）：`core/plugins/builtin/<plugin_name>/__init__.py`
  - 插件是仓库内代码：随版本发布/回滚、可 review、被测试与类型检查覆盖；
  - 需要用户热插拔、且不可信或重型的代码请改用 Skills（`data/skills/`，子进程沙箱）。
  详见 `core/plugins/builtin/__init__.py` 的规则说明。

设计原则：
  - 一个插件 == 一个子包（或单模块）：新增目录 = 添加插件，删除目录 = 卸载插件
  - 零耦合：插件包只需导入 core.plugins.AgentPlugin，不依赖任何业务服务
  - 异常隔离：单个插件的加载/实例化失败只 warning，不影响其他插件与主流程

使用示例：
    # 扫描内置插件包（core/plugins/builtin）
    registry = PluginRegistry()
    await registry.discover_builtin()

    # 手动注册（测试或特殊场景）
    registry.register(MyPlugin())

    # 获取启用的插件
    for plugin in registry.get_enabled():
        await plugin.on_before_llm(messages, ctx)
"""

import importlib
import inspect
import pkgutil

from core.plugins.base import AgentPlugin
from utils.infra.logger import logger

# 内置插件的包路径（唯一插件位置）
BUILTIN_PACKAGE = "core.plugins.builtin"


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

    async def discover_builtin(self, package: str = BUILTIN_PACKAGE) -> int:
        """扫描内置插件包并注册其中的插件。

        发现规则：包内**每个子模块/子包**（名称不以 `_` 开头）都被导入一次，
        再由 `_register_from_module` 扫描其中的 `AgentPlugin` 子类。
        按名称排序保证确定性；单个插件导入失败只 warning，不影响其他插件。

        Args:
            package: 待扫描的包名，默认 `core.plugins.builtin`

        Returns:
            本次新注册的插件数量（已存在同名插件会被覆盖计数为 0）。
        """
        try:
            pkg = importlib.import_module(package)
        except Exception as e:
            logger.warning(f"内置插件包不可导入 {package}: {e}")
            return 0

        paths = list(getattr(pkg, "__path__", []) or [])
        if not paths:
            logger.warning(f"{package} 不是包（缺少 __path__），跳过插件发现")
            return 0

        count_before = len(self._plugins)
        modules = sorted(pkgutil.iter_modules(paths), key=lambda info: info.name)
        for info in modules:
            if info.name.startswith("_"):
                continue  # 私有模块（含 __init__/__pycache__）不当作插件
            module_name = f"{package}.{info.name}"
            try:
                module = importlib.import_module(module_name)
            except Exception as e:
                logger.warning(f"导入插件失败 {module_name}: {e}")
                continue
            self._register_from_module(module)

        discovered = len(self._plugins) - count_before
        if modules:
            logger.info(
                f"内置插件包 {package}: 扫描 {len(modules)} 个模块，"
                f"新注册 {discovered} 个插件（总计 {len(self._plugins)}）"
            )
        else:
            logger.debug(f"内置插件包 {package}: 无插件")
        return discovered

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
