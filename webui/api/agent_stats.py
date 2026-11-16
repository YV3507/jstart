# webui/api/agent_stats.py
"""
Agent 运行观测 API — 聚合 `logs/agent.log`（JSONL）为观测面板数据。

职责：
  - 读取独立的 agent 运行追踪日志（`core/agent_trace.py` 写入）
  - 按时间窗口聚合会话数、回复/沉默/兜底、LLM 调用耗时与 token 用量
  - 输出工具使用、会话排行、最近会话与时间分桶，供 WebUI「观测面板」展示

设计：
  - 只读文件，不触碰运行时状态；文件按 (mtime, size) 缓存解析结果
  - 聚合逻辑为纯函数 `compute_stats()`，便于单测
  - 解析失败的半行（进程中断写入）直接跳过，不影响整体

关联文档：
  - 追踪写入：core/agent_trace.py
  - 观测面板：webui-frontend/src/pages/Observe/
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from statistics import mean
from typing import Any

from fastapi import APIRouter, Depends, Query

from webui.api.auth import verify_admin

router = APIRouter()

_AGENT_LOG_PATH = Path(__file__).resolve().parents[2] / "logs" / "agent.log"

# 解析缓存：文件未变化时复用，避免每次轮询都重新解析 10MB
_cache_lock = asyncio.Lock()
_cache: dict[str, Any] = {"key": None, "rows": []}

# 单次最多解析的行数（10MB 轮转文件约 2 万行，硬上限防御异常膨胀）
_MAX_ROWS = 50000

_TS_FORMAT = "%Y-%m-%d %H:%M:%S.%f"


def _parse_ts(value: Any) -> datetime | None:
    """解析追踪日志中的毫秒时间戳。"""
    if not value:
        return None
    text = str(value)
    try:
        return datetime.strptime(text, _TS_FORMAT)
    except ValueError:
        return None


def _percentile(values: list[float], ratio: float) -> float:
    """线性插值分位数（values 为空返回 0）。"""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    pos = (len(ordered) - 1) * ratio
    low = int(pos)
    high = min(low + 1, len(ordered) - 1)
    frac = pos - low
    return float(ordered[low] * (1 - frac) + ordered[high] * frac)


def _bucket_seconds(window_minutes: int) -> int:
    """按窗口长度选择时间桶宽度：1h→5min，24h→1h，7d→6h。"""
    if window_minutes <= 180:
        return 300
    if window_minutes <= 1440:
        return 3600
    return 21600


def _text_preview(value: Any, limit: int = 80) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[:limit] + "…"


def compute_stats(
    rows: list[dict[str, Any]],
    *,
    window_minutes: int = 1440,
    conversation_limit: int = 10,
    recent_limit: int = 20,
) -> dict[str, Any]:
    """把追踪行聚合为观测面板所需的结构（纯函数，便于测试）。

    Args:
        rows: `logs/agent.log` 解析后的字典列表（按写入顺序）
        window_minutes: 统计窗口（分钟）
        conversation_limit: 会话排行返回条数
        recent_limit: 最近会话返回条数

    Returns:
        dict: 含 window/totals/latency/tokens/tools/conversations/hourly/recent
    """
    now = datetime.now()
    window_minutes = max(1, int(window_minutes))
    since = now - timedelta(minutes=window_minutes)

    totals: Counter[str] = Counter()
    latency_values: dict[str, list[float]] = defaultdict(list)
    tools: Counter[str] = Counter()
    tool_failures: Counter[str] = Counter()
    conversations: dict[str, dict[str, Any]] = {}
    runs: dict[str, dict[str, Any]] = {}
    events: list[dict[str, Any]] = []

    tokens_prompt = 0
    tokens_completion = 0
    last_ts: datetime | None = None

    for row in rows:
        ts = _parse_ts(row.get("ts"))
        if ts is None or ts < since or ts > now + timedelta(minutes=5):
            continue
        events.append(row)
        if last_ts is None or ts > last_ts:
            last_ts = ts

        trace_id = str(row.get("trace_id") or "")
        event = str(row.get("event") or "")
        conversation_id = str(row.get("conversation_id") or "")

        run = runs.setdefault(
            trace_id,
            {
                "trace_id": trace_id,
                "conversation_id": conversation_id,
                "platform": row.get("platform") or "",
                "user": row.get("user") or "",
                "ts": ts,
                "started": None,
                "status": "running",
                "text": "",
                "llm_calls": 0,
                "tool_calls": 0,
                "reply_attempts": 0,
                "duration_ms": None,
                "fallback": False,
            },
        )
        if event == "session_start":
            run["started"] = ts
            run["text"] = str(row.get("text") or "")
        elif event == "llm_call":
            totals["llm_calls"] += 1
            run["llm_calls"] += 1
            duration = row.get("duration_ms")
            if isinstance(duration, (int, float)) and duration >= 0:
                latency_values["llm_ms"].append(float(duration))
            usage = row.get("usage")
            if isinstance(usage, dict):
                tokens_prompt += int(usage.get("prompt_tokens") or 0)
                tokens_completion += int(usage.get("completion_tokens") or 0)
            if row.get("error"):
                totals["llm_errors"] += 1
        elif event == "tool_call":
            totals["tool_calls"] += 1
            run["tool_calls"] += 1
            name = str(row.get("tool") or "")
            if name:
                tools[name] += 1
                if not row.get("ok", True):
                    tool_failures[name] += 1
        elif event == "reply":
            status = str(row.get("status") or "")
            run["reply_attempts"] += 1
            if status == "sent":
                totals["reply_sent"] += 1
            elif status == "audit_blocked":
                totals["reply_audit_blocked"] += 1
            elif status == "send_failed":
                totals["reply_send_failed"] += 1
            else:
                totals["reply_other"] += 1
        elif event == "reply_fallback":
            totals["fallbacks"] += 1
            run["fallback"] = True
        elif event == "finish":
            status = str(row.get("status") or "error")
            run["status"] = status
            totals[f"finished_{status}"] += 1
            duration = row.get("duration_ms")
            if isinstance(duration, (int, float)) and duration >= 0:
                latency_values["run_ms"].append(float(duration))
                run["duration_ms"] = duration
            if row.get("text"):
                run["text"] = str(row.get("text") or "")

        # 会话聚合
        conv = conversations.setdefault(
            conversation_id,
            {
                "conversation_id": conversation_id,
                "platform": "",
                "user": "",
                "runs": 0,
                "replies": 0,
                "silent": 0,
                "fallbacks": 0,
                "last_ts": None,
                "last_text": "",
            },
        )
        if not conv["platform"]:
            conv["platform"] = row.get("platform") or ""
        if not conv["user"]:
            conv["user"] = row.get("user") or ""
        if conv["last_ts"] is None or ts > conv["last_ts"]:
            conv["last_ts"] = ts
        if event == "finish":
            conv["runs"] += 1
            if str(row.get("status")) == "replied":
                conv["replies"] += 1
            elif str(row.get("status")) == "silent":
                conv["silent"] += 1
            if row.get("text"):
                conv["last_text"] = str(row.get("text") or "")
        elif event == "reply_fallback":
            conv["fallbacks"] += 1

    # 会话最终状态（未收到 finish 的视为异常中断）
    for run in runs.values():
        if run["status"] == "running":
            run["status"] = "aborted"
            totals["finished_aborted"] += 1

    run_list = list(runs.values())
    totals["runs"] = len(run_list)
    totals["replied"] = totals["finished_replied"]
    totals["silent"] = totals["finished_silent"]
    totals["errors"] = totals["finished_error"] + totals["finished_timeout"] + totals["finished_cancelled"]

    runs_by_conversation: Counter[str] = Counter()
    for run in run_list:
        runs_by_conversation[run["conversation_id"]] += 1

    # 时间分桶
    bucket = _bucket_seconds(window_minutes)
    start = since
    bucket_count = max(1, int((now - start).total_seconds() // bucket) + 1)
    hourly: list[dict[str, Any]] = [
        {
            "start": (start + timedelta(seconds=bucket * idx)).strftime("%m-%d %H:%M"),
            "sessions": 0,
            "replies": 0,
            "llm_calls": 0,
        }
        for idx in range(bucket_count)
    ]
    for run in run_list:
        base = run["started"] or run["ts"]
        idx = int((base - start).total_seconds() // bucket)
        if 0 <= idx < len(hourly):
            hourly[idx]["sessions"] += 1
            if run["status"] == "replied":
                hourly[idx]["replies"] += 1
    for row in events:
        if row.get("event") != "llm_call":
            continue
        ts = _parse_ts(row.get("ts"))
        if ts is None:
            continue
        idx = int((ts - start).total_seconds() // bucket)
        if 0 <= idx < len(hourly):
            hourly[idx]["llm_calls"] += 1

    def _conv_sort(item: dict[str, Any]):
        return (item["runs"], item["last_ts"] or datetime.min)

    conversation_list = sorted(conversations.values(), key=_conv_sort, reverse=True)
    conversation_list = [
        {
            **item,
            "last_ts": item["last_ts"].strftime("%m-%d %H:%M:%S") if item["last_ts"] else None,
            "last_text": _text_preview(item["last_text"], 60),
        }
        for item in conversation_list
    ][: max(1, conversation_limit)]

    recent = sorted(
        (run for run in run_list if run["started"] or run["status"] != "aborted"),
        key=lambda item: item["ts"],
        reverse=True,
    )[: max(1, recent_limit)]

    run_ms = latency_values["run_ms"]
    llm_ms = latency_values["llm_ms"]

    return {
        "generated_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        "last_event_ts": last_ts.strftime("%Y-%m-%d %H:%M:%S") if last_ts else None,
        "window_minutes": window_minutes,
        "totals": {
            "runs": totals["runs"],
            "replied": totals["replied"],
            "silent": totals["silent"],
            "errors": totals["errors"],
            "fallbacks": totals["fallbacks"],
            "llm_calls": totals["llm_calls"],
            "llm_errors": totals["llm_errors"],
            "tool_calls": totals["tool_calls"],
            "reply_sent": totals["reply_sent"],
            "reply_audit_blocked": totals["reply_audit_blocked"],
            "reply_send_failed": totals["reply_send_failed"],
            "conversations": len(runs_by_conversation),
        },
        "latency_ms": {
            "run_avg": round(mean(run_ms), 1) if run_ms else 0,
            "run_p50": round(_percentile(run_ms, 0.5), 1),
            "run_p95": round(_percentile(run_ms, 0.95), 1),
            "llm_avg": round(mean(llm_ms), 1) if llm_ms else 0,
            "llm_p95": round(_percentile(llm_ms, 0.95), 1),
        },
        "tokens": {
            "prompt": tokens_prompt,
            "completion": tokens_completion,
            "total": tokens_prompt + tokens_completion,
            "avg_per_run": round((tokens_prompt + tokens_completion) / len(run_list), 1)
            if run_list
            else 0,
        },
        "tools": [
            {
                "name": name,
                "count": count,
                "failures": tool_failures.get(name, 0),
            }
            for name, count in tools.most_common(20)
        ],
        "conversations": conversation_list,
        "hourly": hourly,
        "recent": [
            {
                "trace_id": run["trace_id"],
                "ts": run["ts"].strftime("%m-%d %H:%M:%S"),
                "conversation_id": run["conversation_id"],
                "platform": run["platform"],
                "user": run["user"],
                "status": run["status"],
                "duration_ms": run["duration_ms"],
                "llm_calls": run["llm_calls"],
                "tool_calls": run["tool_calls"],
                "fallback": run["fallback"],
                "text": _text_preview(run["text"]),
            }
            for run in recent
        ],
    }


def _read_rows(path: Path) -> list[dict[str, Any]]:
    """读取并解析 JSONL（跳过空行与损坏行，最多保留 _MAX_ROWS 行）。"""
    rows: list[dict[str, Any]] = []
    try:
        with open(path, encoding="utf-8", errors="replace") as fp:
            for line in fp:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(row, dict):
                    rows.append(row)
    except OSError:
        return []
    if len(rows) > _MAX_ROWS:
        rows = rows[-_MAX_ROWS:]
    return rows


def _load_rows_sync(path: Path) -> list[dict[str, Any]]:
    """带 (mtime, size) 缓存的同步读取；调用方负责线程池。"""
    try:
        stat = path.stat()
    except OSError:
        return []
    key = (stat.st_mtime_ns, stat.st_size)
    if _cache["key"] == key:
        return _cache["rows"]
    rows = _read_rows(path)
    _cache["key"] = key
    _cache["rows"] = rows
    return rows


@router.get("/stats")
async def get_agent_stats(
    window_minutes: int = Query(
        default=1440,
        ge=5,
        le=10080,
        description="统计窗口（分钟）：60=1 小时，1440=24 小时，10080=7 天",
    ),
    conversations: int = Query(default=10, ge=1, le=50, description="会话排行条数"),
    recent: int = Query(default=20, ge=1, le=100, description="最近会话条数"),
    _=Depends(verify_admin),
) -> dict[str, Any]:
    """聚合 agent 运行追踪日志，返回观测面板数据。"""
    async with _cache_lock:
        rows = await asyncio.to_thread(_load_rows_sync, _AGENT_LOG_PATH)
    stats = compute_stats(
        rows,
        window_minutes=window_minutes,
        conversation_limit=conversations,
        recent_limit=recent,
    )
    stats["log_available"] = _AGENT_LOG_PATH.exists()
    stats["log_path"] = str(_AGENT_LOG_PATH)
    return stats


@router.get("/health")
async def agent_stats_health(_=Depends(verify_admin)) -> dict[str, Any]:
    """轻量健康探测：日志是否存在、最后写入时间与行数（便于排查无数据）。"""
    path = _AGENT_LOG_PATH
    result: dict[str, Any] = {
        "log_available": path.exists(),
        "log_path": str(path),
        "last_modified": None,
        "size_bytes": 0,
    }
    if not path.exists():
        return result
    with contextlib.suppress(OSError):
        stat = path.stat()
        result["size_bytes"] = stat.st_size
        result["last_modified"] = time.strftime(
            "%Y-%m-%d %H:%M:%S", time.localtime(stat.st_mtime)
        )
    async with _cache_lock:
        rows = await asyncio.to_thread(_load_rows_sync, path)
    result["rows"] = len(rows)
    return result
