# base/tool_base.py
"""
Agent 工具框架（BaseTool + ToolRegistry）。

提供 Agent 工具的标准接口定义和注册机制。**本模块不是工具本身**：
工具框架层位于 base/（与 config_view_base 等同级），
具体工具实现位于 core/tools/（每文件对应一个 agent 可调用工具）。

每个工具继承 BaseTool 并实现 execute() 方法，
通过 ToolRegistry 注册后供 Agent 服务调用。

设计原则：
  - 单一职责：每个工具只做一件事（搜素/查询/抓取等）
  - 可组合：Agent 根据问题复杂度动态选择工具组合
  - RTK 内置：所有工具默认启用实时冗余裁剪（RTK，见 utils/text/rtk_filter.py）
  - OpenAI 兼容：to_openai_function() 输出与 OpenAI 函数调用格式一致

使用方式：
    class MyTool(BaseTool):
        name = "my_tool"
        description = "我的自定义工具"
        parameters = {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "查询关键词"}
            }
        }

        async def execute(self, query: str) -> str:
            return f"查询结果: {query}"

    registry = ToolRegistry()
    registry.register(MyTool())

关联文档：
  - Agent 服务：core/services/agent.py
  - 工具实现：core/tools/ 下各文件
  - RTK 过滤：utils/text/rtk_filter.py
"""

from abc import ABC, abstractmethod
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from utils.text.rtk_filter import rtk_filter

# 工具执行期间的图片收集通道。
# 工具结果本身只能是文本；当主模型开启视觉识别时，工具可通过
# emit_tool_image() 附带原图，由 Agent 循环以多模态 user 消息注入 LLM。
_TOOL_IMAGE_SINK: ContextVar[list[bytes] | None] = ContextVar(
    "tool_image_sink", default=None
)


def emit_tool_image(image_data: bytes) -> None:
    """在工具执行过程中附带一张图片给 Agent（仅在视觉识别开启时使用）。

    图片会被 Agent 循环收集并以 ``image_url`` 形式注入后续 LLM 请求；
    不在收集上下文（如直接调用工具、单元测试）中调用时静默忽略。

    Args:
        image_data: 图片二进制数据
    """
    if not image_data:
        return
    sink = _TOOL_IMAGE_SINK.get()
    if sink is not None:
        sink.append(image_data)


@contextmanager
def collect_tool_images() -> Iterator[list[bytes]]:
    """收集工具执行期间通过 emit_tool_image() 发出的图片。

    Yields:
        收集列表（工具执行结束后由调用方读取）
    """
    sink: list[bytes] = []
    token = _TOOL_IMAGE_SINK.set(sink)
    try:
        yield sink
    finally:
        _TOOL_IMAGE_SINK.reset(token)


class BaseTool(ABC):
    """Agent 工具基类。

    所有 Agent 工具必须继承此类并实现 execute() 方法。
    每个工具封装一个独立的能力（如联网搜索、记忆检索、Wiki 查询等）。

    Attributes:
        name: 工具名称，用于 Agent 识别和工具注册
        description: 工具功能描述，Agent 根据此描述决定是否使用该工具
        parameters: OpenAI 风格的 JSON Schema 参数定义
        requires_conversation_id: 是否需要会话 ID 参数（如记忆检索类工具）
        enable_rtk: 是否启用实时冗余裁剪（默认开启）
    """
    name: str
    description: str
    parameters: dict[str, Any]
    requires_conversation_id: bool = False
    enable_rtk: bool = True
    # 单个工具的执行超时（秒）；None 时使用 agent_tool_timeout。
    # 含拟人延迟/审核/发送的工具需单独放宽，避免被默认 30s 误杀。
    timeout_seconds: float | None = None

    @abstractmethod
    async def execute(self, **kwargs) -> str:
        """执行工具逻辑，返回文本结果。

        子类需实现此方法，处理传入的参数并返回结果文本。
        返回的文本会被 Agent 作为工具调用结果继续处理。

        Args:
            **kwargs: 根据 parameters 定义传入的关键字参数

        Returns:
            工具执行结果的文本描述
        """

    def output_filter(self, result: str) -> tuple[str, int]:
        """对工具输出进行实时冗余裁剪（RTK）。

        子类可覆盖此方法实现自定义过滤逻辑。
        默认使用通用 RTK 过滤器去除不必要的冗余内容。

        Args:
            result: 原始工具输出文本

        Returns:
            (过滤后的文本, 节省的字符数)
            如果未启用 RTK 或结果为空，直接返回原结果。
        """
        if not self.enable_rtk or not result:
            return result, 0
        return rtk_filter(result)

    def to_openai_function(self) -> dict[str, Any]:
        """将工具定义转换为 OpenAI 函数调用格式。

        用于兼容 OpenAI API 的函数调用（function calling）接口。
        Agent 服务通过此格式将工具列表传给 LLM。

        Returns:
            OpenAI 函数定义字典，包含 type、function.name、
            function.description、function.parameters 字段
        """
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            }
        }


class ToolRegistry:
    """Agent 工具注册表。

    管理所有可用工具的注册、查询和格式转换。
    Agent 服务在初始化时创建全局注册表并注册所有内置工具。

    使用方式：
        registry = ToolRegistry()
        registry.register(WebSearchTool())
        registry.register(SearchMemoryTool())
        functions = registry.to_openai_functions()  # 获取 OpenAI 格式列表
    """

    def __init__(self):
        """初始化空的工具注册表。"""
        self._tools: dict[str, BaseTool] = {}

    def register(self, tool: BaseTool):
        """注册一个工具实例。

        Args:
            tool: 待注册的工具实例，其 name 属性作为注册 key
        """
        self._tools[tool.name] = tool

    def get(self, name: str) -> BaseTool | None:
        """根据名称获取已注册的工具。

        Args:
            name: 工具名称

        Returns:
            工具实例，未找到时返回 None
        """
        return self._tools.get(name)

    def list_tools(self) -> list[BaseTool]:
        """返回所有已注册的工具列表。"""
        return list(self._tools.values())

    def to_openai_functions(self) -> list[dict[str, Any]]:
        """将所有已注册工具转换为 OpenAI 函数定义格式列表。

        供 Agent 服务在调用 LLM 时传入 tools 参数。

        Returns:
            OpenAI 函数定义字典列表
        """
        return [tool.to_openai_function() for tool in self._tools.values()]
