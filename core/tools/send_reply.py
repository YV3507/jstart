# core/tools/send_reply.py
"""Agent 工具：send_reply —— agent-only 模式下的唯一发言入口。

设计（docs/TODO.md 一节 P0）：
  - 只有调用本工具才会真正向用户发送消息；Agent 的最终 content 不会被自动发送，
    因此「沉默」是合法结果。
  - 延迟、审核、发送都在 ``core/reply_sink.py`` 中实现，工具只负责参数校验与
    把三态结果序列化返回给模型。
"""

from __future__ import annotations

import json

from base.tool_base import BaseTool
from core.reply_sink import get_reply_sink


class SendReplyTool(BaseTool):
    """向当前会话发送一条消息（唯一发言入口）。"""

    name = "send_reply"
    description = (
        "向当前会话发送一条消息。这是唯一真正向用户发言的途径："
        "不调用本工具则用户什么都收不到，沉默是合法的选择。"
        "参数：text（必填，要发送的正文）、quote_msg_id（可选，引用某条消息）。"
        "注意：拟人延迟是配置强制的物理规则，不由工具调用方选择。"
        "返回 JSON 三态：status=sent（已发送，含 message_id/delayed_ms）/ "
        "status=audit_blocked（被安全审核拦截，可能已发送替代文案 fallback_sent）/ "
        "status=send_failed（发送失败，retryable 表示能否重试）。"
        "一次对话轮次最多成功发送一条消息。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "text": {
                "type": "string",
                "description": "要发送给用户的正文内容",
            },
            "quote_msg_id": {
                "type": "string",
                "description": "可选：要引用的消息 ID",
            },
        },
        "required": ["text"],
    }
    enable_rtk = False
    timeout_seconds = 30.0

    async def execute(
        self,
        text: str = "",
        quote_msg_id: str | None = None,
    ) -> str:
        sink = get_reply_sink()
        if sink is None:
            return json.dumps(
                {
                    "ok": False,
                    "status": "send_failed",
                    "retryable": False,
                    "error": "not_in_agent_session：当前不在 agent-only 会话上下文中，无法发言",
                },
                ensure_ascii=False,
            )
        result = await sink.send(text, quote_msg_id=quote_msg_id or None)
        return json.dumps(result, ensure_ascii=False)
