# utils/text/tool_result_store.py
"""工具结果落盘存储：写入、回读与保留期清理。

Agent 卸载超长工具结果时，把原文写入
`data/tool-results/{conversation_id}/{tool_call_id}.json`，聊天上下文里只保留预览与路径。

历史实现只有写入路径：没有回读入口，也没有任何清理逻辑——磁盘随对话量线性增长，
且工具结果明文长期滞留。本模块收敛三件事：

- `write_result`：唯一写入入口（AgentCompactionMixin 委托到此），顺带按节流触发 prune
- `read_result`：唯一回读入口（`read_tool_result` 工具使用），带路径越界防护
- `prune`：按保留期 + 总容量上限清理，写入时按节流自动触发
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any

from utils.infra.logger import logger

# 上下文中的占位标记；出现它说明该结果已被卸载到本地文件
OFFLOADED_MARKER = "【工具结果已卸载到本地文件】"

# 默认落盘根目录（相对当前工作目录）
DEFAULT_BASE_DIR = Path("data/tool-results")

# 保留期：超过该天数的结果文件在 prune 时删除
DEFAULT_RETENTION_DAYS = 7.0

# 总容量上限：保留期内的文件总量超过该值时，从最旧的开始删除
DEFAULT_MAX_TOTAL_BYTES = 200 * 1024 * 1024

# prune 节流间隔（秒）：避免每次写入都全目录扫描
PRUNE_MIN_INTERVAL_SECONDS = 3600.0

_UNSAFE_CHARS = re.compile(r"[^0-9A-Za-z_.:-]")

_prune_lock = threading.Lock()
_last_prune_at = 0.0


def base_dir(base: Path | str | None = None) -> Path:
    """返回落盘根目录的绝对路径。

    Args:
        base: 显式根目录（测试注入）；None 表示使用 DEFAULT_BASE_DIR。

    Returns:
        绝对路径（不保证已存在）。
    """
    root = Path(base) if base is not None else DEFAULT_BASE_DIR
    if not root.is_absolute():
        root = Path.cwd() / root
    return root


def _safe_component(name: str) -> str:
    """把对话/调用 ID 收敛成安全的单层路径片段，阻断路径穿越。"""
    return _UNSAFE_CHARS.sub("_", str(name)).strip("._") or "_"


def conversation_dir(conversation_id: str, base: Path | str | None = None) -> Path:
    """返回某个对话的结果目录（不创建）。"""
    return base_dir(base) / _safe_component(conversation_id)


def _is_within(child: Path, parent: Path) -> bool:
    """判断 child 是否位于 parent 之内（解析符号链接/相对路径之后）。"""
    try:
        child.resolve().relative_to(parent.resolve())
    except (ValueError, OSError):
        return False
    return True


def write_result(
    content: str,
    tool_call_id: str,
    conversation_id: str,
    base: Path | str | None = None,
) -> Path:
    """把一个工具结果落盘为 JSON 文件。

    Args:
        content: 原始工具结果全文。
        tool_call_id: 工具调用 ID（作为文件名）。
        conversation_id: 对话 ID（作为子目录）。
        base: 显式根目录（测试注入）。

    Returns:
        已写入的文件路径。

    Raises:
        OSError: 目录创建或写入失败，由调用方决定降级策略。
    """
    store_dir = conversation_dir(conversation_id, base)
    store_dir.mkdir(parents=True, exist_ok=True)
    file_path = store_dir / f"{_safe_component(tool_call_id)}.json"
    payload = {
        "content": content,
        "tool_call_id": tool_call_id,
        "conversation_id": conversation_id,
        "timestamp": time.time(),
    }
    with open(file_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    maybe_prune(base=base)
    return file_path


def read_result(path: str | Path, base: Path | str | None = None) -> str:
    """读回一个已卸载的工具结果全文。

    Args:
        path: 落盘路径（通常是预览消息里给出的路径）。
        base: 允许的根目录，超出该目录的路径一律拒绝。

    Returns:
        原始结果全文。

    Raises:
        ValueError: 路径越界或文件内容不合法。
        FileNotFoundError: 文件不存在。
    """
    target = Path(path)
    root = base_dir(base)
    if not _is_within(target, root):
        raise ValueError(f"路径不在工具结果目录内，已拒绝: {path}")
    if target.suffix != ".json":
        raise ValueError(f"只允许读取 .json 结果文件: {path}")
    if not target.is_file():
        raise FileNotFoundError(f"工具结果文件不存在（可能已过期清理）: {path}")

    with open(target, encoding="utf-8") as f:
        payload: Any = json.load(f)
    content = payload.get("content") if isinstance(payload, dict) else None
    if not isinstance(content, str):
        raise ValueError(f"工具结果文件格式不合法: {path}")
    return content


def prune(
    base: Path | str | None = None,
    retention_days: float = DEFAULT_RETENTION_DAYS,
    max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
    now: float | None = None,
) -> dict[str, int]:
    """清理过期的工具结果文件。

    先按保留期删除，再在总量超限时从最旧的开始删除，直到回到上限内。

    Args:
        base: 显式根目录（测试注入）。
        retention_days: 保留天数。
        max_total_bytes: 保留期内文件总量上限（字节）。
        now: 当前时间戳（测试注入）。

    Returns:
        统计信息：removed / freed_bytes / remaining_files / remaining_bytes。
    """
    root = base_dir(base)
    stats = {"removed": 0, "freed_bytes": 0, "remaining_files": 0, "remaining_bytes": 0}
    if not root.is_dir():
        return stats

    current = time.time() if now is None else now
    deadline = current - retention_days * 86400.0

    entries: list[tuple[float, int, Path]] = []
    for path in root.glob("*/*.json"):
        try:
            st = path.stat()
        except OSError:
            continue
        if st.st_mtime < deadline and _unlink(path, st.st_size, stats):
            continue
        entries.append((st.st_mtime, st.st_size, path))

    total = sum(size for _, size, _ in entries)
    for _mtime, size, path in sorted(entries):
        if total <= max_total_bytes:
            break
        if _unlink(path, size, stats):
            total -= size

    entries = [entry for entry in entries if _exists(entry[2])]
    stats["remaining_files"] = len(entries)
    stats["remaining_bytes"] = sum(size for _mtime, size, _path in entries)
    if stats["removed"]:
        logger.info(
            f"工具结果清理: 删除 {stats['removed']} 个文件, "
            f"释放 {stats['freed_bytes']} 字节, 剩余 {stats['remaining_files']} 个"
        )
    return stats


def _exists(path: Path) -> bool:
    """pathlib.exists 的容错包装（权限异常按不存在处理）。"""
    try:
        return path.exists()
    except OSError:
        return False


def _unlink(path: Path, size: int, stats: dict[str, int]) -> bool:
    """删除单个文件并累计统计；失败只记录 debug。"""
    try:
        path.unlink()
    except OSError as exc:
        logger.debug(f"工具结果清理失败: {path} ({exc})")
        return False
    stats["removed"] += 1
    stats["freed_bytes"] += size
    return True


def maybe_prune(
    base: Path | str | None = None,
    retention_days: float = DEFAULT_RETENTION_DAYS,
    max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
) -> dict[str, int] | None:
    """按节流间隔触发一次 prune；未到间隔时直接返回 None。"""
    global _last_prune_at
    now = time.time()
    with _prune_lock:
        if now - _last_prune_at < PRUNE_MIN_INTERVAL_SECONDS:
            return None
        _last_prune_at = now
    try:
        return prune(base=base, retention_days=retention_days, max_total_bytes=max_total_bytes)
    except OSError as exc:
        logger.warning(f"工具结果清理异常: {exc}")
        return None
