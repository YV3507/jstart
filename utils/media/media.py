# utils/media/media.py
"""
媒体处理模块：
- 图片下载、OCR/描述并发处理、存储图片描述到记忆
- 表情包路径映射、存储初始化、文件哈希计算
- 表情包标签解析 [表情:标签]
"""

import asyncio

from base.config_view_base import get_config_view
from core.config_view import NetworkConfig
from utils.infra.cache_registry import register_cache_cleaner
from utils.infra.logger import logger
from utils.network.http_client import build_async_client
from utils.network.ssrf import assert_public_url
from utils.throttle import common_retry


def _get_cfg() -> NetworkConfig:
    return get_config_view(NetworkConfig)


_DOWNLOAD_SEMAPHORE = None
_OCR_SEMAPHORE = None
_semaphore_version = 0


def _get_download_semaphore() -> asyncio.Semaphore:
    """惰性获取图片下载并发信号量（配置变更由热重载重置）。"""
    global _DOWNLOAD_SEMAPHORE
    if _DOWNLOAD_SEMAPHORE is None:
        _DOWNLOAD_SEMAPHORE = asyncio.Semaphore(_get_cfg().image_download_concurrency)
    return _DOWNLOAD_SEMAPHORE


def _get_ocr_semaphore() -> asyncio.Semaphore:
    """惰性获取 OCR/图像描述并发信号量（配置变更由热重载重置）。"""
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
    _DOWNLOAD_SEMAPHORE = None
    _OCR_SEMAPHORE = None
    # 旧信号量未释放完时不阻塞，新任务使用新信号量。
    # 旧任务持有旧信号量继续运行，释放后由 GC 回收。
    # 短暂窗口期实际并发可能略超预期，但安全且不影响正确性。
    logger.debug("已重置媒体并发控制信号量，新任务将使用新配置")


register_cache_cleaner(_reset_media_semaphores)


# ==================== 图片下载 ====================
@common_retry
async def download_image(url: str, timeout: float = 10.0) -> bytes | None:
    """
    下载图片二进制数据（自动重试）。

    Args:
        url: 图片 URL
        timeout: 请求超时秒数

    Returns:
        图片二进制内容，失败时返回 None
    """
    # SSRF 防护：图片 URL 来自群消息等用户可控输入，必须校验目标解析到公网地址，
    # 防止恶意消息诱导机器人访问内网服务/云元数据接口（169.254.169.254 等）
    block_reason = await asyncio.to_thread(assert_public_url, url)
    if block_reason:
        logger.warning(f"下载图片被 SSRF 防护拦截: {url[:80]} → {block_reason}")
        return None
    try:
        async with build_async_client(timeout=timeout) as client:
            resp = await client.get(url)
            if resp.status_code == 200:
                return resp.content
    except Exception as e:
        logger.error(f"下载图片失败 {url[:50]}: {e}")
        raise  # 重抛异常，使 @common_retry 装饰器的重试逻辑生效
    return None


async def process_images(
    images_data: list[bytes],
    ocr_service,
    image_caption_service,
) -> tuple[str, list[str]]:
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
    captions: list[str] = []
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
                captions.append(f"[ERROR:exception] {res!s}")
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
    images_data: list[bytes],
    user_id: int,
    user_name: str,
    memory_service,
    image_caption_service,
    precomputed_captions: list[str] | None = None,
):
    """
    将图片描述存储到长期记忆（后台任务）。

    如果提供了 precomputed_captions，则直接使用这些描述，不再重复调用 API；
    描述为空或错误占位符（[ERROR:...]）的图片跳过不存储。

    Args:
        conversation_id: 会话 ID
        images_data: 图片二进制数据列表
        user_id: 发送者用户 ID
        user_name: 发送者昵称
        memory_service: 记忆存储服务实例
        image_caption_service: 图像描述服务实例
        precomputed_captions: 预计算的图片描述列表（与 images_data 对齐），
            未提供的图片将现场调用描述服务生成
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
