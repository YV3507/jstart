# core/dispatcher.py
"""
事件分发注册中心（协议无关）

职责：
  在无 nonebot 依赖的前提下，提供命令/消息/通知处理器的注册能力。
  所有注册仅登记元数据（handler 函数指针、优先级等），不产生任何副作用。

  消费方（event_bindings.py / bot.py）在启动时将注册表绑定到实际运行时框架。
  测试代码可以直接 import handler 函数进行单元测试，无需 sys.modules mock。

  三种处理器类型：
  - command    : 以命令前缀触发（如 /戳、/查看标签）
  - message    : 所有消息的通用处理器（如主消息管线）
  - notice     : 通知事件的处理器（如戳一戳通知）
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from utils.infra.logger import logger

# ── 类型别名 ──────────────────────────────────────────────────────
SendFunc = Callable[..., Awaitable[None]]
"""异步发送函数，接受字符串，返回值被忽略"""


# ── 注册数据结构 ──────────────────────────────────────────────────

@dataclass
class CommandDef:
    """命令处理器定义"""
    name: str
    handler: Callable[..., Awaitable[None]]
    aliases: set[str] = field(default_factory=set)
    priority: int = 10
    block: bool = True
    # 命令依赖的协议能力（如 send_poke / emoji_reaction），空集表示协议无关。
    # 非 NoneBot 通道由 core/command_dispatch.py 在分发前检查并阻断缺少能力的命令。
    required_capabilities: frozenset[str] = frozenset()


@dataclass
class MessageHandlerDef:
    """消息处理器定义"""
    handler: Callable[..., Awaitable[None]]
    priority: int = 100
    block: bool = False


@dataclass
class NoticeHandlerDef:
    """通知处理器定义"""
    handler: Callable[..., Awaitable[None]]
    notice_type: str = ""


# ── 事件分发器 ────────────────────────────────────────────────────

class EventDispatcher:
    """
    零副作用的事件注册中心。

    用法：
        dispatcher.register_command("戳", handle_poke, aliases={}, priority=10)

    注册的动作仅在 event_bindings.py（或 bot.py）消费时生效，
    不会在任何 import 路径上产生副作用。
    """

    def __init__(self) -> None:
        self._commands: dict[str, CommandDef] = {}
        self._message_handlers: list[MessageHandlerDef] = []
        self._notice_handlers: list[NoticeHandlerDef] = []

    # ── 注册接口 ──────────────────────────────────────────────────

    def register_command(
        self,
        name: str,
        handler: Callable[..., Awaitable[None]],
        aliases: set[str] | None = None,
        priority: int = 10,
        block: bool = True,
        required_capabilities: set[str] | frozenset[str] | None = None,
    ) -> CommandDef:
        """注册一个命令处理器。"""
        defn = CommandDef(
            name=name,
            handler=handler,
            aliases=aliases or set(),
            priority=priority,
            block=block,
            required_capabilities=frozenset(required_capabilities or ()),
        )
        if name in self._commands:
            # 同名重复注册会静默覆盖旧处理器，属于配置错误，记录告警便于排查
            logger.warning(
                f"命令 '{name}' 重复注册，将覆盖已有处理器 "
                f"({self._commands[name].handler.__name__} → {handler.__name__})"
            )
        self._commands[name] = defn
        return defn

    def register_message_handler(
        self,
        handler: Callable[..., Awaitable[None]],
        priority: int = 100,
        block: bool = False,
    ) -> MessageHandlerDef:
        """注册一个消息处理器。"""
        defn = MessageHandlerDef(
            handler=handler,
            priority=priority,
            block=block,
        )
        self._message_handlers.append(defn)
        return defn

    def register_notice_handler(
        self,
        handler: Callable[..., Awaitable[None]],
        notice_type: str = "",
    ) -> NoticeHandlerDef:
        """注册一个通知处理器。"""
        defn = NoticeHandlerDef(
            handler=handler,
            notice_type=notice_type,
        )
        self._notice_handlers.append(defn)
        return defn

    # ── 查询接口 ──────────────────────────────────────────────────

    @property
    def commands(self) -> dict[str, CommandDef]:
        """当前注册的命令定义（返回副本，外部修改不影响内部注册表）。"""
        return dict(self._commands)

    @property
    def message_handlers(self) -> list[MessageHandlerDef]:
        """当前注册的消息处理器定义（返回副本）。"""
        return list(self._message_handlers)

    @property
    def notice_handlers(self) -> list[NoticeHandlerDef]:
        """当前注册的通知处理器定义（返回副本）。"""
        return list(self._notice_handlers)

    def get_command(self, name: str) -> CommandDef | None:
        """根据命令名获取命令定义，未注册时返回 None。"""
        return self._commands.get(name)

    def clear(self) -> None:
        """清空所有注册（用于测试 / 热重载）。"""
        self._commands.clear()
        self._message_handlers.clear()
        self._notice_handlers.clear()


# 全局单例
dispatcher = EventDispatcher()
