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
