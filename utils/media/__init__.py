# utils/media/__init__.py
"""
媒体处理模块对外接口。

导出：
  download_image         — 下载图片二进制数据（SSRF 防护 + 自动重试）
  process_images         — 并发处理图片：OCR 提取文字 + 生成视觉描述
  store_images_as_memory — 将图片描述存储到长期记忆（后台任务）
"""
from .media import (
    download_image,
    process_images,
    store_images_as_memory,
)

__all__ = [
    "download_image",
    "process_images",
    "store_images_as_memory",
]
