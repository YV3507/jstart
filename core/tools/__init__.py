# core/tools/__init__.py
"""
Agent 工具包。

公开的工具有：
  - SearchMemoryTool : 长期记忆检索
  - WebSearchTool    : 联网搜索（阿里云 IQS）
  - OniWikiTool      : 《缺氧》Wiki 查询
  - OniRagSearchTool : 《缺氧》本地 RAG 知识库搜索
  - FetchUrlTool     : URL 原始 HTML 获取
  - SystemTimeTool   : 服务器系统时间查询

使用 ToolRegistry 统一管理和注册。
"""

from .base import BaseTool, ToolRegistry
from .fetch_url import FetchUrlTool
from .msg_history import GetFriendMsgHistoryTool, GetGroupMsgHistoryTool
from .oni_rag import OniRagSearchTool
from .oni_wiki import OniWikiTool
from .search_memory import SearchMemoryTool
from .skill_execution import SkillExecutionTool, skill_execution_tool
from .system_time import SystemTimeTool
from .web_search import WebSearchTool

__all__ = [
    "BaseTool",
    "FetchUrlTool",
    "GetFriendMsgHistoryTool",
    "GetGroupMsgHistoryTool",
    "OniRagSearchTool",
    "OniWikiTool",
    "SearchMemoryTool",
    "SkillExecutionTool",
    "SystemTimeTool",
    "ToolRegistry",
    "WebSearchTool",
    "skill_execution_tool",
]
