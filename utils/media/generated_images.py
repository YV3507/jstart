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
    # 生成图片可在多个会话中并发生成；扫描与删除之间文件可能被另一路清掉，
    # 因此逐个容错，不能让清理失败影响本次已经写好的图片。
    dated: list[tuple[float, Path]] = []
    for path in files:
        try:
            dated.append((path.stat().st_mtime, path))
        except OSError:
            continue
    dated.sort(key=lambda item: item[0])
    for _, stale in dated[: max(0, len(dated) - _MAX_FILES)]:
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


def resolve_generated_image(image_path: str | Path) -> Path | None:
    """返回生成目录内真实图片的解析路径；目录外、符号链接逃逸或不存在均拒绝。"""
    try:
        root = _resolve_dir().resolve()
        candidate = Path(image_path).resolve(strict=True)
    except (OSError, ValueError):
        return None
    if not candidate.is_file() or not candidate.is_relative_to(root):
        return None
    return candidate
