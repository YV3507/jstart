# config/logging_config.py
from base.config_view_base import get_config_view
from core.config_view import EntryConfig
from utils.infra.logger import configure_root_logger


def _get_cfg() -> EntryConfig:
    return get_config_view(EntryConfig)


def setup_root_logger():
    cfg = _get_cfg()
    configure_root_logger(level=cfg.log_level, log_format=cfg.log_format)

def setup_nonebot_log_level():
    from loguru import logger as loguru_logger
    cfg = _get_cfg()
    if cfg.log_level.upper() == "SUCCESS" and "SUCCESS" not in getattr(loguru_logger._core, "levels", {}):  # type: ignore[union-attr]
        loguru_logger.level("SUCCESS", no=25, color="<green>")
