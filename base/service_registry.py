# base/service_registry.py
"""
服务注册表（Service Locator）模式。

设计原则：
  - 全局单例，统一管理所有核心服务的生命周期
  - 支持运行时蓝绿切换（reload_services_transactional）
  - 所有服务通过类型化访问器获取，IDE 自动补全友好

使用方式：
  # 类型安全的访问
  llm = Services.llm()             # -> LLMService | None
  memory = Services.memory()       # -> MemoryService | None
  llm = Services.require_llm()     # -> LLMService（不存在时抛异常）

  # 测试隔离
  with registry.isolate():
      registry.register(Services.LLM, mock_llm)
      # 退出时自动恢复原始状态
"""

import contextvars
from collections.abc import Iterator
from contextlib import contextmanager
from typing import (
    TYPE_CHECKING,
    Any,
    Optional,
    TypeVar,
)

from utils.infra.errors import ServiceNotFoundError

if TYPE_CHECKING:
    from base.bot_protocol import BotProtocol
    from base.interfaces import (
        AuditService,
        ImageCaptionService,
        LLMService,
        MemeService,
        MemoryService,
        OCRService,
    )

T = TypeVar("T")


class ServiceRegistry:
    """全局服务注册表单例。"""

    _instance = None
    _services: dict[str, Any] = {}

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def register(self, name: str, service: Any) -> None:
        """注册服务实例。"""
        self._services[name] = service

    def has(self, name: str) -> bool:
        """检查服务是否已注册。"""
        return name in self._services

    def typed_get(self, name: str, type_: type[T]) -> T:
        """类型化获取，返回指定类型的服务实例。"""
        svc = self._services.get(name)
        if svc is None:
            raise ServiceNotFoundError(f"Service '{name}' not registered")
        return svc  # type: ignore[return-value]

    def typed_get_or_none(self, name: str, type_: type[T]) -> T | None:
        """类型化获取，不存在时返回 None。"""
        svc = self._services.get(name)
        if svc is None:
            return None
        return svc  # type: ignore[return-value]

    @contextmanager
    def isolate(self) -> Iterator["ServiceRegistry"]:
        """测试隔离上下文管理器：保存当前状态，退出时自动恢复。

        使用方式：
            with registry.isolate():
                registry.register(Services.LLM, mock_llm)
                # 测试...
            # 退出后 registry._services 自动恢复
        """
        saved = dict(self._services)
        try:
            yield self
        finally:
            self._services.clear()
            self._services.update(saved)

    @property
    def all_services(self) -> dict[str, Any]:
        """返回当前所有注册的服务（只读快照）。"""
        return dict(self._services)

    def swap_services(self, new_services: dict[str, Any]) -> None:
        """原子替换所有已注册的服务（用于蓝绿热重载）。

        一次性用新 dict 替换内部注册表，避免 clear+re-register 窗口。

        Args:
            new_services: 新的服务字典
        """
        self._services = dict(new_services)


# 每个 asyncio Task 独立的 bot adapter，避免全局注册竞争
# 由 handlers/message.py 在每次消息处理前设置
_current_bot_adapter: contextvars.ContextVar[Optional["BotProtocol"]] = (
    contextvars.ContextVar("_current_bot_adapter", default=None)
)


def set_current_bot_adapter(adapter: "BotProtocol | None") -> None:
    """设置当前 asyncio Task 的 Bot 适配器（用于并发安全的请求上下文注入）。"""
    _current_bot_adapter.set(adapter)

registry = ServiceRegistry()
# 全局注册表单例：业务代码直接 import registry / Services 使用（单例模式，跨模块共享）


class Services:
    """服务类型常量 + 类型化访问器。

    使用 Services.xxx() 替代 registry.get(Services.XXX) 以获得 IDE 自动补全。

    访问器分两种：
      - Services.xxx()     → 返回 Optional[T]，服务不存在时返回 None
      - Services.require_xxx() → 返回 T，服务不存在时抛 ServiceNotFoundError
    """

    # ── 服务 key 常量 ───────────────────────────────────────────
    LLM = "llm_service"
    MEMORY = "memory_service"
    OCR = "ocr_service"
    AUDIT = "audit_service"
    MEME = "meme_service"
    IMAGE_CAPTION = "image_caption_service"
    AGENT = "agent_service"
    WECHAT = "wechat_bot"
    QQBOT = "qqbot_bot"
    BOT = "bot_adapter"

    # ── 类型化访问器 ────────────────────────────────────────────

    @classmethod
    def llm(cls) -> Optional["LLMService"]:
        """获取 LLM 服务（可选）。"""
        return registry.typed_get_or_none(cls.LLM, "LLMService")  # type: ignore[return-value]

    @classmethod
    def require_llm(cls) -> "LLMService":
        """获取 LLM 服务（必需），不存在时抛异常。"""
        return registry.typed_get(cls.LLM, "LLMService")  # type: ignore[return-value]

    @classmethod
    def memory(cls) -> Optional["MemoryService"]:
        """获取记忆服务（可选）。"""
        return registry.typed_get_or_none(cls.MEMORY, "MemoryService")  # type: ignore[return-value]

    @classmethod
    def require_memory(cls) -> "MemoryService":
        """获取记忆服务（必需）。"""
        return registry.typed_get(cls.MEMORY, "MemoryService")  # type: ignore[return-value]

    @classmethod
    def ocr(cls) -> Optional["OCRService"]:
        """获取 OCR 服务（可选）。"""
        return registry.typed_get_or_none(cls.OCR, "OCRService")  # type: ignore[return-value]

    @classmethod
    def audit(cls) -> Optional["AuditService"]:
        """获取审核服务（可选）。"""
        return registry.typed_get_or_none(cls.AUDIT, "AuditService")  # type: ignore[return-value]

    @classmethod
    def meme(cls) -> Optional["MemeService"]:
        """获取表情包服务（可选）。"""
        return registry.typed_get_or_none(cls.MEME, "MemeService")  # type: ignore[return-value]

    @classmethod
    def image_caption(cls) -> Optional["ImageCaptionService"]:
        """获取图像描述服务（可选）。"""
        return registry.typed_get_or_none(cls.IMAGE_CAPTION, "ImageCaptionService")  # type: ignore[return-value]

    @classmethod
    def agent(cls) -> Any | None:
        """获取 Agent 服务（可选）。"""
        return registry.typed_get_or_none(cls.AGENT, Any)  # type: ignore[return-value]

    @classmethod
    def wechat(cls) -> Any | None:
        """获取微信桥接服务（可选）。"""
        return registry.typed_get_or_none(cls.WECHAT, Any)  # type: ignore[return-value]

    @classmethod
    def qqbot(cls) -> Any | None:
        """获取官方 QQ Bot 适配器（可选）。"""
        return registry.typed_get_or_none(cls.QQBOT, Any)  # type: ignore[return-value]

    @classmethod
    def bot(cls) -> Optional["BotProtocol"]:
        """获取 Bot 适配器（可选）。

        优先使用 contextvar（每个 asyncio Task 独立），
        回退到全局注册表（旧路径兼容）。仅存在于请求处理生命周期内。
        """
        adapter = _current_bot_adapter.get()
        if adapter is not None:
            return adapter
        return registry.typed_get_or_none(cls.BOT, "BotProtocol")  # type: ignore[return-value]

    @classmethod
    def require_bot(cls) -> "BotProtocol":
        """获取 Bot 适配器（必需），不存在时抛异常。"""
        adapter = _current_bot_adapter.get()
        if adapter is not None:
            return adapter
        return registry.typed_get(cls.BOT, "BotProtocol")  # type: ignore[return-value]
