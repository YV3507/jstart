# webui/api/status.py
"""
系统状态查询 API — 仪表盘数据源。

职责：
  提供机器人运行时状态查询接口，包括：
  - 系统信息（CPU / 内存 / 磁盘 / 平台）
  - 各服务注册状态
  - 熔断器健康状态
  - 实时日志 SSE 流

无外部依赖，所有数据通过 psutil / ServiceRegistry / driver 本地获取。

关联文档：
  - WebUI 前端仪表盘：webui-frontend/src/pages/Dashboard/
  - 服务注册表：base/service_registry.py
  - 熔断器实现：utils/infra/circuit_breaker.py
"""

import time
import psutil
import platform
from pathlib import Path
from fastapi import APIRouter, Depends, Query
from nonebot import get_bot, get_driver
from core.config_view import WebUIConfig
from base.service_registry import Services
from utils.text.text_utils import mask_qq
from utils.infra.circuit_breaker import get_all_cb_stats
from .auth import verify_admin


def _get_cfg() -> WebUIConfig:
    return WebUIConfig.from_global()

router = APIRouter()


def get_cpu_info():
    try:
        # 尝试从 /proc/cpuinfo 读取型号
        model = "Unknown"
        try:
            with open("/proc/cpuinfo", "r") as f:
                for line in f:
                    if "model name" in line:
                        model = line.split(":")[1].strip()
                        break
        except Exception:
            pass
        if model == "Unknown":
            model = platform.processor() or "Unknown"

        cores = psutil.cpu_count(logical=True)
        physical_cores = psutil.cpu_count(logical=False)
        cpu_freq = psutil.cpu_freq()
        max_freq = round(cpu_freq.max) if cpu_freq and cpu_freq.max else None
        current_freq = round(cpu_freq.current) if cpu_freq and cpu_freq.current else None

        return {
            "model": model,
            "cores": cores or 0,
            "physical_cores": physical_cores or 0,
            "max_freq_mhz": max_freq,
            "current_freq_mhz": current_freq,
        }
    except Exception:
        return {"model": "Unknown", "cores": 0, "physical_cores": 0, "max_freq_mhz": None, "current_freq_mhz": None}


def get_memory_info():
    """获取内存详细信息"""
    mem = psutil.virtual_memory()
    return {
        "total_gb": round(mem.total / (1024**3), 2),
        "used_gb": round(mem.used / (1024**3), 2),
        "available_gb": round(mem.available / (1024**3), 2),
        "percent": mem.percent,
    }


def get_log_lines(lines: int | None = None):
    """
    读取最近的日志行。
    若 lines 为 None 则返回日志文件中的所有行（不包括空行）；
    否则返回最后 lines 行。
    日志行按时间升序排列（最早行在前）。
    """
    log_path = Path(__file__).parent.parent.parent / "logs" / "console.log"
    if not log_path.exists():
        return ["日志文件不存在"]
    try:
        with open(log_path, "r", encoding="utf-8") as f:
            all_lines = [line.strip() for line in f if line.strip()]
        if lines is None or lines <= 0:
            return all_lines
        return all_lines[-lines:] if len(all_lines) >= lines else all_lines
    except Exception as e:
        return [f"读取日志失败: {e}"]


@router.get("/")
async def get_status(
    logs_limit: int = Query(
        default=None,
        ge=0,
        description="返回最近日志条数。不传或为0则返回全部日志。"
    ),
    _=Depends(verify_admin)
):
    """
    获取机器人状态、系统资源、日志。
    新增 logs_limit 参数可限制返回的日志行数，方便前端优化加载。
    日志顺序为时间升序（最早的在前面）。
    """
    # 获取机器人状态
    bot = None
    try:
        bot = get_bot()
        bot_online = True
        self_id = bot.self_id
    except Exception as e:
        bot_online = False
        self_id = None

    # 获取启动时间
    driver = get_driver()
    start_time = getattr(driver, '_start_time', None)
    if start_time is None and bot_online and bot is not None:
        start_time = getattr(bot, 'start_time', None)
    uptime = time.time() - start_time if start_time else None

    # 获取记忆服务统计
    memory_service = Services.memory()
    mem_stats = None
    if memory_service:
        try:
            mem_stats = await memory_service.get_stats()
        except Exception:
            pass

    # 系统资源
    cpu_info = get_cpu_info()
    cpu_percent = psutil.cpu_percent(interval=0.5)
    mem_info = get_memory_info()

    # 根据 logs_limit 参数决定读取日志的行数
    if logs_limit and logs_limit > 0:
        logs = get_log_lines(logs_limit)
    else:
        logs = get_log_lines()  # None -> 全部

    return {
        "bot_online": bot_online,
        "self_id": mask_qq(self_id) if self_id else None,
        "uptime": uptime,
        "cpu": {
            "model": cpu_info["model"],
            "cores": cpu_info["cores"],
            "physical_cores": cpu_info["physical_cores"],
            "max_freq_mhz": cpu_info["max_freq_mhz"],
            "current_freq_mhz": cpu_info["current_freq_mhz"],
            "percent": cpu_percent,
        },
        "memory": mem_info,
        "memory_records": mem_stats,
        "admin_ids": [mask_qq(uid) for uid in _get_cfg().admin_ids],
        "llm_model": _get_cfg().llm_model,
        "external_services": get_all_cb_stats(),
        "logs": logs,
    }