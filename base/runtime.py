"""
框架运行时抽象（PEP 544 Protocol）。

定义平台无关的 Runtime 接口，使 Application 与具体框架（NoneBot2 等）解耦。
各框架实现需实现此 Protocol 中定义的所有方法。

设计原则：
  - 所有方法签名仅使用基础类型或来自 base/ 的抽象类型
  - 实现在内部完成框架原生 API 的封装
  - RuntimeProtocol 可在运行时用 isinstance() 判断（runtime_checkable）

使用方式：
    # Application 中这样使用（不关心具体框架）
    runtime: RuntimeProtocol = NoneBotRuntime()
    runtime.init(cfg)
    runtime.run()

关联文档：
  - 框架运行时封装：core/runtime.py
  - 应用生命周期管理：core/application.py
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine


@runtime_checkable
class RuntimeProtocol(Protocol):
    """框架运行时抽象接口。

    封装框架的初始化、生命周期钩子、ASGI 应用暴露、Bot 获取和事件循环启动。
    各框架实现（NoneBot2、其他）需实现此接口中定义的所有方法。
    """

    def init(self, cfg: Any) -> None:
        """初始化框架。

        Args:
            cfg: 入口配置对象（如 EntryConfig），含 host/port/log_level 等
        """
        ...

    def on_startup(self, coro: Callable[[], Coroutine[Any, Any, None]]) -> None:
        """注册启动协程。

        Args:
            coro: 无参数异步函数，在框架启动时执行
        """
        ...

    def on_shutdown(self, coro: Callable[[], Coroutine[Any, Any, None]]) -> None:
        """注册关闭协程（在框架事件循环内执行，避免跨循环操作）。

        Args:
            coro: 无参数异步函数，在框架关闭时执行
        """
        ...

    def on_bot_connect(self, callback: Callable[[Any], Coroutine[Any, Any, None]]) -> None:
        """注册 bot 连接回调。

        Args:
            callback: 接收 bot 参数的异步函数
        """
        ...

    def on_bot_disconnect(self, callback: Callable[[Any], Coroutine[Any, Any, None]]) -> None:
        """注册 bot 断开连接回调。

        Args:
            callback: 接收 bot 参数的异步函数
        """
        ...

    @property
    def asgi_app(self) -> Any:
        """获取 ASGI 应用实例（用于 WebUI 挂载等）。"""
        ...

    def get_bot(self) -> Any:
        """获取当前 Bot 实例。

        Returns:
            平台原生 Bot 实例

        Raises:
            ValueError: 没有可用的 Bot
        """
        ...

    def run(self) -> None:
        """进入框架事件循环（阻塞）。"""
        ...

    @property
    def start_time(self) -> float:
        """获取启动时间戳。"""
        ...
