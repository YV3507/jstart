"""
适配器层 — 各协议平台的实现集合。

职责：
  将外部平台（QQ、微信等）的原生事件/消息/API
  转换为基础协议抽象（base/ 包定义），使业务层与平台解耦。

提供 ProtocolAdapter 工厂机制，运行时可切换适配器实现，
使核心管线代码不直接依赖任何具体协议适配器。

当前内置适配器：
  - onebot_v11/    — QQ 机器人（OneBot V11 协议）
  - wechat/        — 微信桥接（基于 iLink SDK）

添加新平台适配器指南见 docs/dev-guide.md §四。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from base.bot_protocol import BotProtocol
    from base.events import MessageEvent, NoticeEvent


class ProtocolAdapter(Protocol):
    """协议适配器接口 — 将平台原生类型转换为协议无关抽象。"""

    def create_bot_adapter(self, bot: Any) -> BotProtocol:
        """将平台原生 Bot 对象包装为 BotProtocol。"""
        ...

    def convert_message_event(self, event: Any, self_id: str) -> MessageEvent:
        """将平台原生消息事件转换为协议无关 MessageEvent。"""
        ...

    def convert_notice_event(self, event: Any, self_id: str) -> NoticeEvent:
        """将平台原生通知事件转换为协议无关 NoticeEvent。"""
        ...


# ── 全局适配器注册 ───────────────────────────────────────────────

_current_adapter: ProtocolAdapter | None = None


def set_adapter(adapter: ProtocolAdapter) -> None:
    """设置当前协议适配器。

    由 Application 在启动时调用（init_framework 阶段）。
    """
    global _current_adapter
    _current_adapter = adapter


def get_adapter() -> ProtocolAdapter:
    """获取当前协议适配器。

    Returns:
        当前适配器实例

    Raises:
        RuntimeError: 未调用 set_adapter() 时抛出
    """
    if _current_adapter is None:
        raise RuntimeError(
            "Protocol adapter not set — call adapters.set_adapter() during startup"
        )
    return _current_adapter


# ── 适配器工厂注册表（扩展点） ───────────────────────────────────

AdapterFactory = Callable[[Any], ProtocolAdapter]

_ADAPTER_FACTORIES: dict[str, AdapterFactory] = {}


def register_adapter(name: str, factory: AdapterFactory) -> None:
    """注册协议适配器工厂（扩展点）。

    新的平台适配器（如官方 QQ Bot）只需实现 ProtocolAdapter，
    然后在启动阶段注册，核心管线无需改动。
    """
    _ADAPTER_FACTORIES[name] = factory


def registered_adapters() -> tuple[str, ...]:
    """返回已注册的适配器名称（按注册顺序）。"""
    return tuple(_ADAPTER_FACTORIES)


def create_adapter(name: str, cfg: Any) -> ProtocolAdapter:
    """按名称创建协议适配器实例。

    Args:
        name: 注册时使用的适配器名称（如 ``onebot_v11`` / ``wechat``）。
        cfg: 全局配置对象，交给工厂自行取用。

    Raises:
        RuntimeError: 名称未注册时抛出（附带已注册列表）。
    """
    factory = _ADAPTER_FACTORIES.get(name)
    if factory is None:
        raise RuntimeError(
            f"未知的协议适配器: {name!r}（已注册: {sorted(_ADAPTER_FACTORIES)}）"
        )
    return factory(cfg)
