# core/agent_budget.py
"""会话级 token 预算（P2 成本预算，默认关闭）。

`OpenAIService._record_usage()` 在每次 LLM 调用后调用 `record_token_usage()`；
runner 在 agent 执行期间用 `set_token_budget()` 绑定一个计数器上下文，
执行结束后把累计 token 数写回会话（按自然日重置）。
"""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass


@dataclass
class SessionTokenBudget:
    """单次 agent 执行期间的 token 累计器。"""

    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def total(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    def add(self, prompt_tokens: int, completion_tokens: int) -> None:
        self.prompt_tokens += max(0, int(prompt_tokens or 0))
        self.completion_tokens += max(0, int(completion_tokens or 0))


_BUDGET: ContextVar[SessionTokenBudget | None] = ContextVar(
    "jstart_agent_token_budget", default=None
)


def get_token_budget() -> SessionTokenBudget | None:
    """返回当前上下文绑定的计数器（未绑定则为 None）。"""
    return _BUDGET.get()


def set_token_budget(budget: SessionTokenBudget | None) -> object:
    """绑定计数器，返回 token 供 `reset_token_budget()` 恢复。"""
    return _BUDGET.set(budget)


def reset_token_budget(token: object) -> None:
    _BUDGET.reset(token)


def record_token_usage(prompt_tokens: int, completion_tokens: int) -> None:
    """记录一次 LLM 调用的 token 用量；无绑定上下文时静默忽略。"""
    budget = _BUDGET.get()
    if budget is not None:
        budget.add(prompt_tokens, completion_tokens)
