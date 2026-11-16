# core/agent_gate.py
"""P2 决策闸门（cheap gate）：规则 + 发言预算。

职责：只回答「这条消息是否值得进入 agent 决策」，
不回答「是否发言」（后者由 agent 的 ``send_reply`` 决定）。

设计（docs/TODO.md 1.3）：
  - 规则优先：自己消息过滤、@ 机器人、回复机器人、关键词命中 → 直接进入；
  - 会话延续：最近在本会话发过言（窗口内）且满足最小间隔/预算 → 进入；
  - 无信号 → 跳过（成本可控：群流量峰值不触发全量 agent）；
  - 发言预算：窗口内最大发言数 + 最小间隔。

本模块不依赖 pipeline/adapters，纯逻辑便于单测；默认由
``ENABLE_AGENT_GATE`` 控制是否实际启用（P2 灰度）。
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass

from utils.infra.logger import logger


@dataclass(frozen=True)
class GateDecision:
    """闸门判定结果。``reason`` 用于观测/日志。"""

    engage: bool
    reason: str


class AgentGate:
    """按会话维护发言预算与最小间隔的 cheap gate。"""

    def __init__(
        self,
        *,
        min_interval_seconds: float = 3.0,
        max_replies_per_window: int = 5,
        window_seconds: float = 60.0,
        now=time.time,
    ) -> None:
        self.min_interval_seconds = max(0.0, float(min_interval_seconds))
        self.max_replies_per_window = max(1, int(max_replies_per_window))
        self.window_seconds = max(1.0, float(window_seconds))
        self._now = now
        self._last_reply_at: dict[str, float] = {}
        self._reply_times: dict[str, deque[float]] = {}

    # ── 预算 ────────────────────────────────────────────────────
    def _prune(self, conversation_id: str, now: float) -> None:
        times = self._reply_times.get(conversation_id)
        if not times:
            return
        cutoff = now - self.window_seconds
        while times and times[0] < cutoff:
            times.popleft()

    def note_reply(self, conversation_id: str) -> None:
        """记录一次实际发言（由 reply 成功后调用）。"""
        now = self._now()
        self._last_reply_at[conversation_id] = now
        times = self._reply_times.setdefault(conversation_id, deque())
        times.append(now)
        self._prune(conversation_id, now)

    def budget_remaining(self, conversation_id: str) -> int:
        now = self._now()
        self._prune(conversation_id, now)
        used = len(self._reply_times.get(conversation_id, ()))
        return max(0, self.max_replies_per_window - used)

    # ── 判定 ────────────────────────────────────────────────────
    def evaluate(
        self,
        conversation_id: str,
        *,
        is_self: bool = False,
        at_self: bool = False,
        reply_to_bot: bool = False,
        keyword_hit: bool = False,
        is_group: bool = True,
    ) -> GateDecision:
        if is_self:
            return GateDecision(False, "self_message")
        if at_self:
            return GateDecision(True, "at_self")
        if reply_to_bot:
            return GateDecision(True, "reply_to_bot")
        if keyword_hit:
            return GateDecision(True, "keyword")

        now = self._now()
        last = self._last_reply_at.get(conversation_id, 0.0)
        if not last:
            return GateDecision(False, "no_signal")
        if now - last > self.window_seconds:
            return GateDecision(False, "no_signal")
        if now - last < self.min_interval_seconds:
            return GateDecision(False, "min_interval")
        if self.budget_remaining(conversation_id) <= 0:
            return GateDecision(False, "budget")
        return GateDecision(True, "continuity")

    def prune(self, conversation_id: str) -> None:
        self._prune(conversation_id, self._now())


def build_gate_from_config(cfg) -> AgentGate:
    """从 HandlerConfig（或任意含同名属性的对象）构建闸门；异常回退默认值。"""
    def _get(name: str, default):
        try:
            return getattr(cfg, name, default)
        except Exception:
            return default

    gate = AgentGate(
        min_interval_seconds=_get("agent_gate_min_interval_seconds", 3.0),
        max_replies_per_window=_get("agent_gate_max_replies_per_window", 5),
        window_seconds=_get("agent_gate_window_seconds", 60.0),
    )
    logger.debug(
        f"AgentGate 初始化：min_interval={gate.min_interval_seconds}s "
        f"budget={gate.max_replies_per_window}/{gate.window_seconds}s"
    )
    return gate


# ── 进程级单例（按配置懒构建，供 main 链路使用） ──────────────────
_GATE: AgentGate | None = None


def get_agent_gate(cfg=None) -> AgentGate:
    """获取进程级闸门单例；首次调用时按 cfg 构建（cfg 缺省回退默认值）。"""
    global _GATE
    if _GATE is None:
        _GATE = build_gate_from_config(cfg) if cfg is not None else AgentGate()
    return _GATE


def reset_agent_gate() -> None:
    """重置单例（测试用）。"""
    global _GATE
    _GATE = None
