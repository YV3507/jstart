#!/usr/bin/env python3
# tests/utils/text/test_text_card.py
"""测试文字卡片渲染模块（合并转发不可用时的降级方案）。"""

import io
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from utils.text.text_card import find_font, render_text_card, save_card

try:
    from PIL import Image
except Exception:  # pragma: no cover - Pillow 缺失
    Image = None


pytestmark = pytest.mark.skipif(
    Image is None or find_font() is None,
    reason="需要 Pillow 与可用中文字体",
)


def _png_bytes(data: bytes) -> "object":
    return Image.open(io.BytesIO(data))


class TestRenderTextCard:
    def test_render_returns_png_with_expected_width(self):
        data = render_text_card(
            [{"type": "text", "content": "这是一段用于测试文字卡片渲染的中文内容。"}],
            width=720,
        )
        assert data is not None
        assert data[:8] == b"\x89PNG\r\n\x1a\n"
        with _png_bytes(data) as image:
            assert image.width == 720
            assert image.height > 0

    def test_render_wraps_blanks_and_headers(self):
        data = render_text_card(
            [
                {"type": "text", "content": "标题行"},
                {"type": "text", "content": ""},
                {"type": "text", "content": "第一段内容\n第二段内容"},
            ],
            width=640,
        )
        assert data is not None
        with _png_bytes(data) as image:
            assert image.height > 100

    def test_empty_text_returns_none(self):
        assert render_text_card([{"type": "text", "content": "   "}]) is None
        assert render_text_card([]) is None

    def test_image_block_is_composited(self, tmp_path):
        image_path = tmp_path / "meme.png"
        Image.new("RGB", (200, 120), "#ff8800").save(image_path)
        data = render_text_card(
            [
                {"type": "text", "content": "前面有文字"},
                {"type": "image", "path": str(image_path)},
                {"type": "text", "content": "后面还有文字"},
            ],
            width=720,
        )
        assert data is not None
        with _png_bytes(data) as image:
            assert image.height > 120

    def test_gif_uses_first_frame(self, tmp_path):
        gif_path = tmp_path / "anim.gif"
        frames = [Image.new("RGB", (120, 120), color) for color in ("#ff0000", "#00ff00")]
        frames[0].save(gif_path, save_all=True, append_images=frames[1:], duration=100)
        data = render_text_card(
            [{"type": "text", "content": "动图表情"}, {"type": "image", "path": str(gif_path)}],
        )
        assert data is not None

    def test_missing_image_is_skipped(self, tmp_path):
        data = render_text_card(
            [
                {"type": "text", "content": "只有文字"},
                {"type": "image", "path": str(tmp_path / "not-exist.png")},
            ],
        )
        assert data is not None

    def test_custom_font_path_used_when_provided(self, tmp_path):
        font = find_font()
        data = render_text_card([{"type": "text", "content": "自定义字体"}], font_path=font)
        assert data is not None

    def test_width_is_clamped(self):
        data = render_text_card([{"type": "text", "content": "很窄"}], width=100)
        assert data is not None
        with _png_bytes(data) as image:
            assert image.width == 480


class TestSaveCard:
    def test_save_card_is_stable_and_cached(self, tmp_path):
        data = render_text_card([{"type": "text", "content": "缓存测试"}])
        assert data is not None
        first = save_card(data, cache_dir=tmp_path, key="回复内容")
        second = save_card(data, cache_dir=tmp_path, key="回复内容")
        assert first is not None and second is not None
        assert first == second
        assert first.exists()
        assert first.suffix == ".png"

    def test_save_card_without_key_hashes_bytes(self, tmp_path):
        data = render_text_card([{"type": "text", "content": "无 key"}])
        assert data is not None
        path = save_card(data, cache_dir=tmp_path)
        assert path is not None and path.exists()

    def test_save_card_unwritable_dir_returns_none(self, tmp_path):
        blocker = tmp_path / "blocked"
        blocker.write_text("file", encoding="utf-8")
        assert save_card(b"data", cache_dir=blocker / "cards") is None
