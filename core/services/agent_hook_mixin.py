# core/services/agent_hook_mixin.py
"""
Agent 插件钩子混入。

职责：
  在 AgentService._run_loop 的 5 个关键阶段安全触发插件钩子。
  每个钩子都有超时控制和异常隔离，确保单个插件故障不扩散。

异常隔离策略：
  - 超时控制：每个钩子都有独立的 timeout 限制（默认 5s）
  - 异常包裹：所有插件异常被捕获并记录为 warning，不抛向 Agent 主循环
  - 返回值安全：on_after_tool 的返回值在链中传递，异常时回退到原始值

与 AgentService 的集成：
  此 Mixin 不定义 __init__，使用惰性初始化（_ensure_hook_registry），
  避免干扰 AgentService 现有的 MRO 和 Configurable 的初始化流程。

依赖：
  - 宿主提供 self._get_cfg()（继承自 Configurable）
  - 配置字段：enable_plugin_system, plugin_enable_list,
    plugin_disable_list, plugin_hook_timeout
  - 插件位置：core/plugins/builtin/（唯一位置，见 core/plugins/builtin/__init__.py）
"""

import asyncio
from typing import TYPE_CHECKING, Any

from core.plugins import PluginRegistry
from utils.infra.logger import logger

if TYPE_CHECKING:
    from base.config_views.service_configs import AgentServiceConfig


class AgentHookMixin:
    """Agent 插件钩子混入。

    为 AgentService._run_loop 提供 5 个安全钩子触发点。
    所有钩子方法以 _trigger_ 前缀命名，便于在代码中定位。

    使用方式（在 AgentService 中）：
        class AgentService(Configurable, AgentCompactionMixin, AgentHookMixin):
            ...
            # 在 _run_loop 中调用
            await self._trigger_before_llm(messages, ctx)
    """

    # -- 类型桩：以下属性/方法由 Configurable 混入提供 ----------

    if TYPE_CHECKING:
        def _get_cfg(self) -> "AgentServiceConfig":
            """获取运行时配置（由 Configurable 混入提供）。"""
            ...

    # ── 钩子注册表（惰性初始化） ──────────────────────────────

    _hook_registry: PluginRegistry | None = None
    """插件注册表实例，首次触发钩子时初始化。"""

    _hook_registry_lock: asyncio.Lock | None = None
    """守护 _hook_registry 初始化的锁（惰性创建，防跨 await 竞态）。"""

    async def _ensure_hook_registry(self) -> None:
        """确保插件注册表已初始化（惰性加载）。

        只在首次触发钩子时执行一次，后续复用。
        并发调用时由锁 + 双重检查保证只初始化一次。
        """
        if self._hook_registry is not None:
            return

        if self._hook_registry_lock is None:
            self._hook_registry_lock = asyncio.Lock()

        async with self._hook_registry_lock:
            # 双重检查：等待锁期间可能已被其他协程初始化
            if self._hook_registry is not None:
                return

            cfg = self._get_cfg()
            if not getattr(cfg, "enable_plugin_system", True):
                self._hook_registry = PluginRegistry()
                return

            registry = PluginRegistry(
                enable_list=getattr(cfg, "plugin_enable_list", None),
                disable_list=getattr(cfg, "plugin_disable_list", None),
            )

            # 扫描内置插件包（core/plugins/builtin）——插件唯一位置；
            # 加载失败/无插件都不会中断主流程（discover_builtin 内部逐插件隔离）
            await registry.discover_builtin()

            self._hook_registry = registry
            enabled = registry.get_enabled()
            if enabled:
                names = ", ".join(p.name for p in enabled)
                logger.info(f"Agent 插件系统已初始化: {names}")

    # ── 上下文构建 ────────────────────────────────────────────

    @staticmethod
    def _build_plugin_ctx(
        conversation_id: str = "",
        iteration: int = 0,
        **extra: Any,
    ) -> dict[str, Any]:
        """构建传递给插件钩子的上下文。

        插件可通过 ctx["plugin_data"] 在各钩子间共享状态。

        Returns:
            包含 conversation_id、iteration、plugin_data 的字典
        """
        return {
            "conversation_id": conversation_id,
            "iteration": iteration,
            "plugin_data": {},
            **extra,
        }

    # ── 安全触发辅助 ──────────────────────────────────────────

    async def _safe_trigger_void(
        self,
        plugin,
        hook_name: str,
        hook_method,
        *args,
        timeout: float = 5.0,
    ) -> None:
        """安全触发无返回值的插件钩子。

        异常/超时时记录 warning，不抛出。
        """
        try:
            await asyncio.wait_for(hook_method(*args), timeout=timeout)
        except asyncio.TimeoutError:
            logger.warning(
                f"插件 '{plugin.name}' {hook_name} 超时 ({timeout}s)"
            )
        except Exception as e:
            logger.warning(
                f"插件 '{plugin.name}' {hook_name} 失败: {e}"
            )

    async def _safe_trigger_value(
        self,
        plugin,
        hook_name: str,
        hook_method,
        value: str,
        *args,
        timeout: float = 5.0,
    ) -> str:
        """安全触发有返回值的插件钩子。

        异常/超时时返回原始值，保证数据不丢失。

        Returns:
            插件修改后的值，或异常时的原始值
        """
        try:
            result = await asyncio.wait_for(
                hook_method(value, *args), timeout=timeout
            )
            if result is not None:
                return result
        except asyncio.TimeoutError:
            logger.warning(
                f"插件 '{plugin.name}' {hook_name} 超时 ({timeout}s)"
            )
        except Exception as e:
            logger.warning(
                f"插件 '{plugin.name}' {hook_name} 失败: {e}"
            )
        return value

    # ── 5 个钩子触发点 ────────────────────────────────────────

    async def _trigger_after_compaction(
        self,
        messages: list[dict[str, Any]],
        ctx: dict[str, Any],
    ) -> None:
        """触发 on_after_compaction 钩子（压缩完成后）。"""
        await self._ensure_hook_registry()
        if self._hook_registry is None:  # pragma: no cover
            return
        timeout = getattr(self._get_cfg(), "plugin_hook_timeout", 5.0)
        for plugin in self._hook_registry.get_enabled():
            await self._safe_trigger_void(
                plugin, "on_after_compaction",
                plugin.on_after_compaction, messages, ctx,
                timeout=timeout,
            )

    async def _trigger_before_llm(
        self,
        messages: list[dict[str, Any]],
        ctx: dict[str, Any],
    ) -> None:
        """触发 on_before_llm 钩子（LLM 调用前）。

        插件可在此修改 messages 列表（插入/删除/修改消息）。
        """
        await self._ensure_hook_registry()
        if self._hook_registry is None:  # pragma: no cover
            return
        timeout = getattr(self._get_cfg(), "plugin_hook_timeout", 5.0)
        for plugin in self._hook_registry.get_enabled():
            await self._safe_trigger_void(
                plugin, "on_before_llm",
                plugin.on_before_llm, messages, ctx,
                timeout=timeout,
            )

    async def _trigger_before_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        ctx: dict[str, Any],
    ) -> None:
        """触发 on_before_tool 钩子（工具执行前）。

        插件可修改 arguments 字典来调整工具参数。
        """
        await self._ensure_hook_registry()
        if self._hook_registry is None:  # pragma: no cover
            return
        timeout = getattr(self._get_cfg(), "plugin_hook_timeout", 5.0)
        for plugin in self._hook_registry.get_enabled():
            await self._safe_trigger_void(
                plugin, "on_before_tool",
                plugin.on_before_tool, tool_name, arguments, ctx,
                timeout=timeout,
            )

    async def _trigger_after_tool(
        self,
        tool_name: str,
        result: str,
        ctx: dict[str, Any],
    ) -> str:
        """触发 on_after_tool 钩子（工具执行后）。

        插件可返回修改后的结果字符串。
        多个插件的返回值会链式传递（后一个插件看到前一个插件的结果）。

        Returns:
            最终的工具结果（经过所有插件处理）
        """
        await self._ensure_hook_registry()
        if self._hook_registry is None:  # pragma: no cover
            return result
        timeout = getattr(self._get_cfg(), "plugin_hook_timeout", 5.0)
        current = result
        for plugin in self._hook_registry.get_enabled():
            try:
                modified = await asyncio.wait_for(
                    plugin.on_after_tool(tool_name, current, ctx),
                    timeout=timeout,
                )
                if modified is not None:
                    current = modified
            except asyncio.TimeoutError:
                logger.warning(
                    f"插件 '{plugin.name}' on_after_tool 超时 ({timeout}s)"
                )
            except Exception as e:
                logger.warning(
                    f"插件 '{plugin.name}' on_after_tool 失败: {e}"
                )
        return current

    async def _trigger_before_output(
        self,
        messages: list[dict[str, Any]],
        ctx: dict[str, Any],
    ) -> None:
        """触发 on_before_output 钩子（最终输出前）。

        插件可在此修改最终回复或给 messages 追加额外内容。
        """
        await self._ensure_hook_registry()
        if self._hook_registry is None:  # pragma: no cover
            return
        timeout = getattr(self._get_cfg(), "plugin_hook_timeout", 5.0)
        for plugin in self._hook_registry.get_enabled():
            await self._safe_trigger_void(
                plugin, "on_before_output",
                plugin.on_before_output, messages, ctx,
                timeout=timeout,
            )
