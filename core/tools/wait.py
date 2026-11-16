# core/tools/wait.py
"""Agent 工具：wait —— 「暂不发言、继续听」。

设计（docs/TODO.md 1.2）：
  - 只做一件事：等待指定秒数后返回，不产生任何用户可见动作；
  - 单次等待上限由配置 ``AGENT_WAIT_MAX_SECONDS`` 强制，模型无法超过；
  - 无入站消息时到点即返回，Agent 循环继续下一步。
"""

from __future__ import annotations

import asyncio
import json

from base.tool_base import BaseTool

DEFAULT_WAIT_MAX_SECONDS = 30.0


def _max_wait_seconds() -> float:
    """读取单次等待上限（配置不可用时回退默认值）。"""
    try:
        from core.config_view import HandlerConfig

        cfg = HandlerConfig.from_global()
        value = float(getattr(cfg, "agent_wait_max_seconds", DEFAULT_WAIT_MAX_SECONDS))
    except Exception:
        return DEFAULT_WAIT_MAX_SECONDS
    return value if value > 0 else DEFAULT_WAIT_MAX_SECONDS


class WaitTool(BaseTool):
    """让 Agent 暂停指定秒数（不发言、不产生用户可见动作）。"""

    name = "wait"
    description = (
        "暂不发言、继续听：等待指定秒数后返回。用于给其他人留出继续说话的机会，"
        "期间不会向用户发送任何消息。等待时长会被配置上限截断。"
        "参数：seconds（必填，期望等待的秒数，建议 1~30）。"
        "返回 JSON：{ok, status: waited, waited_ms}。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "seconds": {
                "type": "number",
                "description": "期望等待的秒数（会被配置上限截断）",
            },
        },
        "required": ["seconds"],
    }
    enable_rtk = False

    async def execute(self, seconds: float = 5.0) -> str:
        try:
            wanted = float(seconds)
        except (TypeError, ValueError):
            return json.dumps(
                {
                    "ok": False,
                    "status": "bad_argument",
                    "error": f"seconds 不是有效数字：{seconds!r}",
                },
                ensure_ascii=False,
            )
        limit = _max_wait_seconds()
        waited = max(0.0, min(wanted, limit))
        if waited > 0:
            await asyncio.sleep(waited)
        return json.dumps(
            {
                "ok": True,
                "status": "waited",
                "waited_ms": int(waited * 1000),
            },
            ensure_ascii=False,
        )
