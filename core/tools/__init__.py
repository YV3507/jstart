# core/tools/__init__.py
"""
Agent 工具包 — 每个文件严格对应一个 agent 可调用工具。

当前注册的工具（实例见 core/services/agent.py 的 _tool_registry）：
  - SearchMemoryTool         : 长期记忆检索（需 conversation_id）
  - WebSearchTool            : 联网搜索（阿里云 IQS / DuckDuckGo / Brave / Tavily）
  - OniWikiTool              : 《缺氧》Wiki 查询（明文 Markdown 数据库）
  - OniRagSearchTool         : 《缺氧》本地 RAG 知识库搜索
  - FetchUrlTool             : URL 内容获取与可读文本提取
  - SystemTimeTool           : 服务器系统时间查询
  - GetGroupMsgHistoryTool   : 群聊历史消息查询
  - GetFriendMsgHistoryTool  : 好友历史消息查询
  - SkillExecutionTool       : Skill 执行（沙箱隔离）
  - AdjustEffortTool         : Agent 循环内动态调整 effort（非独立注册，_run_loop 注入）

工具框架（BaseTool / ToolRegistry）位于 base/tool_base.py；
RTK 过滤见 utils/text/rtk_filter.py。
"""

from .adjust_effort import AdjustEffortTool
from .fetch_url import FetchUrlTool
from .get_friend_msg_history import GetFriendMsgHistoryTool
from .get_group_msg_history import GetGroupMsgHistoryTool
from .oni_rag_search import OniRagSearchTool
from .oni_wiki import OniWikiTool
from .search_memory import SearchMemoryTool
from .skill_execution import SkillExecutionTool, skill_execution_tool
from .system_time import SystemTimeTool
from .web_search import WebSearchTool

__all__ = [
    "AdjustEffortTool",
    "FetchUrlTool",
    "GetFriendMsgHistoryTool",
    "GetGroupMsgHistoryTool",
    "OniRagSearchTool",
    "OniWikiTool",
    "SearchMemoryTool",
    "SkillExecutionTool",
    "SystemTimeTool",
    "WebSearchTool",
    "skill_execution_tool",
]
