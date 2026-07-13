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

from .base import ToolRegistry, BaseTool
from .search_memory import SearchMemoryTool
from .web_search import WebSearchTool
from .oni_wiki import OniWikiTool
from .oni_rag import OniRagSearchTool
from .fetch_url import FetchUrlTool
from .system_time import SystemTimeTool
from .msg_history import GetGroupMsgHistoryTool, GetFriendMsgHistoryTool

__all__ = [
    "ToolRegistry", "BaseTool",
    "SearchMemoryTool", "WebSearchTool",
    "OniWikiTool", "OniRagSearchTool", "FetchUrlTool", "SystemTimeTool",
    "GetGroupMsgHistoryTool", "GetFriendMsgHistoryTool",
]