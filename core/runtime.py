"""
框架运行时封装 — 将 NoneBot2 的初始化/事件循环/生命周期抽象为统一接口。

职责：
  封装 NoneBot 相关的初始化、适配器注册、生命周期钩子、ASGI 获取、
  事件循环启动等操作，使 core/application.py 不直接依赖 nonebot 包。

用法：
    runtime = NoneBotRuntime()
    runtime.init(cfg)
    runtime.on_bot_connect(my_callback)
    runtime.on_startup(my_startup_coro)
    runtime.run()

若日后替换为其他框架，只需实现相同接口的新类。
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from loguru import logger as loguru_logger
from nonebot.adapters.onebot.v11 import Adapter as ONEBOT_V11_ADAPTER

from base.runtime import RuntimeProtocol
from config.logging_config import notice_event_log_filter, setup_nonebot_log_level
from utils.infra.logger import logger

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine

    from core.config_view import EntryConfig


class NoneBotRuntime(RuntimeProtocol):
    """NoneBot2 运行时封装。

    管理 NoneBot 的初始化、适配器注册、生命周期钩子注册、
    Bot 连接事件回调、ASGI 应用暴露和事件循环启动。
    """

    def __init__(self) -> None:
        self.driver: Any = None
        """NoneBot driver 实例，init() 后可用"""
        self._start_time: float = 0.0
        """启动时间戳"""
        self._startup_hooks: list[Callable[[], Coroutine[Any, Any, None]]] = []
        """待注册的启动协程列表"""
        self._shutdown_hooks: list[Callable[[], Coroutine[Any, Any, None]]] = []
        """待注册的关闭协程列表"""

    # ── 初始化 ───────────────────────────────────────────────────

    def init(self, cfg: EntryConfig) -> None:
        """初始化 NoneBot 并注册 OneBot V11 适配器。

        Args:
            cfg: 入口配置（host/port/log_level/command_start）
        """
        import nonebot

        nonebot.init(
            host=cfg.host,
            port=cfg.port,
            log_level=cfg.log_level,
            command_start=cfg.command_start,
        )

        driver = nonebot.get_driver()
        driver.register_adapter(ONEBOT_V11_ADAPTER)
        setup_nonebot_log_level()

        # 注册之前收集的 on_startup 钩子
        for hook in self._startup_hooks:
            @driver.on_startup
            async def _run_hook(_hook=hook):
                await _hook()
        self._startup_hooks.clear()

        # 注册之前收集的 on_shutdown 钩子
        for hook in self._shutdown_hooks:
            @driver.on_shutdown
            async def _run_shutdown_hook(_hook=hook):
                await _hook()
        self._shutdown_hooks.clear()

        # loguru 文件输出
        log_file = Path(__file__).resolve().parent.parent / "logs" / "console.log"
        log_file.parent.mkdir(parents=True, exist_ok=True)
        loguru_logger.add(
            str(log_file),
            rotation="10 MB",
            retention=5,
            level=cfg.log_level,
            format="{time:MM-DD HH:mm:ss} [{level}] {name} | {message}",
            filter=notice_event_log_filter,  # type: ignore[arg-type] — loguru filter 运行期支持返回 str 级别名
        )

        self.driver = driver

    # ── 生命周期钩子 ─────────────────────────────────────────────

    def on_startup(self, coro: Callable[[], Coroutine[Any, Any, None]]) -> None:
        """注册启动协程。

        在 init() 之前调用时，协程会被暂存，init() 时统一注册到 driver.on_startup。
        在 init() 之后调用时，直接注册到 driver.on_startup。

        Args:
            coro: 无参数异步函数，在框架启动时执行
        """
        if self.driver is None:
            self._startup_hooks.append(coro)
        else:
            @self.driver.on_startup
            async def _run(_coro=coro):
                await _coro()

    def on_shutdown(self, coro: Callable[[], Coroutine[Any, Any, None]]) -> None:
        """注册关闭协程（NoneBot driver.on_shutdown 钩子）。

        与 on_startup 相同：init() 之前调用时暂存，init() 时统一注册到 driver。
        用于在框架自身事件循环内执行清理逻辑，避免跨循环操作。

        Args:
            coro: 无参数异步函数，在框架关闭时执行
        """
        if self.driver is None:
            self._shutdown_hooks.append(coro)
        else:
            @self.driver.on_shutdown
            async def _run(_coro=coro):
                await _coro()

    def on_bot_connect(self, callback: Callable[[Any], Coroutine[Any, Any, None]]) -> None:
        """注册 bot 连接回调。

        Args:
            callback: 接收 bot 参数的异步函数

        Raises:
            RuntimeError: init() 尚未调用时抛出
        """
        if self.driver is None:
            raise RuntimeError("Driver not initialized — call init() first")
        @self.driver.on_bot_connect
        async def _on_bot_connect(bot):
            await callback(bot)

    def on_bot_disconnect(self, callback: Callable[[Any], Coroutine[Any, Any, None]]) -> None:
        """注册 bot 断开连接回调。

        Args:
            callback: 接收 bot 参数的异步函数

        Raises:
            RuntimeError: init() 尚未调用时抛出
        """
        if self.driver is None:
            raise RuntimeError("Driver not initialized — call init() first")
        @self.driver.on_bot_disconnect
        async def _on_bot_disconnect(bot):
            await callback(bot)

    # ── ASGI ─────────────────────────────────────────────────────

    @property
    def asgi_app(self) -> Any:
        """获取 ASGI 应用实例（用于 WebUI 挂载等）。"""
        if self.driver is None:
            raise RuntimeError("Driver not initialized — call init() first")
        return self.driver.asgi

    # ── Bot ──────────────────────────────────────────────────────

    def get_bot(self) -> Any:
        """获取当前 Bot 实例。

        Returns:
            NoneBot Bot 实例

        Raises:
            ValueError: 没有可用的 Bot
        """
        from nonebot import get_bot
        return get_bot()

    # ── 启动 ─────────────────────────────────────────────────────

    def run(self) -> None:
        """进入 NoneBot 事件循环（阻塞）。"""
        import nonebot

        self._start_time = time.time()
        try:
            logger.info("开始启动 NoneBot2 服务...")
            nonebot.run()
        except Exception as e:
            logger.error(f"启动失败: {e}", exc_info=True)
            raise

    # ── 状态查询 ─────────────────────────────────────────────────

    @property
    def start_time(self) -> float:
        """获取启动时间戳。"""
        return self._start_time

    @start_time.setter
    def start_time(self, value: float) -> None:
        """设置启动时间戳（用于外部注入）。"""
        self._start_time = value
