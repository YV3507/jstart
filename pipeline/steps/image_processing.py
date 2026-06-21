# pipeline/steps/image_processing.py
from typing import TYPE_CHECKING

import httpx

from utils.infra.logger import logger
from utils.media import (
    extract_images_from_event,
    download_image,
    process_images as _process_images,
)

if TYPE_CHECKING:
    from pipeline.message_context import MessageContext


async def extract_images(ctx: "MessageContext") -> None:
    if ctx._is_protocol_mode and ctx.base_event:
        ctx.images_data = await _extract_images_from_base_event(ctx)
    else:
        assert ctx.event is not None
        ctx.images_data = await extract_images_from_event(ctx.event)
    logger.debug(f"下载到 {len(ctx.images_data)} 张图片")


async def _extract_images_from_base_event(ctx: "MessageContext") -> list:
    from core.config_view import NetworkConfig
    cfg = NetworkConfig.from_global()

    assert ctx.base_event is not None
    images = ctx.base_event.message.get_images()
    if not images:
        return []

    results = []
    for seg in images:
        url = seg.data.get("url", "")
        if not url:
            file = seg.data.get("file", "")
            if file:
                base = cfg.one_bot_api_base.rstrip("/")
                url = f"{base}/data/images/{file}"
        if url:
            data = await download_image(url)
            if data:
                results.append(data)
    return results


async def process_images(ctx: "MessageContext") -> None:
    if not ctx.images_data:
        return

    if ctx._cfg.enable_vision:
        ctx.ocr_text = ""
        ctx.captions = []
        ctx._captions = []
        logger.debug("多模态视觉已启用，跳过 OCR 和图像描述")
        return

    ctx.ocr_text, ctx.captions = await _process_images(
        ctx.images_data,
        ctx.ocr_service,
        ctx.image_caption_service,
    )
    ctx._captions = ctx.captions.copy()


async def build_final_text(ctx: "MessageContext") -> None:
    parts = []
    if ctx.is_group:
        if ctx.user_text:
            parts.append(f"{ctx.user_name}[{ctx.user_id}]: {ctx.user_text}")
        else:
            parts.append(f"{ctx.user_name}[{ctx.user_id}] 发送了一条消息")
    else:
        if ctx.user_text:
            parts.append(ctx.user_text)

    if ctx.ocr_text:
        parts.append(f"[图片文字]\n{ctx.ocr_text}")
    if ctx.captions:
        for i, cap in enumerate(ctx.captions):
            parts.append(f"[图片{i+1}描述] {cap}")
    if not ctx.user_text and not ctx.ocr_text and not ctx.captions and ctx.images_data:
        parts.append("用户发送了一张图片，但未能识别出文字或描述。")
    if not parts:
        ctx.final_text = "用户发送了一条消息，但未能提取到有效文本内容。"
    else:
        ctx.final_text = "\n".join(parts)

    logger.info(f"最终发送给 LLM 的用户消息 (长度{len(ctx.final_text)}): {ctx.final_text[:500]}...")
