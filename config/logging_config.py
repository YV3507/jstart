# config/logging_config.py
"""
日志初始化模块。

在启动早期配置根 logger（级别/格式），并处理自定义日志级别
（如 "SUCCESS"）在 NoneBot2/loguru 侧的注册，供 bot 启动流程调用。
"""
from base.config_view_base import get_config_view
from core.config_view import EntryConfig
from utils.infra.logger import configure_root_logger


def _get_cfg() -> EntryConfig:
    return get_config_view(EntryConfig)


def setup_root_logger():
    """按当前配置（log_level/log_format）配置根 logger。"""
    cfg = _get_cfg()
    configure_root_logger(level=cfg.log_level, log_format=cfg.log_format)

def setup_nonebot_log_level():
    """在 loguru 中注册 "SUCCESS" 级别（若尚不存在），保证 NoneBot 日志可用。"""
    from loguru import logger as loguru_logger
    cfg = _get_cfg()
    if cfg.log_level.upper() == "SUCCESS" and "SUCCESS" not in getattr(loguru_logger._core, "levels", {}):  # type: ignore[union-attr]
        loguru_logger.level("SUCCESS", no=25, color="<green>")


def notice_event_log_filter(record) -> str | bool:
    """将 nonebot 的通知事件日志（`[notice.*]` 前缀）降级为 DEBUG。

    群成员变动（批量踢人/加群）等 notice 事件在触发时会瞬时涌入，
    属于正常运维噪音且与机器人业务无关：逐条打印到 SUCCESS 级日志
    只会放大磁盘占用与日志解析负担。此处统一降为 DEBUG 级，
    仅在 log_level 包含 DEBUG 时可见，便于故障时按需排查。

    返回 str（级别名）或 bool：loguru 运行期支持，但其类型标注
    仅声明 bool，调用方需忽略类型检查。
    """
    name = record.get("name") or ""
    message = record.get("message") or ""
    if name == "nonebot" and message.startswith("[notice."):
        return "DEBUG"
    return True
