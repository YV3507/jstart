# core/tools/get_meme_image.py
"""
按表情包 ID 查看图片视觉特征 — GetMemeImageTool。

职责：
  根据表情包 ID 读取对应图片，返回标签、使用次数等元数据，
  并通过图像描述服务（ImageCaptionService）生成图片的自然语言描述，
  帮助 Agent 理解该表情包的内容与情绪特征。

设计：
  - 只读：不修改表情包数据库
  - 工具结果通道只支持文本，因此图片以「视觉特征描述」的形式返回
  - 图像描述服务未配置（Mock 模式）或调用失败时退化为纯元数据，不阻塞对话
  - 图片大小上限 10MB，避免读取过大文件
"""

import asyncio
from pathlib import Path
from typing import Any

from base.config_view_base import get_config_view
from base.service_registry import Services
from base.tool_base import BaseTool, emit_tool_image
from core.config_view import MessageContextConfig
from utils.infra.logger import logger

_MAX_IMAGE_BYTES = 10 * 1024 * 1024


def _vision_enabled() -> bool:
    """主模型视觉识别是否开启（开启时直接附原图给 LLM）。"""
    try:
        return bool(get_config_view(MessageContextConfig).enable_vision)
    except Exception:
        return False


class GetMemeImageTool(BaseTool):
    """按表情包 ID 查看图片视觉特征。

    返回表情包的标签、使用次数等元数据，以及由图像描述服务生成的图片内容描述。
    当用户询问某个表情包的含义，或 Agent 需要理解表情特征以挑选/解释表情时调用。
    """

    name = "get_meme_image"
    description = (
        "根据表情包 ID 查看该表情包的图片与视觉特征：返回标签、使用次数等元数据，"
        "并由图像描述服务生成图片内容的自然语言描述（表情内容、情绪氛围等）。"
        "当用户询问某个表情包的含义，或你需要理解表情特征来挑选/解释表情时使用；"
        "建议先用 list_memes 获取表情包 ID。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "meme_id": {
                "type": "integer",
                "description": "表情包 ID（可由 list_memes 工具获得）",
            },
        },
        "required": ["meme_id"],
    }
    enable_rtk = False

    async def execute(self, meme_id: int, **kwargs: Any) -> str:  # type: ignore[override]
        """查看单个表情包的元数据与视觉特征描述。

        Args:
            meme_id: 表情包 ID

        Returns:
            包含元数据与视觉特征描述的文本；服务未启用 / 不存在 / 读取失败时返回提示
        """
        meme_service = Services.meme()
        if meme_service is None:
            return "错误：表情包服务未启用"

        try:
            mid = int(meme_id)
        except (TypeError, ValueError):
            return "错误：meme_id 必须是整数"

        try:
            info = await meme_service.get_meme_info(mid)
        except Exception as e:
            logger.error(f"get_meme_image 查询表情包失败: {e}")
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

        image_path = Path(str(info.get("file_path") or ""))
        if not str(image_path):
            lines.append("- 视觉特征：缺少图片路径，只能依据标签理解该表情。")
            return "\n".join(lines)
        if not image_path.is_absolute():
            image_path = Path.cwd() / image_path
        lines.append(f"- 文件：{image_path.name}")

        if not image_path.is_file():
            lines.append("- 视觉特征：图片文件不存在，只能依据标签理解该表情。")
            return "\n".join(lines)

        try:
            size = image_path.stat().st_size
        except OSError as e:
            logger.warning(f"get_meme_image 读取图片信息失败: {e}")
            lines.append("- 视觉特征：图片文件不可读，只能依据标签理解该表情。")
            return "\n".join(lines)

        if size > _MAX_IMAGE_BYTES:
            lines.append(f"- 视觉特征：图片过大（{size} 字节），已跳过内容描述。")
            return "\n".join(lines)

        try:
            image_data = await asyncio.to_thread(image_path.read_bytes)
        except OSError as e:
            logger.warning(f"get_meme_image 读取图片失败: {e}")
            lines.append("- 视觉特征：图片文件读取失败，只能依据标签理解该表情。")
            return "\n".join(lines)

        if _vision_enabled():
            # 主模型支持视觉识别：把原图附带给 LLM，由模型直接理解图片内容
            emit_tool_image(image_data)
            lines.append("- 视觉特征：已在工具结果中附带原图，可直接查看图片内容。")
            return "\n".join(lines)

        # 未开启视觉识别：走现成的图像内容理解模块生成文字描述
        caption_service = Services.image_caption()
        if caption_service is None or type(caption_service).__name__ == "MockImageCaptionService":
            lines.append(
                "- 视觉特征：未配置可用的图像描述服务，无法解析图片内容，只能依据标签理解该表情。"
            )
            return "\n".join(lines)

        caption: str | None = None
        try:
            caption = await caption_service.caption_image(image_data)
        except Exception as e:
            logger.error(f"get_meme_image 图像描述失败: {e}")

        if caption:
            lines.append(f"- 视觉特征：{caption}")
        else:
            lines.append("- 视觉特征：图像描述生成失败，只能依据标签理解该表情。")
        return "\n".join(lines)
