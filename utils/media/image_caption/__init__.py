# utils/media/image_caption/__init__.py
"""
图像描述服务实现包

将多供应商的图像描述服务从 core/services/image_caption.py 迁移至此。
core/services/image_caption.py 保留为门面（含 create_image_caption_service 工厂函数）。

模块：
  __init__.py   → create_image_caption_service() 工厂函数
  mock.py       → MockImageCaptionService（测试/降级）
  aliyun.py     → AliyunImageCaptionService（阿里云百炼）
  baidu.py      → BaiduImageCaptionService（百度智能云）
  custom.py     → CustomImageCaptionService（自定义 API）
"""
