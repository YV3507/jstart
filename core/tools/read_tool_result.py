# core/tools/read_tool_result.py
"""工具结果回读工具 — ReadToolResultTool。

背景：Agent 卸载超长工具结果时，只把预览和路径留在上下文里，原文写入
`data/tool-results/{conversation_id}/{tool_call_id}.json`。此前没有任何回读入口，
模型看到占位符后无法取回全文。本工具补上这一环，与 utils/text/tool_result_store.py
的 read_result 配对（路径越界防护也在那边）。

设计：
  - 只读：不修改、不删除任何文件
  - 默认截断到 20000 字符，避免刚读回就把上下文再次撑爆
  - 文件已被保留期清理时返回明确提示，而不是抛异常
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from base.tool_base import BaseTool
from utils.infra.logger import logger
from utils.text.tool_result_store import read_result

if TYPE_CHECKING:
    from pathlib import Path

_DEFAULT_MAX_CHARS = 20_000
_MAX_ALLOWED_CHARS = 100_000


class ReadToolResultTool(BaseTool):
    """读取此前被卸载到本地文件的工具结果全文。"""

    name = "read_tool_result"
    description = (
        "读取此前被卸载到本地文件的工具结果全文。"
        "当上下文中出现“【工具结果已卸载到本地文件】”占位符及其路径时调用，"
        "path 参数直接取占位符里给出的路径。返回内容默认截断到 20000 字符。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "占位符中给出的结果文件路径（data/tool-results/... 下的 .json 文件）",
            },
            "max_chars": {
                "type": "integer",
                "description": "返回的最大字符数，默认 20000，最多 100000",
                "default": _DEFAULT_MAX_CHARS,
            },
        },
        "required": ["path"],
    }
    enable_rtk = False

    def __init__(self, base: Path | None = None) -> None:
        """初始化工具。

        Args:
            base: 工具结果根目录；默认使用 data/tool-results。
        """
        self._base = base

    async def execute(  # type: ignore[override]
        self,
        path: str = "",
        max_chars: int = _DEFAULT_MAX_CHARS,
        **kwargs: Any,
    ) -> str:
        """读回已卸载的工具结果。

        Args:
            path: 结果文件路径。
            max_chars: 返回的最大字符数。

        Returns:
            结果全文（超长时截断并注明），或错误说明。
        """
        if not path:
            return "读取失败: 缺少 path 参数（应取占位符里给出的文件路径）"

        limit = max(1, min(int(max_chars or _DEFAULT_MAX_CHARS), _MAX_ALLOWED_CHARS))
        try:
            content = read_result(path, base=self._base)
        except ValueError as exc:
            logger.debug(f"read_tool_result 拒绝路径: {exc}")
            return f"读取失败: {exc}"
        except FileNotFoundError as exc:
            logger.debug(f"read_tool_result 文件缺失: {exc}")
            return f"读取失败: {exc}"
        except OSError as exc:
            logger.warning(f"read_tool_result 读取异常: {exc}")
            return f"读取失败: {exc}"

        if len(content) <= limit:
            return content
        return f"{content[:limit]}\n... (已截断，全文 {len(content)} 字符，可用 max_chars 提高上限)"


read_tool_result_tool = ReadToolResultTool()
