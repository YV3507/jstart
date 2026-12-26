# core/agent_trace.py
"""Agent 运行追踪：独立于常规排障日志的 JSONL 记录。

背景：私聊消息已到达、管线无报错、但用户收不到回复时，仅靠 console.log
无法判断「LLM 究竟调用了什么工具、是否调用了 send_reply、发送结果是什么」。
常规日志会被 ``LOG_LEVEL`` 过滤（默认 SUCCESS），且内容分散。本模块提供
独立的追踪文件 ``logs/agent.log``，每次 agent 运行写入一组结构化事件：

  - ``session_start``：会话、平台、用户（脱敏）、入站文本预览；
  - ``llm_call``：模型、迭代序号、耗时、返回文本预览、请求的工具名；
  - ``tool_call``：工具名、参数预览、结果预览、耗时、异常；
  - ``reply``：每次 send_reply / 图片直发的发送结果（sent/audit_blocked/send_failed）；
  - ``finish``：本轮结束状态（replied/silent/error/timeout）与统计。

实现要点：
  - 使用独立 logger ``jstart.agent``（propagate=False），不受控制台日志
    级别影响；RotatingFileHandler 10MB × 3。
  - ``ContextVar`` 绑定当前运行的 trace，供 agent loop、工具执行与
    ReplySink 在不改函数签名的情况下写入同一 trace。
  - 文本一律截断到 ``AGENT_TRACE_TEXT_LIMIT`` 字符；用户/目标 ID 脱敏。
  - ``ENABLE_AGENT_TRACE`` 关闭时不创建 trace（``create_agent_trace`` 返回 None），
    调用方零开销。
"""

from __future__ import annotations

import contextlib
import json
import logging
import time
import uuid
from contextvars import ContextVar
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from utils.text.text_utils import mask_qq

_TRACE_LOGGER_NAME = "jstart.agent"
_TRACE_LOG_PATH = Path("logs/agent.log")
_TRACE_MAX_BYTES = 10 * 1024 * 1024
_TRACE_BACKUP_COUNT = 3
_DEFAULT_TEXT_LIMIT = 2000

_logger: logging.Logger | None = None
_CURRENT_TRACE: ContextVar["AgentTrace | None"] = ContextVar(
    "agent_trace", default=None
)


# ── 配置与初始化 ────────────────────────────────────────────────


def _trace_settings() -> tuple[bool, int]:
    """读取追踪开关与文本截断长度（读取失败时默认开启，便于排障）。"""
    try:
        from core.config_view import HandlerConfig

        cfg = HandlerConfig.from_global()
        enabled = bool(getattr(cfg, "enable_agent_trace", True))
        raw_limit = getattr(cfg, "agent_trace_text_limit", _DEFAULT_TEXT_LIMIT)
        limit = int(raw_limit or _DEFAULT_TEXT_LIMIT)
        return enabled, max(200, limit)
    except Exception:
        return True, _DEFAULT_TEXT_LIMIT


def configure_agent_trace(path: str | Path) -> None:
    """切换追踪文件并丢弃旧 handler（测试与部署脚本使用）。"""
    global _TRACE_LOG_PATH, _logger
    _TRACE_LOG_PATH = Path(path)
    if _logger is not None:
        for handler in list(_logger.handlers):
            _logger.removeHandler(handler)
            with contextlib.suppress(Exception):
                handler.close()
    _logger = None


def _get_logger() -> logging.Logger:
    global _logger
    if _logger is not None:
        return _logger
    trace_logger = logging.getLogger(_TRACE_LOGGER_NAME)
    trace_logger.setLevel(logging.DEBUG)
    trace_logger.propagate = False
    for handler in list(trace_logger.handlers):
        trace_logger.removeHandler(handler)
    _TRACE_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        _TRACE_LOG_PATH,
        maxBytes=_TRACE_MAX_BYTES,
        backupCount=_TRACE_BACKUP_COUNT,
        encoding="utf-8",
    )
    handler.setLevel(logging.DEBUG)
    handler.setFormatter(logging.Formatter("%(message)s"))
    trace_logger.addHandler(handler)
    _logger = trace_logger
    return trace_logger


# ── 工具函数 ────────────────────────────────────────────────────


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def _safe_id(value: Any) -> str:
    """ID 脱敏：数字/长 openid 截断，保留可区分的前缀。"""
    raw = str(value or "")
    if not raw:
        return ""
    try:
        return mask_qq(raw)
    except Exception:
        return raw[:12]


def _preview(value: Any, limit: int) -> str:
    text = "" if value is None else str(value)
    if len(text) <= limit:
        return text
    return f"{text[:limit]}…(截断 {len(text) - limit} 字)"


class AgentTrace:
    """一次 agent 运行的结构化追踪记录。"""

    def __init__(
        self,
        *,
        conversation_id: str = "",
        platform: str = "",
        user_id: str = "",
        user_name: str = "",
        message_id: str = "",
        text: str = "",
        text_limit: int | None = None,
        trace_id: str | None = None,
    ) -> None:
        self.trace_id = trace_id or uuid.uuid4().hex[:12]
        self.conversation_id = str(conversation_id or "")
        self.platform = str(platform or "")
        self.user_id = _safe_id(user_id)
        self.user_name = str(user_name or "")
        self.message_id = str(message_id or "")
        self._text_limit = max(200, int(text_limit or _DEFAULT_TEXT_LIMIT))
        self.started = time.monotonic()
        self.llm_calls = 0
        self.tool_calls = 0
        self.reply_attempts = 0
        self._write(
            "session_start",
            text=_preview(text, self._text_limit),
            user_name=self.user_name,
        )

    # ── 写入 ────────────────────────────────────────────────────

    def _write(self, event: str, **fields: Any) -> None:
        payload: dict[str, Any] = {
            "ts": _now(),
            "trace_id": self.trace_id,
            "conversation_id": self.conversation_id,
            "platform": self.platform,
            "user": self.user_id,
            "event": event,
        }
        for key, value in fields.items():
            if isinstance(value, str):
                payload[key] = _preview(value, self._text_limit)
            elif isinstance(value, (list, tuple)):
                payload[key] = [
                    _preview(item, self._text_limit) if isinstance(item, str) else item
                    for item in value
                ]
            elif isinstance(value, dict):
                # 保留数字/布尔等标量类型（usage 等统计字段不能被转成字符串）
                payload[key] = {
                    k: _preview(v, self._text_limit) if isinstance(v, str) else v
                    for k, v in value.items()
                }
            else:
                payload[key] = value
        with contextlib.suppress(Exception):  # 追踪写入失败绝不影响主流程
            _get_logger().info(json.dumps(payload, ensure_ascii=False, default=str))

    def event(self, kind: str, **fields: Any) -> None:
        """记录自定义事件（如 reply_fallback），字段按文本规则截断/脱敏。"""
        self._write(kind, **fields)

    # ── 事件 ────────────────────────────────────────────────────

    def llm_call(
        self,
        *,
        model: str,
        iteration: int,
        message_count: int,
        duration_ms: int,
        response: str = "",
        tool_calls: Any = (),
        tool_count: int | None = None,
        tool_names: str = "",
        finish_reason: str | None = None,
        usage: dict[str, int] | None = None,
        error: str | None = None,
    ) -> None:
        self.llm_calls += 1
        self._write(
            "llm_call",
            model=model,
            iteration=iteration,
            message_count=message_count,
            duration_ms=duration_ms,
            response=response,
            tool_calls=list(tool_calls or []),
            # 请求侧工具列表与模型返回的结束原因：用于判断「是否把 tools 展示给 LLM」
            tool_count=tool_count,
            tool_names=tool_names,
            finish_reason=finish_reason,
            # token 用量（成本观测）：prompt/completion/cache_hit 等，缺失时为 None
            usage=usage,
            error=error,
        )

    def tool_call(
        self,
        *,
        name: str,
        arguments: Any,
        duration_ms: int,
        ok: bool,
        result: str = "",
        error: str | None = None,
    ) -> None:
        self.tool_calls += 1
        self._write(
            "tool_call",
            tool=name,
            arguments=arguments,
            duration_ms=duration_ms,
            ok=ok,
            result=result,
            error=error,
        )

    def reply(
        self,
        *,
        status: str,
        text: str = "",
        message_id: Any = None,
        detail: Any = None,
    ) -> None:
        self.reply_attempts += 1
        self._write(
            "reply",
            status=status,
            text=text,
            message_id=str(message_id) if message_id not in (None, "") else None,
            detail=detail,
        )

    def finish(
        self,
        *,
        status: str,
        sent: bool = False,
        text: str = "",
        error: str | None = None,
    ) -> None:
        self._write(
            "finish",
            status=status,
            sent=sent,
            text=text,
            error=error,
            duration_ms=int((time.monotonic() - self.started) * 1000),
            llm_calls=self.llm_calls,
            tool_calls=self.tool_calls,
            reply_attempts=self.reply_attempts,
        )


# ── ContextVar 助手 ─────────────────────────────────────────────


def create_agent_trace(**kwargs: Any) -> AgentTrace | None:
    """按配置创建 trace；``ENABLE_AGENT_TRACE`` 关闭时返回 None。"""
    enabled, limit = _trace_settings()
    if not enabled:
        return None
    kwargs.setdefault("text_limit", limit)
    return AgentTrace(**kwargs)


def get_agent_trace() -> AgentTrace | None:
    """当前上下文的追踪记录（不在 agent 运行中时为 None）。"""
    return _CURRENT_TRACE.get()


def set_agent_trace(trace: AgentTrace | None) -> Any:
    return _CURRENT_TRACE.set(trace)


def reset_agent_trace(token: Any) -> None:
    _CURRENT_TRACE.reset(token)
