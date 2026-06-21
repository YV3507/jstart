# base/configurable.py
from typing import Any, ClassVar, Optional, Type


class Configurable:
    _config_cls: ClassVar[Optional[type]] = None

    def __init__(self, cfg: Optional[object] = None):
        self._cfg = cfg

    def _get_cfg(self) -> Any:
        if self._cfg is not None:
            return self._cfg
        assert self._config_cls is not None
        return self._config_cls.from_global()
