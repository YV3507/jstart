# utils/media/generated_images.py
"""AI 生成图片的落盘与查找。

generate_image 工具把生成的图片写入 ``data/generated_images/``（运行时数据，
不入 git），并返回一个 12 位十六进制 ID；回复文本中的
``[表情:gen:<id>]`` 标签由正常回复管线（pipeline/message_sender.py）
解析为该目录下的图片段发送。
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path

# 生成图片目录（相对项目根目录；运行时数据，不入库）
_BASE_DIR = Path("data/generated_images")

# 生成 ID 只允许 12 位小写十六进制，避免 .. 之类的路径穿越
_ID_RE = re.compile(r"^[0-9a-f]{12}$")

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


def save_generated_image(data: bytes, suffix: str = ".png") -> str:
    """保存图片字节并返回生成 ID。

    Args:
        data: 图片原始字节（调用方需已完成格式校验）。
        suffix: 文件后缀（``.png`` / ``.jpg`` / ``.webp``）。

    Returns:
        12 位十六进制生成 ID。
    """
    if suffix not in _ALLOWED_SUFFIXES:
        suffix = ".png"
    directory = _resolve_dir()
    gen_id = uuid.uuid4().hex[:12]
    (directory / f"{gen_id}{suffix}").write_bytes(data)
    _prune(directory)
    return gen_id


def get_generated_image_path(gen_id: str) -> Path | None:
    """按生成 ID 查找图片路径；不存在或 ID 非法时返回 None。"""
    if not _ID_RE.fullmatch(str(gen_id or "")):
        return None
    directory = _resolve_dir()
    for suffix in _ALLOWED_SUFFIXES:
        path = directory / f"{gen_id}{suffix}"
        if path.is_file():
            return path
    return None
