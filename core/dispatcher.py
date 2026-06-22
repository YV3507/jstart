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

from dataclasses import dataclass, field
from typing import (
    Callable,
    Awaitable,
    Optional,
    List,
    Dict,
)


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
        self._commands: Dict[str, CommandDef] = {}
        self._message_handlers: List[MessageHandlerDef] = []
        self._notice_handlers: List[NoticeHandlerDef] = []

    # ── 注册接口 ──────────────────────────────────────────────────

    def register_command(
        self,
        name: str,
        handler: Callable[..., Awaitable[None]],
        aliases: Optional[set[str]] = None,
        priority: int = 10,
        block: bool = True,
    ) -> CommandDef:
        """注册一个命令处理器。"""
        defn = CommandDef(
            name=name,
            handler=handler,
            aliases=aliases or set(),
            priority=priority,
            block=block,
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
    def commands(self) -> Dict[str, CommandDef]:
        return dict(self._commands)

    @property
    def message_handlers(self) -> List[MessageHandlerDef]:
        return list(self._message_handlers)

    @property
    def notice_handlers(self) -> List[NoticeHandlerDef]:
        return list(self._notice_handlers)

    def get_command(self, name: str) -> Optional[CommandDef]:
        return self._commands.get(name)

    def clear(self) -> None:
        """清空所有注册（用于测试 / 热重载）。"""
        self._commands.clear()
        self._message_handlers.clear()
        self._notice_handlers.clear()


# 全局单例
dispatcher = EventDispatcher()
