# config/logging_config.py
import logging
from utils.infra.logger import configure_root_logger, SUCCESS
from core.config_view import EntryConfig


def _get_cfg() -> EntryConfig:
    return EntryConfig.from_global()


def setup_root_logger():
    cfg = _get_cfg()
    configure_root_logger(level=cfg.log_level, log_format=cfg.log_format)

def setup_nonebot_log_level():
    from loguru import logger as loguru_logger
    cfg = _get_cfg()
    if cfg.log_level.upper() == "SUCCESS" and "SUCCESS" not in getattr(loguru_logger._core, "levels", {}):  # type: ignore[union-attr]
        loguru_logger.level("SUCCESS", no=25, color="<green>")
