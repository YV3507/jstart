# core/tools/system_time.py
import time
from typing import Dict, Any
from core.tools.base import BaseTool
from utils.infra.logger import logger


class SystemTimeTool(BaseTool):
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
