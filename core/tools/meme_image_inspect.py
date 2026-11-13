# core/tools/meme_image_inspect.py
"""
表情包图片内容查看的共享逻辑。

「按 ID 查看」与「按关键词查看」两个工具都需要让模型理解表情包的**真实图片内容**：
  - 开启主模型视觉识别（enable_vision）：通过 emit_tool_image() 附带原图，
    由后续多模态 user 消息直接交给模型看；
  - 未开启：调用现成的图像描述服务（ImageCaptionService）生成图片内容描述。

工具结果通道只有文本，因此无法看图时必须明确告知模型
「你没有看到图片」，避免它仅凭标签自行想象画面。
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from base.config_view_base import get_config_view
from base.service_registry import Services
from base.tool_base import emit_tool_image
from core.config_view import MessageContextConfig
from utils.infra.logger import logger

MAX_IMAGE_BYTES = 10 * 1024 * 1024
"""单张图片读取上限，避免工具结果过大。"""

NO_IMAGE_HINT = (
    "注意：未能读取图片内容，以上信息仅供初步参考；"
    "请在回答中说明你没有看到图片，不要仅凭标签想象画面。"
)
"""无法读图时的强约束提示。"""

CONTENT_HINT = (
    "注意：以上为图片的实际内容；请以图片/描述为准，不要仅凭标签想象表情画面。"
)
"""读到真实内容时的提示。"""


def vision_enabled() -> bool:
    """主模型视觉识别是否开启（开启时直接附原图给 LLM）。"""
    try:
        return bool(get_config_view(MessageContextConfig).enable_vision)
    except Exception:
        return False


async def append_image_content(
    lines: list[str], image_path: Path | str
) -> list[str]:
    """读取表情包图片并把真实内容追加到结果行。

    Args:
        lines: 已构造好的元数据行（会被追加）
        image_path: 表情包图片路径（绝对路径优先）

    Returns:
        追加了图片内容与注意事项的结果行
    """
    path = Path(str(image_path or ""))
    if not str(path):
        lines.append("- 图片内容：缺少图片路径。")
        lines.append(NO_IMAGE_HINT)
        return lines
    if not path.is_absolute():
        path = Path.cwd() / path
    lines.append(f"- 文件：{path.name}")

    if not path.is_file():
        lines.append("- 图片内容：图片文件不存在。")
        lines.append(NO_IMAGE_HINT)
        return lines

    try:
        size = path.stat().st_size
    except OSError as e:
        logger.warning(f"表情包图片信息读取失败: {e}")
        lines.append("- 图片内容：图片文件不可读。")
        lines.append(NO_IMAGE_HINT)
        return lines

    if size > MAX_IMAGE_BYTES:
        lines.append(f"- 图片内容：图片过大（{size} 字节），已跳过内容描述。")
        lines.append(NO_IMAGE_HINT)
        return lines

    try:
        image_data = await asyncio.to_thread(path.read_bytes)
    except OSError as e:
        logger.warning(f"表情包图片读取失败: {e}")
        lines.append("- 图片内容：图片读取失败。")
        lines.append(NO_IMAGE_HINT)
        return lines

    if vision_enabled():
        emit_tool_image(image_data)
        lines.append("- 图片内容：已在工具结果中附带原图，请直接查看图片内容。")
        lines.append(CONTENT_HINT)
        return lines

    caption_service = Services.image_caption()
    if caption_service is None or type(caption_service).__name__ == "MockImageCaptionService":
        lines.append("- 图片内容：未配置可用的图像描述服务，无法解析图片内容。")
        lines.append(NO_IMAGE_HINT)
        return lines

    caption: str | None = None
    try:
        caption = await caption_service.caption_image(image_data)
    except Exception as e:
        logger.error(f"表情包图像描述失败: {e}")

    if caption:
        lines.append(f"- 图片内容：{caption}")
        lines.append(CONTENT_HINT)
    else:
        lines.append("- 图片内容：图像描述生成失败。")
        lines.append(NO_IMAGE_HINT)
    return lines
