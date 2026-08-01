# base/configurable.py
"""
Configurable 混入类。

为需要动态读取配置的服务类提供统一的 _get_cfg() 方法。
通过声明 _config_cls 类变量指定对应的 ConfigView 类，
子类在初始化时可传入 cfg 实例（测试注入），
未传入时自动从全局配置构建 ConfigView。

设计原则：
  - 测试注入：构造时传入 cfg 实例即可绕过全局配置，无需 mock
  - 热重载兼容：每次调用 _get_cfg() 都重新 from_global()，保证读到的配置最新
  - 延迟绑定：from_global() 内部使用延迟 import 避免循环依赖

使用方式：
    class MyService(Configurable):
        _config_cls = MyServiceConfig

        async def do_something(self):
            cfg = self._get_cfg()
            # 使用 cfg.some_field
            ...

    # 测试
    mock_cfg = MyServiceConfig(timeout=999)
    svc = MyService(cfg=mock_cfg)

关联文档：
  - ConfigView 基类：base/config_view_base.py
  - ConfigView 实现：base/config_views/service_configs.py, system_configs.py
  - 配置加载：config/config_loader.py
  - 配置架构文档：docs/architecture.md#24-配置管理与热重载
"""

from typing import Any, ClassVar


class Configurable:
    """配置注入混入类。

    服务类继承此类后获得统一的 _get_cfg() 方法，
    支持测试注入（构造时传 cfg）和生产环境自动读取（from_global）。

    ClassVar:
        _config_cls: 对应的 ConfigView 类，子类必须设置
    """

    _config_cls: ClassVar[type | None] = None
    """对应的 ConfigView 类。子类需覆盖为此值。"""

    def __init__(self, cfg: object | None = None):
        """初始化配置注入。

        Args:
            cfg: 可选的 ConfigView 实例。传 None 时使用全局配置。
        """
        self._cfg = cfg

    def _get_cfg(self) -> Any:
        """获取当前配置视图。

        如果构造时注入了 cfg 实例，直接返回（测试模式）；
        否则每次从全局配置重新构建（生产模式）。

        Returns:
            ConfigView 实例，提供了类型安全的属性访问
        """
        if self._cfg is not None:
            return self._cfg
        if self._config_cls is None:
            raise RuntimeError("Configurable._config_cls is None — not properly configured")
        return self._config_cls.from_global()
