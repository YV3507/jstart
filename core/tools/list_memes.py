# core/tools/list_memes.py
"""
表情包图片表查询工具 — ListMemesTool。

职责：
  以分页方式查询当前表情包图片表，返回表情包 ID、标签、使用次数与文件名，
  供 Agent 浏览可用表情、挑选合适的表情包，或获取 ID 交给 get_meme_image 进一步查看。

设计：
  - 只读：不修改表情包数据库
  - 数据来源：Services.meme()（MemeService.list_memes）
  - 输出为紧凑表格，禁用 RTK（避免裁剪破坏行结构）
  - 返回的 ID 可交给 get_meme_image_by_id 查看图片真实内容；
    也可用 get_meme_image_by_keyword 直接按标签查看
"""

from pathlib import Path
from typing import Any

from base.service_registry import Services
from base.tool_base import BaseTool
from utils.infra.logger import logger

_MAX_PAGE_SIZE = 50


class ListMemesTool(BaseTool):
    """表情包图片表查询工具。

    分页列出表情包（可按标签精确过滤），每行包含 ID、标签、使用次数和文件名。
    当 Agent 需要浏览表情包、挑选回复表情，或确认某个表情包 ID 时调用。
    """

    name = "list_memes"
    description = (
        "查询当前表情包图片表（分页，可按标签过滤），返回表情包 ID、标签、使用次数和文件名。"
        "当需要浏览可用表情包、为回复挑选合适的表情包，或确认某个表情包 ID 时使用。"
        "返回的 ID 可传给 get_meme_image_by_id 查看图片真实内容；"
        "也可以直接用 get_meme_image_by_keyword 按标签查看某个表情。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "page": {
                "type": "integer",
                "description": "页码，从 1 开始，默认 1",
                "default": 1,
            },
            "page_size": {
                "type": "integer",
                "description": "每页条数，默认 20，最多 50",
                "default": 20,
            },
            "tag": {
                "type": "string",
                "description": "可选，按标签名精确过滤（如：开心、无语）",
            },
        },
        "required": [],
    }
    enable_rtk = False

    async def execute(  # type: ignore[override]
        self,
        page: int = 1,
        page_size: int = 20,
        tag: str | None = None,
        **kwargs: Any,
    ) -> str:
        """查询表情包图片表。

        Args:
            page: 页码（从 1 开始），默认 1
            page_size: 每页条数（1-50），默认 20
            tag: 可选，按标签名精确过滤

        Returns:
            分页后的表情包列表文本；服务未启用或查询失败时返回错误提示
        """
        meme_service = Services.meme()
        if meme_service is None:
            return "错误：表情包服务未启用"

        try:
            page_no = max(1, int(page or 1))
            size = min(max(1, int(page_size or 20)), _MAX_PAGE_SIZE)
        except (TypeError, ValueError):
            return "错误：page / page_size 必须是整数"

        tag_filter = (tag or "").strip() or None
        try:
            items, total = await meme_service.list_memes(
                page=page_no, page_size=size, tag_filter=tag_filter
            )
        except Exception as e:
            logger.error(f"list_memes 工具执行失败: {e}")
            return "查询表情包列表失败，请稍后再试。"

        if total == 0:
            if tag_filter:
                return f"没有标签为「{tag_filter}」的表情包。"
            return "表情包图片表为空。"

        total_pages = (total + size - 1) // size
        header = f"表情包列表（共 {total} 个，第 {page_no}/{total_pages} 页）"
        if tag_filter:
            header += f"，标签过滤：{tag_filter}"
        lines = [header]
        for item in items:
            tags = "、".join(item.get("tags") or []) or "无标签"
            file_path = str(item.get("file_path") or "")
            filename = Path(file_path).name if file_path else "未知文件"
            lines.append(
                f"- ID {item.get('id')}｜标签：{tags}"
                f"｜使用 {item.get('usage_count') or 0} 次｜文件：{filename}"
            )
        if page_no < total_pages:
            lines.append(f"（还有 {total_pages - page_no} 页，可传 page={page_no + 1} 继续查看）")
        return "\n".join(lines)
