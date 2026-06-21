# core/tools/base.py
from typing import Dict, Any, List, Optional, Tuple
from abc import ABC, abstractmethod

from core.tools.rtk_filter import rtk_filter, estimate_tokens_saved


class BaseTool(ABC):
    """工具基类，每个工具需定义名称、描述和参数定义"""
    name: str
    description: str
    parameters: Dict[str, Any]
    requires_conversation_id: bool = False
    enable_rtk: bool = True

    @abstractmethod
    async def execute(self, **kwargs) -> str:
        """执行工具，返回文本结果"""
        pass

    def output_filter(self, result: str) -> Tuple[str, int]:
        """
        对工具输出进行实时冗余裁剪（RTK）。

        子类可覆盖此方法实现自定义过滤逻辑。

        Args:
            result: 原始工具输出

        Returns:
            (过滤后的文本, 节省的字符数)
        """
        if not self.enable_rtk or not result:
            return result, 0
        return rtk_filter(result)

    def to_openai_function(self) -> Dict[str, Any]:
        """转换为 OpenAI 函数定义格式"""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            }
        }

class ToolRegistry:
    """工具注册表，管理所有可用工具"""
    def __init__(self):
        self._tools: Dict[str, BaseTool] = {}

    def register(self, tool: BaseTool):
        self._tools[tool.name] = tool

    def get(self, name: str) -> Optional[BaseTool]:
        return self._tools.get(name)

    def list_tools(self) -> List[BaseTool]:
        return list(self._tools.values())

    def to_openai_functions(self) -> List[Dict[str, Any]]:
        return [tool.to_openai_function() for tool in self._tools.values()]