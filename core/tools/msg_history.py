"""
QQ 消息历史查询工具。

供 Agent 在对话中获取群聊/私聊的最近消息记录，用于上下文补充和对话理解。
通过 Services.bot() 获取 BotProtocol 适配器调用 call_api()，不持有全局状态。
"""

from typing import Any

from base.service_registry import Services
from core.tools.base import BaseTool
from utils.infra.errors import is_api_error
from utils.infra.logger import logger


class GetGroupMsgHistoryTool(BaseTool):
    """获取群聊最近消息记录。"""
    name = "get_group_msg_history"
    description = (
        "获取指定群聊的最近消息记录。当用户需要回顾群内近况、检查是否有人提到特定话题、"
        "或者你需要更多群聊上下文来回答问题时，使用此工具。返回的消息格式为：用户ID: 消息内容。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "group_id": {
                "type": "string",
                "description": "QQ 群号"
            },
            "count": {
                "type": "integer",
                "description": "获取的消息条数，默认 10 条，最多 40 条",
                "default": 10
            },
        },
        "required": ["group_id"],
    }
    enable_rtk = True

    async def execute(self, group_id: str, count: int = 10, **kwargs: Any) -> str:  # type: ignore[override]
        """查询指定群聊的最近消息记录。

        Args:
            group_id: QQ 群号
            count: 获取的消息条数（1-40），默认 10

        Returns:
            格式化后的消息列表文本；查询失败或协议不支持时返回错误提示
        """
        adapter = Services.bot()
        if adapter is None:
            return "错误：当前协议不支持查询群消息历史"

        count = min(max(1, count), 40)
        try:
            data = await adapter.call_api(
                "get_group_msg_history", group_id=group_id, count=count,
            )
            if is_api_error(data):
                return f"查询失败：{data}"

            messages = data.get("messages", []) if isinstance(data, dict) else []
            if not messages:
                return f"群 {group_id} 最近没有消息记录"

            lines = [f"群 {group_id} 最近 {len(messages)} 条消息："]
            for msg in messages:
                uid = msg.get("user_id", "?")
                text = msg.get("message", "")
                if isinstance(text, list):
                    parts = []
                    for seg in text:
                        if seg.get("type") == "text":
                            parts.append(seg.get("data", {}).get("text", ""))
                    text = " ".join(parts) if parts else "[非文本消息]"
                lines.append(f"- {uid}: {text}")
            return "\n".join(lines)
        except Exception as e:
            logger.error(f"get_group_msg_history 失败: {e}")
            return f"查询群消息历史失败：{str(e)[:80]}"


class GetFriendMsgHistoryTool(BaseTool):
    """获取好友私聊最近消息记录。"""
    name = "get_friend_msg_history"
    description = (
        "获取与指定好友的最近私聊记录。当用户需要回顾与某人的对话、或者你需要更多"
        "私聊上下文来回答问题时，使用此工具。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "user_id": {
                "type": "string",
                "description": "好友 QQ 号"
            },
            "count": {
                "type": "integer",
                "description": "获取的消息条数，默认 10 条，最多 40 条",
                "default": 10
            },
        },
        "required": ["user_id"],
    }
    enable_rtk = True

    async def execute(self, user_id: str, count: int = 10, **kwargs: Any) -> str:  # type: ignore[override]
        """查询与指定好友的最近私聊记录。

        Args:
            user_id: 好友 QQ 号
            count: 获取的消息条数（1-40），默认 10

        Returns:
            格式化后的消息列表文本；查询失败或协议不支持时返回错误提示
        """
        adapter = Services.bot()
        if adapter is None:
            return "错误：当前协议不支持查询私聊消息历史"

        count = min(max(1, count), 40)
        try:
            data = await adapter.call_api(
                "get_friend_msg_history", user_id=user_id, count=count,
            )
            if is_api_error(data):
                return f"查询失败：{data}"

            messages = data.get("messages", []) if isinstance(data, dict) else []
            if not messages:
                return f"与 {user_id} 最近没有消息记录"

            lines = [f"与 {user_id} 最近 {len(messages)} 条消息："]
            for msg in messages:
                text = msg.get("message", "")
                if isinstance(text, list):
                    parts = []
                    for seg in text:
                        if seg.get("type") == "text":
                            parts.append((seg.get("data") or {}).get("text", ""))
                    text = " ".join(parts) if parts else "[非文本消息]"
                lines.append(f"- {text}")
            return "\n".join(lines)
        except Exception as e:
            logger.error(f"get_friend_msg_history 失败: {e}")
            return f"查询私聊消息历史失败：{str(e)[:80]}"
