# utils/media/media.py
"""
媒体处理模块：
- 图片下载、OCR/描述并发处理、存储图片描述到记忆
- 表情包路径映射、存储初始化、文件哈希计算
- 表情包标签解析 [表情:标签]
"""

import asyncio
import httpx
from pathlib import Path
from typing import List, Tuple, Optional

from nonebot.adapters.onebot.v11 import MessageEvent

from core.config_view import NetworkConfig
from utils.infra.logger import logger
from utils.throttle import common_retry
from utils.infra.cache_registry import register_cache_cleaner


def _get_cfg() -> NetworkConfig:
    return NetworkConfig.from_global()


_DOWNLOAD_SEMAPHORE = None
_OCR_SEMAPHORE = None
_semaphore_version = 0


def _get_download_semaphore() -> asyncio.Semaphore:
    global _DOWNLOAD_SEMAPHORE
    if _DOWNLOAD_SEMAPHORE is None:
        _DOWNLOAD_SEMAPHORE = asyncio.Semaphore(_get_cfg().image_download_concurrency)
    return _DOWNLOAD_SEMAPHORE


def _get_ocr_semaphore() -> asyncio.Semaphore:
    global _OCR_SEMAPHORE
    if _OCR_SEMAPHORE is None:
        _OCR_SEMAPHORE = asyncio.Semaphore(_get_cfg().ocr_concurrency)
    return _OCR_SEMAPHORE


def _reset_media_semaphores():
    """
    重置并发控制信号量（热重载时调用）。

    旧信号量未释放完时不阻塞，由 GC 回收；新任务使用新信号量。
    短暂窗口期实际并发可能略超预期，但安全且不影响正确性。
    """
    global _DOWNLOAD_SEMAPHORE, _OCR_SEMAPHORE
    old_dl = _DOWNLOAD_SEMAPHORE
    old_ocr = _OCR_SEMAPHORE
    _DOWNLOAD_SEMAPHORE = None
    _OCR_SEMAPHORE = None
    # 旧信号量未释放完时不阻塞，新任务使用新信号量。
    # 旧任务持有旧信号量继续运行，释放后由 GC 回收。
    # 短暂窗口期实际并发可能略超预期，但安全且不影响正确性。
    logger.debug("已重置媒体并发控制信号量，新任务将使用新配置")


register_cache_cleaner(_reset_media_semaphores)


# ==================== 图片下载 ====================
@common_retry
async def download_image(url: str, timeout: float = 10.0) -> Optional[bytes]:
    """
    下载图片二进制数据（自动重试）。

    Args:
        url: 图片 URL
        timeout: 请求超时秒数

    Returns:
        图片二进制内容，失败时返回 None
    """
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(url)
            if resp.status_code == 200:
                return resp.content
    except Exception as e:
        logger.error(f"下载图片失败 {url[:50]}: {e}")
    return None


async def _download_with_semaphore(url: str) -> Optional[bytes]:
    async with _get_download_semaphore():
        return await download_image(url)

async def extract_images_from_event(event: MessageEvent) -> List[bytes]:
    """
    从 OneBot MessageEvent 中提取所有图片并下载。

    支持 url 字段和 file 字段两种图片寻址方式。
    并发下载受 IMAGE_DOWNLOAD_CONCURRENCY 限制。

    Args:
        event: OneBot V11 MessageEvent

    Returns:
        下载成功的图片二进制数据列表
    """
    tasks = []
    for seg in event.get_message():
        if seg.type == "image":
            img_url = seg.data.get("url")
            if not img_url:
                img_file = seg.data.get("file")
                if img_file:
                    base = _get_cfg().one_bot_api_base.rstrip('/')
                    img_url = f"{base}/data/images/{img_file}"
                else:
                    logger.warning(f"图片 segment 既无 url 也无 file 字段: {seg}")
                    continue
            tasks.append(_download_with_semaphore(img_url))
    if not tasks:
        return []
    results = await asyncio.gather(*tasks, return_exceptions=True)
    valid_images = []
    for res in results:
        if isinstance(res, Exception):
            logger.warning(f"图片下载异常: {res}")
        elif isinstance(res, bytes):
            valid_images.append(res)
    return valid_images


async def process_images(
    images_data: List[bytes],
    ocr_service,
    image_caption_service,
) -> Tuple[str, List[str]]:
    """
    并发处理图片：OCR 提取文字 + 生成视觉描述。

    Args:
        images_data: 图片二进制数据列表
        ocr_service: OCR 服务实例
        image_caption_service: 图像描述服务实例

    Returns:
        (ocr_combined_text, captions_list)
        - ocr_combined_text: 所有图片 OCR 结果的合并文本
        - captions_list: 与 images_data 等长的描述列表，失败项用 "[ERROR:...]" 占位
    """
    if not images_data:
        return "", []

    ocr_texts = []
    if ocr_service:
        async def safe_ocr(img):
            async with _get_ocr_semaphore():
                return await ocr_service.extract_text(img)

        ocr_tasks = [safe_ocr(img) for img in images_data]
        ocr_results = await asyncio.gather(*ocr_tasks, return_exceptions=True)
        for idx, r in enumerate(ocr_results):
            if isinstance(r, Exception):
                logger.error(f"图片 {idx} OCR 异常: {r}")
            elif isinstance(r, str) and r and not r.startswith("[OCR"):
                ocr_texts.append(r)
    ocr_combined = "\n".join(ocr_texts) if ocr_texts else ""

    # 描述生成：必须确保返回的列表长度与 images_data 一致
    captions: List[str] = []
    if image_caption_service:
        async def safe_caption(img):
            async with _get_ocr_semaphore():
                return await image_caption_service.caption_image(img)

        caption_tasks = [safe_caption(img) for img in images_data]
        caption_results = await asyncio.gather(*caption_tasks, return_exceptions=True)

        for idx, res in enumerate(caption_results):
            if isinstance(res, Exception):
                # 描述生成异常，记录日志并放入错误占位符
                logger.error(f"图片 {idx} 描述生成异常: {res}")
                captions.append(f"[ERROR:exception] {str(res)}")
            elif isinstance(res, str):
                # 成功返回字符串（可能已经是错误格式如 [ERROR:xxx]）
                captions.append(res)
            else:
                # 意外情况，放入占位符
                logger.warning(f"图片 {idx} 描述生成返回非字符串: {type(res)}")
                captions.append("[ERROR:unknown] 描述生成失败")
    else:
        # 没有描述服务，填充空错误占位符
        captions = ["[ERROR:no_service] 图像描述服务未启用"] * len(images_data)

    return ocr_combined, captions


async def store_images_as_memory(
    conversation_id: str,
    images_data: List[bytes],
    user_id: int,
    user_name: str,
    memory_service,
    image_caption_service,
    precomputed_captions: Optional[List[str]] = None,   # 新增参数
):
    """
    将图片描述存储到长期记忆（后台任务）。
    
    如果提供了 precomputed_captions，则直接使用这些描述，不再重复调用 API。
    """
    if not memory_service or not image_caption_service:
        return

    from utils.infra.errors import NonRetryableError

    for idx, img_data in enumerate(images_data):
        caption = None

        # 优先使用预计算的描述
        if precomputed_captions and idx < len(precomputed_captions):
            caption = precomputed_captions[idx]

        # 如果没有预计算描述，则调用 API 获取
        if caption is None:
            try:
                async with _get_ocr_semaphore():
                    caption = await image_caption_service.caption_image(img_data)
            except NonRetryableError as e:
                logger.warning(f"图片 {idx} 描述生成失败（不可重试）: {e}")
                continue
            except Exception as e:
                logger.error(f"图片 {idx} 描述生成异常: {e}")
                continue

        # 如果描述为空或是错误信息，则不存储
        if not caption or caption.startswith("[ERROR:"):
            continue

        content = f"[图片描述] {caption}"
        try:
            await memory_service.add(
                conversation_id=conversation_id,
                role="user",
                content=content,
                metadata={
                    "user_id": user_id,
                    "user_name": user_name,
                    "type": "image_description",
                    "image_index": idx
                },
            )
            logger.debug(f"已存储图片 {idx} 描述到记忆")
        except Exception as e:
            logger.error(f"存储图片 {idx} 描述到记忆失败: {e}")