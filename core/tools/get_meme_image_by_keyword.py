# core/tools/get_meme_image_by_keyword.py
"""
按关键词/标签查找表情包并查看图片真实内容 — GetMemeImageByKeywordTool。

检索方式参考 ``MemeService.get_meme_by_tag``（标签精确命中返回随机一个），
精确未命中时降级 ``get_meme_by_tag_fuzzy``（LIKE 模糊匹配）。

结果强调「图片真实内容」：开启主模型视觉识别时直接附图，
未开启时由图像描述服务生成内容描述，并明确要求模型不要仅凭标签想象。

关联：
  - 共享读图逻辑：core/tools/meme_image_inspect.py
  - 标签检索：core/services/meme.py（get_meme_by_tag / get_meme_by_tag_fuzzy）
"""

from typing import Any

from base.service_registry import Services
from base.tool_base import BaseTool
from core.tools.meme_image_inspect import append_image_content
from utils.infra.logger import logger


class GetMemeImageByKeywordTool(BaseTool):
    """按关键词/标签检索表情包并查看其真实图片内容。"""

    name = "get_meme_image_by_keyword"
    description = (
        "根据关键词/标签查找最匹配的表情包并查看其真实图片内容（返回表情包 ID、标签、使用次数等元数据）。"
        "如果开启了主模型视觉识别，则返回真实图片；否则返回图像内容描述，"
        "并告知用户实际的表情包内容（包括标签）。"
        "请以图片/图像描述反映的实际内容为准，不要仅凭标签自行想象表情画面。"
        "当用户用「开心」「无语」等词描述想要的表情时使用。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "keyword": {
                "type": "string",
                "description": "检索关键词/标签（如：开心、无语；支持逗号分隔多个标签）",
            },
            "reason": {
                "type": "string",
                "description": "调用该工具的原因（便于日志追踪，可省略）",
            },
        },
        "required": ["keyword"],
    }
    enable_rtk = False

    async def execute(  # type: ignore[override]
        self, keyword: str, reason: str = "", **kwargs: Any
    ) -> str:
        """按关键词查找表情包并查看图片真实内容。

        Args:
            keyword: 检索关键词/标签（支持逗号分隔多个）
            reason: 调用原因（仅用于日志）

        Returns:
            元数据 + 图片真实内容（原图或文字描述）；未找到/失败时返回提示
        """
        meme_service = Services.meme()
        if meme_service is None:
            return "错误：表情包服务未启用"

        kw = str(keyword or "").strip()
        if not kw:
            return "错误：keyword 不能为空"

        logger.debug(
            f"get_meme_image_by_keyword 调用: keyword={kw} reason={reason or '-'}"
        )

        image_path: str | None = None
        try:
            image_path = await meme_service.get_meme_by_tag(kw)
        except Exception as e:
            logger.warning(f"get_meme_image_by_keyword 标签检索失败: {e}")

        # 补充元数据：标签过滤列表里找同一张图（拿 ID / 标签 / 使用次数）
        match: dict | None = None
        try:
            items, _total = await meme_service.list_memes(
                page=1, page_size=50, tag_filter=kw
            )
        except Exception as e:
            logger.warning(f"get_meme_image_by_keyword 列表查询失败: {e}")
            items = []
        if items:
            match = next(
                (
                    item
                    for item in items
                    if str(item.get("file_path") or "") == str(image_path or "")
                ),
                None,
            )

        if image_path is None:
            try:
                image_path = await meme_service.get_meme_by_tag_fuzzy(kw)
            except Exception as e:
                logger.warning(f"get_meme_image_by_keyword 模糊检索失败: {e}")
                image_path = None

        if image_path is None:
            return (
                f"没有找到与关键词「{kw}」匹配的表情包。"
                "可以先用 list_memes 查看当前可用表情包与标签。"
            )

        lines = [f"关键词：{kw}"]
        if match is not None:
            tags = "、".join(match.get("tags") or []) or "无标签"
            lines.extend(
                [
                    f"- 表情包 ID：{match.get('id')}",
                    f"- 标签：{tags}",
                    f"- 使用次数：{match.get('usage_count') or 0}",
                    "- 匹配方式：标签精确匹配",
                ]
            )
        else:
            lines.append("- 匹配方式：标签模糊匹配（未取到完整元数据）")

        return "\n".join(await append_image_content(lines, image_path))
