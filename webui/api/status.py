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
import contextlib
import json
import os
import platform
import time
from pathlib import Path

import psutil
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse

from base.config_view_base import get_config_view
from base.service_registry import Services
from core.config_view import WebUIConfig
from utils.infra.circuit_breaker import get_all_cb_stats
from utils.text.text_utils import mask_qq

from .. import get_start_time
from .auth import verify_admin


def _get_cfg() -> WebUIConfig:
    return get_config_view(WebUIConfig)

router = APIRouter()

# 日志 API 无参数时的最大返回行数，防止全量读取拖垮内存与响应体积
_MAX_LOG_LINES = 2000


def _mask_identity(value):
    """平台纯数字 ID 脱敏；命名空间 ID（含冒号）原样返回。"""
    if value in (None, ""):
        return None
    text = str(value)
    if ":" in text:
        return text
    return mask_qq(text)


def _protocol_statuses():
    """采集各协议的启用/在线状态（OneBot、微信桥接、官方 QQ Bot）。"""
    protocols = []

    onebot_online = False
    onebot_self = None
    onebot_detail = {}
    try:
        from nonebot import get_bots

        bots = get_bots()
        onebot_online = bool(bots)
        onebot_detail = {"bots": len(bots)}
        if bots:
            first = next(iter(bots.values()))
            onebot_self = str(getattr(first, "self_id", "") or "") or None
    except Exception:
        onebot_detail = {"error": "nonebot unavailable"}
    protocols.append(
        {
            "key": "onebot_v11",
            "label": "OneBot V11",
            "enabled": True,
            "online": onebot_online,
            "self_id": _mask_identity(onebot_self),
            "detail": onebot_detail,
        }
    )

    wechat = None
    with contextlib.suppress(Exception):
        wechat = Services.wechat()
    if wechat is None:
        protocols.append(
            {
                "key": "wechat",
                "label": "微信桥接",
                "enabled": False,
                "online": False,
                "self_id": None,
                "detail": {},
            }
        )
    else:
        wechat_status = {}
        with contextlib.suppress(Exception):
            wechat_status = wechat.status()
        protocols.append(
            {
                "key": "wechat",
                "label": "微信桥接",
                "enabled": True,
                "online": bool(wechat_status.get("logged_in"))
                and bool(wechat_status.get("bot_online")),
                "self_id": _mask_identity(wechat_status.get("self_id")),
                "detail": {
                    "logged_in": bool(wechat_status.get("logged_in")),
                    "heartbeat_task_running": bool(
                        wechat_status.get("heartbeat_task_running")
                    ),
                },
            }
        )

    qqbot = None
    with contextlib.suppress(Exception):
        qqbot = Services.qqbot()
    if qqbot is None:
        protocols.append(
            {
                "key": "qqbot",
                "label": "官方 QQ Bot",
                "enabled": False,
                "online": False,
                "self_id": None,
                "detail": {},
            }
        )
    else:
        qqbot_status = {}
        with contextlib.suppress(Exception):
            qqbot_status = qqbot.status()
        protocols.append(
            {
                "key": "qqbot",
                "label": "官方 QQ Bot",
                "enabled": True,
                "online": bool(qqbot_status.get("online")),
                "self_id": _mask_identity(qqbot_status.get("self_id")),
                "detail": {
                    "mode": qqbot_status.get("mode"),
                    "connected": bool(qqbot_status.get("connected")),
                    "ready": bool(qqbot_status.get("ready")),
                },
            }
        )

    return protocols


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


@router.get("/protocols")
async def get_protocols(_=Depends(verify_admin)):
    """
    各协议层在线状态快照（协议监测页轮询数据源）。

    不包含系统资源、日志等重量级字段，供前端高频轮询；返回结构：
    `{protocols: [{key,label,enabled,online,self_id,detail}], generated_at}`
    """
    return {
        "protocols": _protocol_statuses(),
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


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
    # 各协议在线状态（OneBot / 微信 / 官方 QQ Bot 分别判定）
    protocols = _protocol_statuses()
    online_protocols = [item for item in protocols if item["online"]]
    enabled_protocols = [item for item in protocols if item["enabled"]]
    bot_online = bool(online_protocols)
    chosen = online_protocols[0] if online_protocols else (
        enabled_protocols[0] if enabled_protocols else None
    )
    self_id = chosen["self_id"] if chosen else None

    # 获取启动时间
    start_time = get_start_time()
    uptime = time.time() - start_time if start_time > 0 else None

    # 获取记忆服务统计
    memory_service = Services.memory()
    mem_stats = None
    if memory_service:
        with contextlib.suppress(Exception):
            mem_stats = await memory_service.get_stats()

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
        "self_id": self_id,
        "protocols": protocols,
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


# ── 实时日志流（SSE） ─────────────────────────────────────────

def _read_log_increment(log_path: Path, pos: int) -> tuple[list[str], int]:
    """从 pos 偏移读取新增日志行，返回 (新行列表, 新偏移)。

    文件被轮转重建（当前大小 < 记录的 pos）时从头读取新文件，
    避免 RotatingFileHandler 切分后永久丢失新日志。
    """
    try:
        with open(log_path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            if size < pos:
                # 文件被轮转：从头读新文件
                f.seek(0)
                data = f.read()
            else:
                f.seek(pos)
                data = f.read()
            new_pos = f.tell()
    except OSError:
        return [], pos
    if not data:
        return [], new_pos
    lines = [ln for ln in data.decode("utf-8", errors="replace").split("\n") if ln.strip()]
    return lines, new_pos


@router.get("/logs/stream")
async def stream_logs(
    request: Request,
    tail: int = Query(default=200, ge=1, le=_MAX_LOG_LINES,
                      description="初始回放的日志行数"),
    _=Depends(verify_admin),
):
    """
    SSE 实时日志流。

    连接建立后先回放最近 tail 行（时间升序），随后每 1 秒增量推送
    新写入日志文件的每一行；每 15 秒发送一次注释心跳防止代理超时。

    客户端断开（fetch AbortController / 页面关闭）时生成器被取消，
    轮询循环随 asyncio.CancelledError 正常退出，不残留后台任务。
    行以 JSON 字符串传输（SSE `data:` 字段），保证换行/中文安全。
    """
    log_path = Path(__file__).parent.parent.parent / "logs" / "console.log"

    async def event_gen():
        if not log_path.exists():
            yield f"event: error\ndata: {json.dumps('日志文件不存在', ensure_ascii=False)}\n\n"
            return
        # 初始回放
        for line in await asyncio.to_thread(get_log_lines, tail):
            yield f"data: {json.dumps(line, ensure_ascii=False)}\n\n"
        # 增量轮询（初始偏移取当前文件末尾）
        try:
            with open(log_path, "rb") as f:
                f.seek(0, os.SEEK_END)
                pos = f.tell()
        except OSError:
            return
        tick = 0
        while True:
            new_lines, pos = await asyncio.to_thread(_read_log_increment, log_path, pos)
            for line in new_lines:
                yield f"data: {json.dumps(line, ensure_ascii=False)}\n\n"
            tick += 1
            if tick % 15 == 0:
                yield ": keep-alive\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(event_gen(), media_type="text/event-stream")
