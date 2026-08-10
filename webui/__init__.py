# webui/__init__.py
"""
WebUI 后端模块 — 运行时上下文注入。

由 Application 在启动时注入 ASGI app、bot provider 等运行时依赖，
替代全局的 get_driver() / get_bot() 调用。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

_asgi_app: Any = None
"""ASGI 应用实例，由 Application.mount_webui() 注入"""

_bot_provider: Callable[[], Any] | None = None
"""Bot 实例获取函数，返回当前机器人实例或抛出异常"""

_start_time: float = 0.0
"""启动时间戳（Unix 时间戳，秒）"""


def set_asgi_app(app: Any) -> None:
    """注入 ASGI 应用实例。"""
    global _asgi_app
    _asgi_app = app


def get_asgi_app() -> Any:
    """获取 ASGI 应用实例。

    Raises:
        RuntimeError: 未调用 set_asgi_app() 时抛出
    """
    if _asgi_app is None:
        raise RuntimeError("ASGI app not set — call set_asgi_app() before mount_webui()")
    return _asgi_app


def set_bot_provider(provider: Callable[[], Any]) -> None:
    """注入 bot 获取函数。"""
    global _bot_provider
    _bot_provider = provider


def get_bot() -> Any:
    """获取当前 Bot 实例。

    Raises:
        RuntimeError: 无可用 Bot
    """
    if _bot_provider is None:
        raise RuntimeError("Bot provider not set")
    return _bot_provider()


def set_start_time(t: float) -> None:
    """注入启动时间戳。"""
    global _start_time
    _start_time = t


def get_start_time() -> float:
    """获取启动时间戳。"""
    return _start_time
