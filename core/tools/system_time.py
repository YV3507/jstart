# core/tools/system_time.py
"""
系统时间查询工具 — SystemTimeTool。

职责：
  提供当前服务器系统时间的查询能力。
  Agent 在用户询问时间、日期、星期几等问题时调用此工具。

设计：
  - 零依赖：仅使用 Python 标准库 time 模块
  - 返回格式化的本地时间和 Unix 时间戳两种表示
"""

import time
from typing import Dict, Any
from core.tools.base import BaseTool
from utils.infra.logger import logger


class SystemTimeTool(BaseTool):
    """系统时间查询工具。

    获取当前服务器的系统时间，返回精确到秒的日期和 Unix 时间戳。
    当用户询问当前时间、日期、星期几等问题时由 Agent 调用。
    """

    name = "get_system_time"
    description = "获取当前服务器的系统时间，返回精确到秒的日期和时间。当用户询问当前时间、日期、星期几等问题时调用此工具。"
    parameters = {
        "type": "object",
        "properties": {},
        "required": []
    }

    async def execute(self, **kwargs) -> str:
        """
        获取当前服务器的系统时间。

        Returns:
            str: 格式化的时间戳字符串，内容为 <timestamp>yyyy-MM-dd HH:mm:ss</timestamp>
                 其中 HH:mm:ss 为服务器本地时间。
        """
        try:
            local_time = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
            ts = int(time.time())
            result = (
                f"当前服务器时间：{local_time}\n"
                f"Unix 时间戳：{ts}"
            )
            return result
        except Exception as e:
            logger.error(f"get_system_time 工具执行失败: {e}")
            return "获取系统时间失败，请稍后再试。"
