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

import asyncio
import os
import platform
import time
from pathlib import Path

import psutil
from fastapi import APIRouter, Depends, Query

from base.config_view_base import get_config_view
from base.service_registry import Services
from core.config_view import WebUIConfig
from utils.infra.circuit_breaker import get_all_cb_stats
from utils.text.text_utils import mask_qq

from .. import get_bot, get_start_time
from .auth import verify_admin


def _get_cfg() -> WebUIConfig:
    return get_config_view(WebUIConfig)

router = APIRouter()

# 日志 API 无参数时的最大返回行数，防止全量读取拖垮内存与响应体积
_MAX_LOG_LINES = 2000


def get_cpu_info():
    try:
        # 尝试从 /proc/cpuinfo 读取型号
        model = "Unknown"
        try:
            with open("/proc/cpuinfo") as f:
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
    若 lines 为 None 或 <=0，则返回日志文件末尾最多 _MAX_LOG_LINES 行；
    否则返回最后 lines 行。
    日志行按时间升序排列（最早行在前）。

    实现采用从文件末尾反向分块读取，避免全量加载大日志文件。
    """
    log_path = Path(__file__).parent.parent.parent / "logs" / "console.log"
    if not log_path.exists():
        return ["日志文件不存在"]
    try:
        # 双重钳制：显式传入超大值也在 _MAX_LOG_LINES 内，防止内存被大日志读爆
        limit = min(lines if lines and lines > 0 else _MAX_LOG_LINES, _MAX_LOG_LINES)
        if limit <= 0:
            return []
        tail_lines: list[bytes] = []
        with open(log_path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            pos = size
            block = 8192
            buf = b""
            while pos > 0 and len(tail_lines) < limit:
                read_size = min(block, pos)
                pos -= read_size
                f.seek(pos)
                buf = f.read(read_size) + buf
                if buf.count(b"\n") >= limit:
                    # 缓冲中已有足够行数：切出末尾 limit 行
                    tail_lines = buf.split(b"\n")[-limit - 1:]
                    break
            else:
                # 文件较小，读取全部
                tail_lines = buf.split(b"\n")
        result = []
        for ln in tail_lines:
            ln = ln.decode("utf-8", errors="replace").strip()
            if ln:
                result.append(ln)
        return result[:limit]
    except Exception as e:
        return [f"读取日志失败: {e}"]


@router.get("/")
async def get_status(
    logs_limit: int = Query(
        default=None,
        ge=0,
        le=_MAX_LOG_LINES,
        description="返回最近日志条数。不传或为0则返回最近2000条日志。"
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
    except Exception:
        bot_online = False
        self_id = None

    # 获取启动时间
    start_time = get_start_time()
    uptime = time.time() - start_time if start_time > 0 else None

    # 获取记忆服务统计
    memory_service = Services.memory()
    mem_stats = None
    if memory_service:
        try:
            mem_stats = await memory_service.get_stats()
        except Exception:
            pass

    # 系统资源（同步 IO 放入线程池，避免阻塞事件循环）
    cpu_info = await asyncio.to_thread(get_cpu_info)
    try:
        # interval=0.5 是真实等待，async 端点中同步调用会阻塞事件循环 0.5s，
        # 仪表盘轮询期间机器人消息处理会周期性卡顿 → 放入线程池
        cpu_percent = await asyncio.to_thread(psutil.cpu_percent, 0.5)
    except Exception:
        # psutil 在受限环境（容器/沙箱）可能无法读取 CPU 使用率，降级为 0
        cpu_percent = 0.0
    mem_info = await asyncio.to_thread(get_memory_info)

    # 根据 logs_limit 参数决定读取日志的行数（大日志反向分块读取，放入线程池）
    if logs_limit and logs_limit > 0:
        logs = await asyncio.to_thread(get_log_lines, logs_limit)
    else:
        logs = await asyncio.to_thread(get_log_lines)  # None -> 全部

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
