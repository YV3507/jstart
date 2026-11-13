#!/usr/bin/env python3
# tests/core/test_init_modules.py
"""
测试 core/init_modules.py 的服务工厂。

重点：图像描述服务是主模型视觉识别的下位替代，
开启 enable_vision 时不应创建该服务。
"""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestImageCaptionFactory(unittest.TestCase):
    def test_creates_service_when_vision_disabled(self):
        from core.init_modules import _image_caption_factory

        sentinel = object()
        with (
            patch(
                "core.init_modules.MessageContextConfig.from_global",
                return_value=SimpleNamespace(enable_vision=False),
            ),
            patch(
                "core.services.image_caption.create_image_caption_service",
                return_value=sentinel,
            ) as factory,
        ):
            self.assertIs(_image_caption_factory(), sentinel)
        factory.assert_called_once_with()

    def test_skips_service_when_vision_enabled(self):
        from core.init_modules import _image_caption_factory

        with (
            patch(
                "core.init_modules.MessageContextConfig.from_global",
                return_value=SimpleNamespace(enable_vision=True),
            ),
            patch(
                "core.services.image_caption.create_image_caption_service"
            ) as factory,
        ):
            self.assertIsNone(_image_caption_factory())
        factory.assert_not_called()


if __name__ == "__main__":
    unittest.main()
