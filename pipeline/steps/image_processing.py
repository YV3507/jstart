# pipeline/steps/image_processing.py
"""
图像处理步骤 — 消息管线的第 4、5、6 步。

职责：
  - extract_images：从事件中提取并下载消息中的图片二进制数据
  - process_images：并发执行 OCR 文字识别和图像描述生成
  - build_final_text：组装最终发送给 LLM 的用户消息文本

设计原则：
  - 支持协议前置/传统两种模式的事件提取
  - 图片下载和 OCR 均受信号量控制并发数
  - 协议前置模式下通过 BotProtocol 获取图片 URL
"""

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
    """
    提取并下载图片 — 消息管线的第 4 步。

    从事件中提取图片 URL 并下载二进制数据。
    兼容协议前置（通过 BotProtocol）和传统 OneBot 两种事件提取路径。
    """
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
    """
    并发处理图片 — 消息管线的第 5 步。

    对下载的图片执行 OCR 文字识别和图像描述生成（两者并发执行）。
    若多模态视觉已启用（enable_vision=true），则跳过 OCR 和描述，
    图片二进制数据直接送入 LLM 多模态接口。
    """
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
    """
    组装最终消息文本 — 消息管线的第 6 步。

    将用户原始文本、OCR 结果、图像描述合并为发送给 LLM 的最终文本。
    先 await 引用/转发解析后台任务，再拼接各部分。
    """
    # 确保引用/转发消息解析已完成（后台任务，大概率已完成）
    await ctx.ensure_enhanced_message()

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
