# core/reply_sink.py
"""Agent-only 回复通道：进程内「回复上下文」+ 审核 + 拟人延迟 + 发送。

背景（docs/TODO.md 一节）：完全转向 agent 后，回复本身成为工具，
最终 content 不再自动发送。本模块在 Agent 运行期间通过 ContextVar
暴露当前会话的回复上下文，供 ``core/tools/send_reply.py`` 使用。

职责：
  1. 审核：发送前调用输出审核；区分两类失败——
     - ``blocked``（内容真实不过审）：返回 ``audit_blocked``，按配置发送替代文案；
     - ``transport_error``（网络/超时/限流等 API 故障）：默认 fail-closed（不发送），
       连续 N 次后熔断回 fail-open 并告警（N 默认 3，可配置）。
  2. 拟人延迟：仅延迟回复动作（见 ``utils/text/human_pacing.py``）。
  3. 发送：通过当前适配器发送一条消息，返回三态结果供模型与会话层判断。

约束：
  - 一次会话轮次内最多成功发送一条（``send_reply`` 一次调用只发一条）。
  - 替代文案在「本轮第一次被拦截」时发送一次；第二次被拦截只返回状态。
"""

from __future__ import annotations

import asyncio
import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from base.message import OutgoingMessage
from core.agent_trace import get_agent_trace
from utils.infra.logger import logger
from utils.text.human_pacing import (
    DEFAULT_CHARS_PER_SEC,
    DEFAULT_JITTER,
    DEFAULT_MAX_DELAY,
    DEFAULT_MIN_DELAY,
    compute_delay,
)

_SINK: ContextVar["ReplySink | None"] = ContextVar("agent_reply_sink", default=None)


def get_reply_sink() -> "ReplySink | None":
    """返回当前上下文的回复通道（不在 agent-only 会话中时为 None）。"""
    return _SINK.get()


def set_reply_sink(sink: "ReplySink") -> Any:
    """绑定当前上下文的回复通道，返回用于 reset 的 token。"""
    return _SINK.set(sink)


def reset_reply_sink(token: Any) -> None:
    """恢复绑定前的回复通道。"""
    _SINK.reset(token)


def _trace_reply(
    status: str,
    text: str,
    *,
    message_id: Any = None,
    detail: Any = None,
) -> None:
    """把发送三态写入当前 agent 追踪（无 trace 时零开销）。"""
    trace = get_agent_trace()
    if trace is not None:
        trace.reply(status=status, text=text, message_id=message_id, detail=detail)


@dataclass
class ReplySink:
    """一次会话轮次内的回复上下文（由 runner 构造）。"""

    adapter: Any
    target: str
    is_group: bool
    reply_to: str | int | None = None
    cfg: Any = None
    nickname: str = ""
    audit_service: Any = None
    enable_audit: bool = False
    output_audit_fail_message: str = ""

    # 运行态
    sent: bool = False
    last_text: str = ""
    _blocked_count: int = 0
    _transport_failures: int = 0
    _fail_open: bool = False
    _sent_ids: list[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    _passive_counts: dict[str, int] = field(default_factory=dict)

    # ── 配置读取 ────────────────────────────────────────────────
    def _cfg_bool(self, name: str, default: bool) -> bool:
        return bool(getattr(self.cfg, name, default))

    def _cfg_int(self, name: str, default: int) -> int:
        try:
            return int(getattr(self.cfg, name, default))
        except (TypeError, ValueError):
            return default

    def _cfg_float(self, name: str, default: float) -> float:
        try:
            return float(getattr(self.cfg, name, default))
        except (TypeError, ValueError):
            return default

    @property
    def pacing_enabled(self) -> bool:
        return self._cfg_bool("human_pacing_enabled", True)

    @property
    def fail_open_threshold(self) -> int:
        value = self._cfg_float("audit_fail_open_threshold", 3.0)
        return max(1, int(value))

    # ── 审核 ────────────────────────────────────────────────────
    async def _audit(self, text: str) -> tuple[str, str]:
        """返回 (verdict, reason)，verdict ∈ {pass, blocked, transport_error}。"""
        if not self.enable_audit or self.audit_service is None:
            return "pass", ""
        if self._fail_open:
            return "pass", "fail_open"
        try:
            passed, reason, _detail = await self.audit_service.audit_text(text, "output")
        except Exception as exc:
            self._transport_failures += 1
            threshold = self.fail_open_threshold
            if self._transport_failures >= threshold:
                self._fail_open = True
                logger.warning(
                    f"输出审核连续失败 {self._transport_failures} 次（阈值 {threshold}），"
                    f"熔断回 fail-open：{exc}"
                )
                return "pass", "fail_open"
            logger.warning(
                f"输出审核异常（{self._transport_failures}/{threshold}），"
                f"按 fail-closed 不发送：{exc}"
            )
            return "transport_error", str(exc)
        self._transport_failures = 0
        if passed:
            return "pass", str(reason or "")
        logger.warning(f"输出审核拦截：{reason}")
        return "blocked", str(reason or "")

    # ── 发送 ────────────────────────────────────────────────────
    async def _deliver(self, text: str, *, quote_msg_id: str | int | None = None) -> Any:
        message = OutgoingMessage.text(text)
        reply_to = quote_msg_id if quote_msg_id not in (None, "") else self.reply_to
        return await self.adapter.send_message(
            self.target,
            message,
            is_group=self.is_group,
            reply_to=reply_to,
        )

    def _send_result_id(self, result: Any) -> str | None:
        if result is None or result is False or result == "":
            return None
        return str(result)

    async def send(
        self,
        text: str,
        *,
        quote_msg_id: str | int | None = None,
    ) -> dict[str, Any]:
        """发送一条回复，返回三态结果（JSON 可序列化）。

        拟人延迟是配置强制的物理规则：只要 ``human_pacing_enabled`` 打开，
        发送动作必然按字符数延迟；不存在由调用方（模型）选择跳过的参数。
        """
        content = (text or "").strip()
        if not content:
            _trace_reply("empty", text)
            return {
                "ok": False,
                "status": "send_failed",
                "retryable": False,
                "error": "empty text",
            }
        if self.sent:
            _trace_reply("already_sent", content)
            return {
                "ok": False,
                "status": "send_failed",
                "retryable": False,
                "error": "already_sent：本轮已发言一次，不能重复发送",
            }
        if self.adapter is None:
            _trace_reply("send_failed", content, detail="no_adapter")
            return {
                "ok": False,
                "status": "send_failed",
                "retryable": False,
                "error": "no_adapter：当前会话没有可用的协议适配器",
            }

        # 官方被动回复配额：同一 msg_id 在窗口内最多 N 次
        reply_key = str(
            quote_msg_id if quote_msg_id not in (None, "") else (self.reply_to or "")
        )
        quota = None
        if reply_key:
            window = max(1, self._cfg_int("agent_passive_reply_window_seconds", 300))
            max_per = max(1, self._cfg_int("agent_passive_reply_max_per_message", 5))
            used = self._passive_counts.get(reply_key, 0)
            remaining = max(0, max_per - used)
            expires_in = max(0, int(window - (time.time() - self.created_at)))
            if expires_in <= 0:
                # 被动回复窗口已过（例如 msg_id 已超过平台有效期），配额视为耗尽。
                remaining = 0
            quota = {
                "remaining": remaining,
                "window_seconds": window,
                "expires_in": expires_in,
            }
            if remaining <= 0:
                _trace_reply(
                    "send_failed", content, detail="passive_reply_quota_exhausted"
                )
                return {
                    "ok": False,
                    "status": "send_failed",
                    "retryable": False,
                    "error": "passive_reply_quota_exhausted",
                    "quota": quota,
                    "hint": "同一消息的被动回复次数已达上限，可等待新消息或保持沉默",
                }

        started = time.monotonic()
        verdict, reason = await self._audit(content)

        if verdict == "blocked":
            self._blocked_count += 1
            fallback = (self.output_audit_fail_message or "").strip()
            fallback_sent = False
            if fallback and self._blocked_count == 1:
                try:
                    await self._deliver(fallback, quote_msg_id=quote_msg_id)
                    fallback_sent = True
                except Exception as exc:
                    logger.warning(f"审核替代文案发送失败：{exc}")
            _trace_reply(
                "audit_blocked",
                content,
                detail={"reason": reason, "fallback_sent": fallback_sent},
            )
            return {
                "ok": False,
                "status": "audit_blocked",
                "fallback_sent": fallback_sent,
                "fallback_text": fallback or None,
                "reason": reason,
                "retryable": self._blocked_count < 2,
            }

        if verdict == "transport_error":
            _trace_reply(
                "send_failed", content, detail=f"audit_unavailable: {reason}"
            )
            return {
                "ok": False,
                "status": "send_failed",
                "retryable": False,
                "error": f"audit_unavailable: {reason}",
                "hint": "审核服务暂不可用，按安全优先未发送；可稍后重试或保持沉默",
            }

        delay = 0.0
        if self.pacing_enabled:
            delay = compute_delay(
                content,
                chars_per_sec=self._cfg_float("human_pacing_chars_per_sec", DEFAULT_CHARS_PER_SEC),
                min_delay=self._cfg_float("human_pacing_min_delay", DEFAULT_MIN_DELAY),
                max_delay=self._cfg_float("human_pacing_max_delay", DEFAULT_MAX_DELAY),
                jitter=self._cfg_float("human_pacing_jitter", DEFAULT_JITTER),
            )
            if delay > 0 and self._cfg_bool("typing_indicator_enabled", False):
                send_typing = getattr(self.adapter, "send_typing", None)
                if callable(send_typing):
                    try:
                        await send_typing(
                            self.target, seconds=max(1, round(delay))
                        )
                    except Exception as exc:  # 指示是尽力而为，不影响发送
                        logger.debug(f"输入中指示发送失败（忽略）：{exc}")
            if delay > 0:
                await asyncio.sleep(delay)

        try:
            result = await self._deliver(content, quote_msg_id=quote_msg_id)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error(f"send_reply 发送失败：{exc}")
            _trace_reply(
                "send_failed", content, detail=f"{type(exc).__name__}: {exc}"
            )
            return {
                "ok": False,
                "status": "send_failed",
                "retryable": True,
                "error": str(exc),
                "delayed_ms": int((time.monotonic() - started) * 1000),
            }

        message_id = self._send_result_id(result)
        if message_id is None:
            _trace_reply("send_failed", content, detail="adapter_returned_no_message_id")
            return {
                "ok": False,
                "status": "send_failed",
                "retryable": False,
                "error": "adapter_returned_no_message_id",
                "delayed_ms": int((time.monotonic() - started) * 1000),
            }

        self.sent = True
        self.last_text = content
        _trace_reply("sent", content, message_id=message_id)
        self._sent_ids.append(message_id)
        if reply_key:
            self._passive_counts[reply_key] = self._passive_counts.get(reply_key, 0) + 1
            if quota is not None:
                quota = {
                    **quota,
                    "remaining": max(0, quota["remaining"] - 1),
                }
        logger.success(f"Agent 发言 {self.target}（{len(content)} 字，延迟 {delay:.2f}s）")
        result_payload: dict[str, Any] = {
            "ok": True,
            "status": "sent",
            "message_id": message_id,
            "delayed_ms": int(delay * 1000),
        }
        if quota is not None:
            result_payload["quota"] = quota
        return result_payload
