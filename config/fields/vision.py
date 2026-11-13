# config/fields/vision.py
# =============================================================================
# OCR 配置
# =============================================================================

BAIDU_OCR_API_KEY = "your_ocr_api_key"
"""百度云 OCR API Key。用于调用百度通用文字识别服务。"""

BAIDU_OCR_SECRET_KEY = "your_ocr_secret_key"
"""百度云 OCR Secret Key。配合 API Key 完成身份认证。"""

BAIDU_OCR_URL = "https://aip.baidubce.com/rest/2.0/ocr/v1/general_basic"
"""百度云 OCR 接口地址。默认为通用文字识别接口。"""

BAIDU_OCR_LANGUAGE_TYPE = "CHN_ENG"
"""OCR 识别语言类型。"CHN_ENG" — 中英文混合识别；"ENG" — 纯英文；"JAP" — 日语等。"""

BAIDU_OCR_DETECT_DIRECTION = "false"
"""是否检测图片文字方向。"true" 会自动旋转识别图片中的文字方向（额外计费）。"""

OCR_CONCURRENCY = 2
"""OCR 识别最大并发数。限制同时进行 OCR 识别的协程数量。"""


# =============================================================================
# 图像描述与并发
# =============================================================================

# 说明：图像描述是「主模型视觉识别」的下位替代。开启 ENABLE_VISION
# （config/fields/llm.py）后主模型直接读图，本组描述服务不会被创建、
# 也不会被调用；仅在未开启视觉识别时作为兜底使用。
IMAGE_CAPTION_PROVIDER = "baidu"
"""图像描述提供方。可选值: "baidu" — 百度云图像描述；"aliyun" — 阿里云图像描述；"custom" — 自定义 API；"mock" — 模拟（调试用）。"""

ALIYUN_IMAGE_CAPTION_APP_ID = "your-app-id"
"""阿里云图像描述应用 ID。"""

ALIYUN_IMAGE_CAPTION_API_KEY = ""
"""阿里云图像描述 API 密钥。"""

ALIYUN_IMAGE_CAPTION_TIMEOUT = 10
"""阿里云图像描述 API 超时时间（秒）。"""

BAIDU_IMAGE_CAPTION_API_KEY = ""
"""百度云图像描述 API Key。"""

BAIDU_IMAGE_CAPTION_SECRET_KEY = ""
"""百度云图像描述 Secret Key。"""

BAIDU_IMAGE_CAPTION_TIMEOUT = 10
"""百度云图像描述 API 超时时间（秒）。"""

CUSTOM_IMAGE_CAPTION_URL = "https://your-api.com/caption"
"""自定义图像描述 API 地址。IMAGE_CAPTION_PROVIDER 设为 "custom" 时必填。"""

CUSTOM_IMAGE_CAPTION_KEY = "your-api-key"
"""自定义图像描述 API 密钥。"""

CUSTOM_IMAGE_CAPTION_MODEL = "general"
"""自定义图像描述模型名称。"""

CUSTOM_IMAGE_CAPTION_TIMEOUT = 10
"""自定义图像描述 API 超时时间（秒）。"""

IMAGE_DOWNLOAD_CONCURRENCY = 3
"""图片下载最大并发数。限制同时下载图片的协程数量，避免瞬时网络负载过高。"""


# =============================================================================
# 字段元数据（FIELD_META）
#
# 见 config/field_meta.py。仅登记非默认元数据：
#   visibility（默认 read_write）/ label（默认自动生成）/ restart_required /
#   numeric_list / section（WebUI 展示位置，格式 "section/card"）。
# 新增配置项时在此补一条记录即可，无需再改 constants / config_sections。
# =============================================================================

FIELD_META = {
    "baidu_ocr_api_key": {"visibility": "write_only",
                          "label": "百度 OCR API Key", "section": "vision/ocr"},
    "baidu_ocr_secret_key": {"visibility": "write_only",
                             "label": "百度 OCR Secret Key", "section": "vision/ocr"},
    "baidu_ocr_url": {"label": "OCR接口地址", "section": "vision/ocr"},
    "baidu_ocr_language_type": {"label": "OCR识别语言", "section": "vision/ocr"},
    "baidu_ocr_detect_direction": {"label": "检测图片方向", "section": "vision/ocr"},
    "ocr_concurrency": {"label": "OCR并发", "section": "vision/ocr"},
    "image_download_concurrency": {"label": "图片下载并发", "section": "vision/ocr"},
    "image_caption_provider": {"label": "图像描述提供商", "section": "vision/image_caption"},
    "aliyun_image_caption_app_id": {"visibility": "read_only",
                                    "label": "阿里云图像描述 App ID", "section": "vision/image_caption"},
    "aliyun_image_caption_api_key": {"visibility": "write_only",
                                     "label": "阿里云图像描述 Key", "section": "vision/image_caption"},
    "aliyun_image_caption_timeout": {"label": "阿里云描述超时(秒)", "section": "vision/image_caption"},
    "baidu_image_caption_api_key": {"visibility": "write_only",
                                    "label": "百度图像描述 Key", "section": "vision/image_caption"},
    "baidu_image_caption_secret_key": {"visibility": "write_only",
                                       "label": "百度图像描述 Secret", "section": "vision/image_caption"},
    "baidu_image_caption_timeout": {"label": "百度描述超时(秒)", "section": "vision/image_caption"},
    "custom_image_caption_url": {"visibility": "read_only",
                                 "label": "自定义图像描述 URL", "section": "vision/image_caption"},
    "custom_image_caption_key": {"visibility": "write_only",
                                 "label": "自定义图像描述 Key", "section": "vision/image_caption"},
    "custom_image_caption_model": {"label": "自定义描述模型", "section": "vision/image_caption"},
    "custom_image_caption_timeout": {"label": "自定义描述超时(秒)", "section": "vision/image_caption"},
}
