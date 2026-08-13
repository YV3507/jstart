"""
Agent 循环内 Effort 调整工具。

AI 在 Agent 循环中可调用此工具自主调整下一轮的资源预算（effort 级别）。
此工具不实际执行任何操作，实际逻辑由 agent_service._run_loop() 拦截处理。
"""

from core.tools.base import BaseTool


class AdjustEffortTool(BaseTool):
    """Agent 循环内调整下一轮的资源预算。"""

    name = "_adjust_effort"
    description = (
        "调整下一轮思考的资源预算。当你发现当前任务比最初判断的 "
        "更简单（需要降低预算节省资源）或更复杂（需要升高预算获取更多推理能力）时调用此工具。"
        "注意：调整后需等待数轮后才能再次调整，请仅在确实需要时使用。"
    )

    # 低 temperature 无需 RTK
    enable_rtk = False

    parameters = {
        "type": "object",
        "properties": {
            "level": {
                "type": "string",
                "enum": ["low", "medium", "high"],
                "description": "目标 effort 级别：low=简单任务省资源, medium=中等, high=复杂任务"
            },
            "reason": {
                "type": "string",
                "description": "调整原因（供日志分析使用）"
            }
        },
        "required": ["level"]
    }
    requires_conversation_id = False

    async def execute(self, **kwargs) -> str:
        """执行 effort 调整（占位实现）。

        此工具不实际执行任何操作：调用由 agent_service._run_loop()
        拦截后解析参数并应用资源预算调整。

        Args:
            **kwargs: 包含 level（目标级别）与 reason（调整原因）

        Returns:
            形如 "effort_adjust:{level}:{reason}" 的标记字符串
        """
        # 此工具不实际执行任何操作
        # 实际逻辑在 agent_loop 中拦截处理
        level = kwargs.get("level", "low")
        reason = kwargs.get("reason", "")
        return f"effort_adjust:{level}:{reason}"
