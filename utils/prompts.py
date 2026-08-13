# utils/prompts.py
"""
PromptRegistry — 分层系统提示词注册表（由 config/prompts.py 迁入）。

架构：
  PromptRegistry 将系统提示词拆分为静态/动态两部分，通过 Order 值区分。
  静态部分（Order < 1000）在首次组装后缓存，动态部分每次实时渲染。
  两部分之间插入 DYNAMIC BOUNDARY 分隔符，确保 Provider 前缀缓存可命中静态部分。

用法：
  registry = PromptRegistry()
  registry.register(PromptSection("identity", lambda: "你是...", order=100))
  registry.register(PromptSection("memory", lambda: f"现在是{time}", order=1160))
  prompt = registry.assemble()
"""

from collections.abc import Callable

_DYNAMIC_BOUNDARY = "─── DYNAMIC BOUNDARY ───"
_STATIC_BOUNDARY_ORDER = 1000


class PromptSection:
    """提示词章节"""

    def __init__(
        self,
        name: str,
        content_func: Callable[[], str],
        order: int,
        enabled: bool = True,
    ):
        """
        Args:
            name: 章节名称，用于标识和日志
            content_func: 惰性求值函数，返回章节文本内容
            order: 渲染顺序，< 1000 为静态，>= 1000 为动态
            enabled: 是否启用
        """
        self.name = name
        self.content_func = content_func
        self.order = order
        self.enabled = enabled

    def render(self) -> str:
        """渲染章节内容"""
        if not self.enabled:
            return ""
        return self.content_func()

    @property
    def is_static(self) -> bool:
        """是否属于静态部分（order < 1000，可被缓存）。"""
        return self.order < _STATIC_BOUNDARY_ORDER


class PromptRegistry:
    """分层提示词注册表"""

    def __init__(self):
        self._sections: dict[str, PromptSection] = {}
        self._order: list[str] = []
        self._cached_static: str | None = None

    def register(self, section: PromptSection) -> None:
        """
        注册一个提示词章节。

        Args:
            section: 要注册的 PromptSection 实例
        """
        if section.name in self._sections:
            self._order.remove(section.name)
        self._sections[section.name] = section
        self._order.append(section.name)
        self._order.sort(key=lambda name: self._sections[name].order)
        if section.is_static:
            self._cached_static = None

    def unregister(self, name: str) -> None:
        """取消注册指定章节"""
        if name in self._sections:
            section = self._sections.pop(name)
            self._order.remove(name)
            if section.is_static:
                self._cached_static = None

    def get_section(self, name: str) -> PromptSection | None:
        """获取已注册的章节"""
        return self._sections.get(name)

    def enable_section(self, name: str, enabled: bool) -> None:
        """启用或禁用指定章节"""
        section = self._sections.get(name)
        if section:
            section.enabled = enabled
            if section.is_static:
                self._cached_static = None

    def invalidate_cache(self) -> None:
        """清除静态部分缓存（在 SystemPromptMixin 内容变更时调用）"""
        self._cached_static = None

    def assemble(self) -> str:
        """
        组装完整系统提示词。

        静态部分（Order < 1000）走缓存，动态部分实时渲染。
        两部分之间以 DYNAMIC_BOUNDARY 分隔。

        Returns:
            组装后的完整系统提示词字符串
        """
        static_parts = []
        dynamic_parts = []

        if self._cached_static is not None:
            static_text = self._cached_static
        else:
            for name in self._order:
                section = self._sections[name]
                if section.is_static:
                    content = section.render()
                    if content:
                        static_parts.append(content)
            static_text = "\n\n".join(static_parts) if static_parts else ""
            self._cached_static = static_text

        for name in self._order:
            section = self._sections[name]
            if not section.is_static:
                content = section.render()
                if content:
                    dynamic_parts.append(content)

        result = static_text
        if dynamic_parts:
            if result:
                result += f"\n\n{_DYNAMIC_BOUNDARY}\n\n"
            result += "\n\n".join(dynamic_parts)

        return result

    @property
    def section_count(self) -> int:
        """已注册的章节总数。"""
        return len(self._sections)

    @property
    def static_sections(self) -> list[str]:
        """静态章节名称列表（按渲染顺序）。"""
        return [n for n in self._order if self._sections[n].is_static]

    @property
    def dynamic_sections(self) -> list[str]:
        """动态章节名称列表（按渲染顺序）。"""
        return [n for n in self._order if not self._sections[n].is_static]


_global_registry: PromptRegistry | None = None


def get_prompt_registry() -> PromptRegistry:
    """获取全局 PromptRegistry 单例"""
    global _global_registry
    if _global_registry is None:
        _global_registry = PromptRegistry()
    return _global_registry


def setup_default_sections(system_prompt: str = "") -> None:
    """
    设置默认的系统提示词章节。
    在服务启动时调用，将 config 中的 system_prompt 注册为 identity 章节。

    Args:
        system_prompt: 来自配置的默认系统提示词
    """
    registry = get_prompt_registry()
    if system_prompt:
        registry.register(PromptSection(
            name="identity",
            content_func=lambda: system_prompt,
            order=100,
            enabled=True,
        ))
    registry.register(PromptSection(
        name="behavior",
        content_func=lambda: (
            "在回答时，请以当前用户问题为核心。保持回答简洁，"
            "除非用户明确要求详细说明。"
        ),
        order=200,
        enabled=True,
    ))
