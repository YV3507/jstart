"""长文本渲染为图片卡片。

合并转发是「长回复不刷屏」的常规手段，但部分协议（如官方 QQ Bot）不提供
合并转发能力。此时可把已解析的回复段（文本 + 表情包图片）渲染成一张 PNG
图片，作为合并转发的降级形态发送。

设计约束（服务器资源紧张）：
  - Pillow 与字体均惰性加载，缺失时直接返回 None，由调用方降级为文本发送；
  - 渲染产生的图片按内容哈希缓存到磁盘，同一回复不会重复渲染；
  - 仅渲染纯文本与图片段，mface/face 等平台表情在卡片中跳过。
"""

from __future__ import annotations

import hashlib
import io
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# 常见中文字体探测顺序（Linux / macOS / Windows）
_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
)

_BG = "#f7f7f8"
_FG = "#1f2329"
_PADDING = 32
_LINE_SPACING = 12
_IMAGE_GAP = 24
_MIN_WIDTH = 480
_MAX_WIDTH = 1600
_MAX_IMAGE_HEIGHT = 420


def find_font(configured: str = "") -> str | None:
    """返回可用的中文字体文件路径；没有可用字体时返回 None。"""
    if configured:
        candidate = Path(configured).expanduser()
        if candidate.is_file():
            return str(candidate)
    for raw in _FONT_CANDIDATES:
        candidate = Path(raw)
        if candidate.is_file():
            return str(candidate)
    return None


def _wrap_text(draw: Any, text: str, font: Any, max_width: int) -> list[str]:
    """按像素宽度逐字符换行（适配中英文混排）。"""
    lines: list[str] = []
    current = ""
    for char in text:
        if draw.textlength(current + char, font=font) <= max_width:
            current += char
        else:
            if current:
                lines.append(current)
            current = char
    if current:
        lines.append(current)
    return lines or [""]


def _load_image(path: str | Path, max_width: int, max_height: int) -> Any | None:
    """读取图片并缩放到限定尺寸；GIF 只取首帧。"""
    try:
        from PIL import Image
    except Exception:  # pragma: no cover - Pillow 缺失
        return None
    try:
        with Image.open(path) as handle:
            handle.seek(0)
            frame = handle.convert("RGBA")
    except Exception as exc:
        logger.debug("文字卡片：图片不可读 %s: %s", path, exc)
        return None
    frame.thumbnail((max_width, max_height))
    return frame


def render_text_card(
    blocks: list[dict[str, Any]],
    *,
    width: int = 720,
    font_path: str = "",
) -> bytes | None:
    """把回复段渲染为 PNG 卡片。

    ``blocks`` 为顺序列表，元素形如：
      - ``{"type": "text", "content": "..."}``
      - ``{"type": "image", "path": "/abs/path.png"}``

    返回 PNG 字节；Pillow/字体不可用或没有可渲染文本时返回 None。
    """
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception:
        logger.debug("文字卡片：Pillow 不可用，跳过渲染")
        return None

    font_file = find_font(font_path)
    if font_file is None:
        logger.debug("文字卡片：未找到可用中文字体，跳过渲染")
        return None

    width = max(_MIN_WIDTH, min(int(width), _MAX_WIDTH))
    title_font = ImageFont.truetype(font_file, 34)
    body_font = ImageFont.truetype(font_file, 26)

    probe = Image.new("RGB", (width, 10))
    probe_draw = ImageDraw.Draw(probe)
    content_width = width - _PADDING * 2

    items: list[tuple[str, Any, Any]] = []
    has_text = False
    for block in blocks:
        block_type = block.get("type")
        if block_type == "text":
            paragraphs = str(block.get("content") or "").split("\n")
            for index, paragraph in enumerate(paragraphs):
                if not paragraph.strip():
                    items.append(("blank", None, None))
                    continue
                font = title_font if (not has_text and index == 0) else body_font
                for line in _wrap_text(probe_draw, paragraph, font, content_width):
                    items.append(("text", font, line))
                    has_text = True
        elif block_type == "image":
            image = _load_image(str(block.get("path") or ""), content_width, _MAX_IMAGE_HEIGHT)
            if image is not None:
                items.append(("image", image, None))

    if not has_text:
        return None

    positions: list[int] = []
    cursor = _PADDING
    for kind, payload, _ in items:
        positions.append(cursor)
        if kind == "image":
            cursor += payload.height + _IMAGE_GAP
        elif kind == "text":
            cursor += int(getattr(payload, "size", 26) * 1.5) + _LINE_SPACING
        else:
            cursor += _LINE_SPACING * 2

    canvas = Image.new("RGB", (width, cursor + _PADDING), _BG)
    pen = ImageDraw.Draw(canvas)
    for (kind, payload, text), y in zip(items, positions, strict=True):
        if kind == "image":
            canvas.paste(payload, (_PADDING, y), payload)
        elif kind == "text":
            pen.text((_PADDING, y), str(text), font=payload, fill=_FG)

    buffer = io.BytesIO()
    canvas.save(buffer, format="PNG")
    return buffer.getvalue()


def save_card(
    data: bytes,
    *,
    cache_dir: str | Path = "data/text_card_cache",
    key: str = "",
) -> Path | None:
    """把卡片字节落盘并返回路径；失败返回 None（调用方降级为文本发送）。"""
    directory = Path(cache_dir)
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.debug("文字卡片：缓存目录不可用 %s: %s", directory, exc)
        return None
    digest_source = key.encode("utf-8") if key else data
    digest = hashlib.sha256(digest_source).hexdigest()[:24]
    path = directory / f"{digest}.png"
    try:
        path.write_bytes(data)
    except OSError as exc:
        logger.debug("文字卡片：写入缓存失败 %s: %s", path, exc)
        return None
    return path
