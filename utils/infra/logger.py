# utils/infra/logger.py
"""
全局 logger 配置与自定义级别

支持两种日志格式：
  - text（默认）：人类可读文本格式，适合终端查看
  - json：JSON Lines 格式，每条日志为一行 JSON，适合 ELK/Loki 等日志系统聚合分析

JSON 格式每条记录包含：
  - time:       ISO 8601 时间戳
  - level:      日志级别
  - logger:     logger 名称
  - message:    日志消息
  - conversation_id / user_id / step_name（在对应的日志调用中通过 extra 传入）
"""

import contextlib
import json
import logging
import sys
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

# 自定义 SUCCESS 级别
SUCCESS = 25
logging.addLevelName(SUCCESS, "SUCCESS")


class CustomLogger(logging.Logger):
    def success(self, msg, *args, **kwargs):
        """记录 SUCCESS 级别日志（自定义级别 25，介于 INFO 与 WARNING 之间）。

        用于标记关键的成功事件（如服务注册成功、机器人连接成功），
        在终端中以区别于普通 INFO 的颜色显示。

        Args:
            msg: 日志消息文本
            *args: 位置参数（用于 % 格式化）
            **kwargs: 关键字参数，支持 extra 字典注入自定义字段
        """
        if self.isEnabledFor(SUCCESS):
            self._log(SUCCESS, msg, args, **kwargs)


logging.setLoggerClass(CustomLogger)


class MappingFormatter(logging.Formatter):
    """将特定的 logger 名称映射为简洁名称"""
    def format(self, record):
        # 将 uvicorn 的 error/access 两个 logger 统一显示为 "uvicorn"，减少日志噪音
        if record.name in ("uvicorn.error", "uvicorn.access"):
            record.name = "uvicorn"
        return super().format(record)


class JsonFormatter(logging.Formatter):
    """JSON Lines 日志格式化器。

    每条日志序列化为一行 JSON，包含标准字段和 extra 中传入的自定义字段。

    使用方式：
        logger.info("用户消息", extra={"conversation_id": "group_123", "step_name": "check_permission"})
    """
    def format(self, record):
        log_entry = {
            "time": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        # 合并 extra 中的自定义字段（通过 logging extra 动态注入的属性）
        conversation_id = getattr(record, "conversation_id", None)
        if conversation_id:
            log_entry["conversation_id"] = conversation_id
        user_id = getattr(record, "user_id", None)
        if user_id:
            log_entry["user_id"] = user_id
        step_name = getattr(record, "step_name", None)
        if step_name:
            log_entry["step_name"] = step_name
        if record.exc_info and record.exc_info[0]:
            log_entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(log_entry, ensure_ascii=False)


def configure_root_logger(
    level: str = "INFO",
    log_file: str = "logs/console.log",
    log_format: str = "text",
):
    """
    配置根 logger。

    Args:
        level: 日志级别，支持 "SUCCESS"/"DEBUG"/"INFO"/"WARNING"/"ERROR"/"CRITICAL"
        log_file: 日志文件路径，默认为 "logs/console.log"。
                  若设为 None 或空字符串，则不输出到文件。
        log_format: 日志格式，"text" 为人类可读文本，"json" 为 JSON Lines。
    """
    root = logging.getLogger()
    level_map = {
        "SUCCESS": 25,
        "DEBUG": logging.DEBUG,
        "INFO": logging.INFO,
        "WARNING": logging.WARNING,
        "ERROR": logging.ERROR,
        "CRITICAL": logging.CRITICAL,
    }
    numeric_level = level_map.get(level.upper(), logging.INFO)
    root.setLevel(numeric_level)

    for h in root.handlers[:]:
        root.removeHandler(h)
        with contextlib.suppress(Exception):
            h.close()  # 某些 handler（如已关闭的 StreamHandler）close 失败可忽略

    is_json = log_format.lower() == "json"

    # 控制台 handler
    console = logging.StreamHandler(sys.stdout)
    if is_json:
        console.setFormatter(JsonFormatter())
    else:
        console.setFormatter(MappingFormatter(
            "%(asctime)s [%(levelname)s] %(name)s | %(message)s",
            datefmt="%m-%d %H:%M:%S",
        ))
    root.addHandler(console)

    # 文件 handler
    if log_file:
        log_path = Path(log_file)
        log_path.parent.mkdir(parents=True, exist_ok=True)

        # 使用 RotatingFileHandler 防止日志文件无限增长拖垮磁盘
        # （默认 10MB/份 × 5 份备份）
        file_handler = RotatingFileHandler(
            log_file,
            maxBytes=10 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        file_handler.setLevel(numeric_level)
        if is_json:
            file_handler.setFormatter(JsonFormatter())
        else:
            file_handler.setFormatter(MappingFormatter(
                "%(asctime)s [%(levelname)s] %(name)s | %(message)s",
                datefmt="%m-%d %H:%M:%S",
            ))
        root.addHandler(file_handler)


# 全局 logger 对象
logger: CustomLogger = logging.getLogger("jstart")  # type: ignore[assignment]
