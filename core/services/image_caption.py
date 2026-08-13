# core/services/image_caption.py
"""
图像描述服务门面

根据配置动态选择供应商后端，将调用委托给 utils/media/image_caption/ 下的具体实现。

供应商切换（通过 IMAGE_CAPTION_PROVIDER 配置）：
  - "mock"（默认）：返回固定描述，用于测试
  - "aliyun"：阿里云百炼拍照问答 Agent
  - "baidu"：百度智能云图像内容理解（异步任务模式）
  - "custom"：自定义通用 API

所有后端实现在 utils/media/image_caption/ 中：
  - mock.py   → MockImageCaptionService
  - aliyun.py → AliyunImageCaptionService
  - baidu.py  → BaiduImageCaptionService
  - custom.py → CustomImageCaptionService
"""


from base.interfaces import ImageCaptionService
from core.config_view import ImageCaptionServiceConfig
from utils.infra.logger import logger


def create_image_caption_service(cfg: ImageCaptionServiceConfig | None = None) -> ImageCaptionService:
    """根据配置创建图像描述服务实例。

    按 IMAGE_CAPTION_PROVIDER 选择后端（mock/aliyun/baidu/custom），
    后端缺少必要配置或未知 provider 时降级为 Mock 模式。

    Args:
        cfg: 图像描述服务配置，默认从全局配置读取

    Returns:
        对应后端实现的 ImageCaptionService 实例
    """
    _cfg = cfg or ImageCaptionServiceConfig.from_global()
    provider = _cfg.image_caption_provider

    if provider == "mock":
        logger.info("图像描述服务: 使用 Mock 模式")
        return _create_mock()

    if provider == "aliyun":
        app_id = _cfg.aliyun_image_caption_app_id
        api_key: str | None = _cfg.aliyun_image_caption_api_key or _cfg.dashscope_api_key
        timeout = _cfg.aliyun_image_caption_timeout
        if not app_id or not api_key:
            logger.error("阿里云图像描述服务缺少必要配置: app_id 或 api_key")
            logger.warning("降级使用 Mock 模式")
            return _create_mock()
        from utils.media.image_caption.aliyun import AliyunImageCaptionService
        logger.info(f"图像描述服务: 使用阿里云百炼 (App ID: {app_id})")
        return AliyunImageCaptionService(app_id=app_id, api_key=api_key, timeout=timeout)

    if provider == "baidu":
        api_key = _cfg.baidu_image_caption_api_key or _cfg.baidu_ocr_api_key
        secret_key = _cfg.baidu_image_caption_secret_key or _cfg.baidu_ocr_secret_key
        timeout = _cfg.baidu_image_caption_timeout
        if not api_key or not secret_key:
            logger.error("百度图像描述服务缺少必要配置: api_key 或 secret_key")
            logger.warning("降级使用 Mock 模式")
            return _create_mock()
        from utils.media.image_caption.baidu import BaiduImageCaptionService
        logger.info("图像描述服务: 使用百度智能云图像内容理解")
        return BaiduImageCaptionService(api_key=api_key, secret_key=secret_key, timeout=timeout)

    if provider == "custom":
        api_url = _cfg.custom_image_caption_url
        api_key = _cfg.custom_image_caption_key
        model = _cfg.custom_image_caption_model or "general"
        timeout = _cfg.custom_image_caption_timeout
        if not api_url:
            logger.error("自定义图像描述服务缺少必要配置: api_url")
            logger.warning("降级使用 Mock 模式")
            return _create_mock()
        from utils.media.image_caption.custom import CustomImageCaptionService
        logger.info(f"图像描述服务: 使用自定义 API ({api_url})")
        return CustomImageCaptionService(api_url=api_url, api_key=api_key or "", model=model, timeout=timeout)

    logger.warning(f"未知的图像描述提供商: {provider}，降级使用 Mock 模式")
    return _create_mock()


def _create_mock() -> ImageCaptionService:
    from utils.media.image_caption.mock import MockImageCaptionService
    return MockImageCaptionService()
