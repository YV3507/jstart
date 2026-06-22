# base/config_view_base.py
"""
配置视图基类（ConfigView）。

子类设置 _FIELD_NAMES 类变量声明需要暴露的字段名列表，
from_global() 从全局 Settings 读取对应值构造实例。

推荐风格：

    class MyConfig(ConfigViewBase):
        _FIELD_NAMES = ["foo", "bar", "baz"]

支持直接构造：MyConfig(foo="x", bar=42)
未指定的字段自动从全局 Settings 获取默认值。
"""

from typing import TypeVar, Any, ClassVar, Optional, List

T = TypeVar('T', bound='ConfigViewBase')


class ConfigViewBase:
    """
    配置视图基类。

    子类通过设置 _FIELD_NAMES 类变量声明需要暴露的字段名列表，
    from_global() 从全局 Settings 读取对应值构造实例。

    支持直接构造：LLMServiceConfig(enable_adaptive_routing=True, ...)
    """

    _FIELD_NAMES: ClassVar[Optional[List[str]]] = None

    def __init__(self, **kwargs):
        vals = {}
        from config.config_loader import config as cfg
        for name in self._FIELD_NAMES or ():
            if name in kwargs:
                vals[name] = kwargs.pop(name)
            else:
                vals[name] = getattr(cfg, name, None)
        if kwargs:
            raise TypeError(
                f"'{type(self).__name__}' got unexpected keyword arguments: {list(kwargs.keys())}"
            )
        object.__setattr__(self, '_values', vals)

    def __getattr__(self, name: str) -> Any:
        """通过 _values 字典访问字段值。"""
        if name.startswith('_'):
            raise AttributeError(name)
        try:
            return self.__dict__['_values'][name]
        except KeyError:
            raise AttributeError(
                f"'{type(self).__name__}' object has no attribute '{name}'"
            )

    def __repr__(self) -> str:
        cls_name = type(self).__name__
        if '_values' in self.__dict__:
            items = ', '.join(f'{k}={v!r}' for k, v in self.__dict__['_values'].items())
            return f'{cls_name}({items})'
        return object.__repr__(self)

    @classmethod
    def from_global(cls: type[T]) -> T:
        from config.config_loader import config as cfg
        vals = {name: getattr(cfg, name) for name in (cls._FIELD_NAMES or ())}
        obj = cls.__new__(cls)
        object.__setattr__(obj, '_values', vals)
        return obj
