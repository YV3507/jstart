# core/tools/get_meme_image_by_id.py
"""
按表情包 ID 查看图片真实内容 — GetMemeImageByIdTool。

与旧 get_meme_image 的区别：
  - 工具名改为 ``get_meme_image_by_id``，参数改为关键词传参（meme_id / reason）；
  - 结果强调「图片真实内容」：开启主模型视觉识别时直接附图，
    未开启时由图像描述服务生成内容描述，并明确要求模型不要仅凭标签想象。

关联：
  - 共享读图逻辑：core/tools/meme_image_inspect.py
  - 表情包服务：core/services/meme.py
"""

from typing import Any

from base.service_registry import Services
from base.tool_base import BaseTool
from core.tools.meme_image_inspect import append_image_content
from utils.infra.logger import logger


class GetMemeImageByIdTool(BaseTool):
    """按表情包 ID 查看该表情包的图片与真实内容。"""

    name = "get_meme_image_by_id"
    description = (
        "根据表情包 ID 查看该表情包的真实图片内容：返回标签、使用次数等元数据，并查看图片本身。"
        "如果开启了主模型视觉识别，则返回真实图片；否则返回图像内容描述，"
        "并告知用户实际的表情包内容（包括标签）。"
        "请以图片/图像描述反映的实际内容为准，不要仅凭标签自行想象表情画面。"
        "建议先用 list_memes 获取表情包 ID。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "meme_id": {
                "type": "integer",
                "description": "表情包 ID（可由 list_memes 工具获得）",
            },
            "reason": {
                "type": "string",
                "description": "调用该工具的原因（便于日志追踪，可省略）",
            },
        },
        "required": ["meme_id"],
    }
    enable_rtk = False

    async def execute(  # type: ignore[override]
        self, meme_id: int, reason: str = "", **kwargs: Any
    ) -> str:
        """查看单个表情包的真实图片内容。

        Args:
            meme_id: 表情包 ID
            reason: 调用原因（仅用于日志）

        Returns:
            元数据 + 图片真实内容（原图或文字描述）；失败时返回提示
        """
        meme_service = Services.meme()
        if meme_service is None:
            return "错误：表情包服务未启用"

        try:
            mid = int(meme_id)
        except (TypeError, ValueError):
            return "错误：meme_id 必须是整数"

        logger.debug(f"get_meme_image_by_id 调用: meme_id={mid} reason={reason or '-'}")

        try:
            info = await meme_service.get_meme_info(mid)
        except Exception as e:
            logger.error(f"get_meme_image_by_id 查询表情包失败: {e}")
            return "查询表情包失败，请稍后再试。"

        if not info:
            return f"未找到 ID 为 {mid} 的表情包。可先用 list_memes 查看当前表情包图片表。"

        tags = "、".join(info.get("tags") or []) or "无标签"
        lines = [
            f"表情包 ID {info.get('id')}",
            f"- 标签：{tags}",
            f"- 使用次数：{info.get('usage_count') or 0}",
            f"- 来源：{info.get('source') or '未知'}",
        ]
        return "\n".join(
            await append_image_content(lines, info.get("file_path") or "")
        )
