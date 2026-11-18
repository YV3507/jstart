# core/tools/__init__.py
"""
Agent 工具包 — 每个文件严格对应一个 agent 可调用工具。

当前注册的工具（实例见 core/services/agent.py 的 _tool_registry）：
  - SearchMemoryTool         : 长期记忆检索（需 conversation_id）
  - WebSearchTool            : 联网搜索（阿里云 IQS / DuckDuckGo / Brave / Tavily）
  - OniWikiTool              : 《缺氧》知识库查询（搜索 + 查找 + 实时刷新 + 离线回退，
                                原 oni_rag_search 已于 2026-08 并入）
  - FetchUrlTool             : URL 内容获取与可读文本提取
  - SystemTimeTool           : 服务器系统时间查询
  - GetGroupMsgHistoryTool   : 群聊历史消息查询
  - GetFriendMsgHistoryTool  : 好友历史消息查询
  - ListMemesTool            : 表情包图片表查询（分页 / 标签过滤）
  - GetMemeImageByIdTool     : 按表情包 ID 查看图片真实内容（视觉直连/图像描述）
  - GetMemeImageByKeywordTool: 按关键词/标签检索表情包并查看图片真实内容
  - GenerateImageTool        : AI 绘图（Agnes Image），生成结果经 [表情:gen:<id>] 发送
  - ReadToolResultTool       : 读回被卸载到本地文件的工具结果全文
  - SendReplyTool            : agent-only 模式唯一发言入口（拟人延迟 + 审核 + 三态结果）
  - WaitTool                 : 暂不发言、继续听（等待上限由配置强制）
  - SkillExecutionTool       : Skill 执行（沙箱隔离）
  - AdjustEffortTool         : Agent 循环内动态调整 effort（非独立注册，_run_loop 注入）

工具框架（BaseTool / ToolRegistry）位于 base/tool_base.py；
RTK 过滤见 utils/text/rtk_filter.py。
"""

from .adjust_effort import AdjustEffortTool
from .fetch_url import FetchUrlTool
from .generate_image import GenerateImageTool
from .get_friend_msg_history import GetFriendMsgHistoryTool
from .get_group_msg_history import GetGroupMsgHistoryTool
from .get_meme_image_by_id import GetMemeImageByIdTool
from .get_meme_image_by_keyword import GetMemeImageByKeywordTool
from .list_memes import ListMemesTool
from .oni_wiki import OniWikiTool
from .read_tool_result import ReadToolResultTool
from .search_memory import SearchMemoryTool
from .send_reply import SendReplyTool
from .skill_execution import SkillExecutionTool, skill_execution_tool
from .system_time import SystemTimeTool
from .wait import WaitTool
from .web_search import WebSearchTool

__all__ = [
    "AdjustEffortTool",
    "FetchUrlTool",
    "GenerateImageTool",
    "GetFriendMsgHistoryTool",
    "GetGroupMsgHistoryTool",
    "GetMemeImageByIdTool",
    "GetMemeImageByKeywordTool",
    "ListMemesTool",
    "OniWikiTool",
    "ReadToolResultTool",
    "SearchMemoryTool",
    "SendReplyTool",
    "SkillExecutionTool",
    "SystemTimeTool",
    "WaitTool",
    "WebSearchTool",
    "skill_execution_tool",
]
