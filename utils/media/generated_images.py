# utils/media/generated_images.py
"""AI 生成图片的落盘。

generate_image 工具把生成的图片写入 ``data/generated_images/``（运行时数据，
不入 git），取得图片路径后直接交给当前会话适配器发送；不经过回复文本标签
体系，也不依赖表情包目录。
"""

from __future__ import annotations

import uuid
from pathlib import Path

# 生成图片目录（相对项目根目录；运行时数据，不入库）
_BASE_DIR = Path("data/generated_images")

# 最多保留的生成图片数量（超出时删除最旧的，避免磁盘无限增长）
_MAX_FILES = 300

_ALLOWED_SUFFIXES = (".png", ".jpg", ".webp")


def _resolve_dir() -> Path:
    """返回生成图片目录的绝对路径（必要时创建）。"""
    path = _BASE_DIR
    if not path.is_absolute():
        path = Path(__file__).resolve().parent.parent.parent / path
    path.mkdir(parents=True, exist_ok=True)
    return path


def _prune(directory: Path) -> None:
    """按修改时间保留最新的若干张图片，删除更旧的。"""
    try:
        files = [p for p in directory.iterdir() if p.is_file()]
    except OSError:
        return
    if len(files) <= _MAX_FILES:
        return
    files.sort(key=lambda p: p.stat().st_mtime)
    for stale in files[: len(files) - _MAX_FILES]:
        try:
            stale.unlink()
        except OSError:
            continue


def save_generated_image(data: bytes, suffix: str = ".png") -> Path:
    """保存图片字节并返回图片的绝对路径。

    Args:
        data: 图片原始字节（调用方需已完成格式校验）。
        suffix: 文件后缀（``.png`` / ``.jpg`` / ``.webp``）。

    Returns:
        图片文件的绝对路径（位于 ``data/generated_images/``）。
    """
    if suffix not in _ALLOWED_SUFFIXES:
        suffix = ".png"
    directory = _resolve_dir()
    path = directory / f"{uuid.uuid4().hex[:12]}{suffix}"
    path.write_bytes(data)
    _prune(directory)
    return path
