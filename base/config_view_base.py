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

╔══════════════════════════════════════════════════════════════════════════════╗
║  重要：禁止在模块级别调用 from_global() / _get_cfg()                      ║
╠══════════════════════════════════════════════════════════════════════════════╣
║  from_global() 内部通过 config.xxx → get_settings() → _create_settings()  ║
║  懒加载 Settings 实例。若在模块导入时调用，会导致 Settings 在               ║
║  Application.bootstrap() 执行 sync_webui_editable_fields() 之前就被创建，  ║
║  此时 WRITABLE_FIELDS=set()，settings.json 中的值被静默过滤，                ║
║  所有配置退回到默认值。                                                    ║
║                                                                             ║
║  正确做法：始终在函数内部调用 from_global() 或 _get_cfg()，确保              ║
║  首次访问发生在 bootstrap() 完成之后。                                     ║
║                                                                             ║
║  错误示例（模块级）：                                                       ║
║      _cfg = HandlerConfig.from_global()          # ← 触发过早加载          ║
║      _cache = TTLCache(maxsize=_cfg.xxx, ...)                               ║
║                                                                             ║
║  正确示例（函数级）：                                                       ║
║      def _get_cfg() -> HandlerConfig:                                      ║
║          return HandlerConfig.from_global()                                 ║
║      _cache: TTLCache | None = None                                        ║
║      def _get_cache() -> TTLCache:                                         ║
║          global _cache                                                     ║
║          if _cache is None:                                                ║
║              _cache = TTLCache(maxsize=_get_cfg().xxx, ...)                ║
║          return _cache                                                     ║
╚══════════════════════════════════════════════════════════════════════════════╝
"""

from typing import Any, ClassVar, TypeVar

from typing_extensions import Self

from utils.infra.logger import logger

T = TypeVar("T", bound="ConfigViewBase")

# 已警告过的缺失字段名（全局去重，避免每个视图实例重复刷屏）
_missing_warned: set[str] = set()
# 哨兵：区分"字段存在但值为 None"与"字段完全不存在"
_MISSING = object()


class ConfigViewBase:
    """
    配置视图基类。

    子类通过设置 _FIELD_NAMES 类变量声明需要暴露的字段名列表，
    from_global() 从全局 Settings 读取对应值构造实例。

    支持直接构造：LLMServiceConfig(enable_adaptive_routing=True, ...)
    """

    _FIELD_NAMES: ClassVar[list[str] | None] = None

    @classmethod
    def _get_field(cls, cfg, name: str) -> Any:
        """读取配置字段，字段不存在时警告一次并返回 None（而非静默）。

        原因：_FIELD_NAMES 若含拼写错误，或 config/fields/*.py 缺失对应常量，
        旧实现会静默取 None，配置错误被掩盖到下游首次使用才爆炸（排查困难）。
        现在构造时即告警，定位配置定义错误。
        """
        value = getattr(cfg, name, _MISSING)
        if value is not _MISSING:
            return value
        if name not in _missing_warned:
            _missing_warned.add(name)
            logger.warning(
                f"配置视图 {cls.__name__} 引用字段 {name!r} 在全局配置中不存在——"
                f"请检查 _FIELD_NAMES 拼写或 config/fields/ 定义"
            )
        return None

    def __init__(self, **kwargs):
        vals = {}
        from config.config_loader import config as cfg
        for name in self._FIELD_NAMES or ():
            if name in kwargs:
                vals[name] = kwargs.pop(name)
            else:
                vals[name] = self._get_field(cfg, name)
        if kwargs:
            raise TypeError(
                f"'{type(self).__name__}' got unexpected keyword arguments: {list(kwargs.keys())}"
            )
        object.__setattr__(self, "_values", vals)

    def __getattr__(self, name: str) -> Any:
        """通过 _values 字典访问字段值。"""
        if name.startswith("_"):
            raise AttributeError(name)
        try:
            return self.__dict__["_values"][name]
        except KeyError:
            raise AttributeError(
                f"'{type(self).__name__}' object has no attribute '{name}'"
            ) from None

    def __repr__(self) -> str:
        cls_name = type(self).__name__
        if "_values" in self.__dict__:
            items = ", ".join(f"{k}={v!r}" for k, v in self.__dict__["_values"].items())
            return f"{cls_name}({items})"
        return object.__repr__(self)

    @classmethod
    def from_global(cls) -> Self:
        from config.config_loader import config as cfg
        vals = {name: cls._get_field(cfg, name) for name in (cls._FIELD_NAMES or ())}
        obj = cls.__new__(cls)
        object.__setattr__(obj, "_values", vals)
        return obj


def get_config_view(config_cls: type[T]) -> T:
    """模块级便捷函数：构造指定 ConfigView（等价于 ``XxxConfig.from_global()``）。

    与 :class:`base.configurable.Configurable` 混入类的 ``self._get_cfg()``
    对应，供非类模块统一使用，消除各模块重复实现的模块级 ``_get_cfg()``
    函数。注意：禁止在模块级调用（见本模块 docstring 的加载时序警告）。
    """
    return config_cls.from_global()
