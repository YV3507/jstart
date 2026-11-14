"""工具结果存储与回读工具的单元测试。"""

from __future__ import annotations

import asyncio
import json
import time
from typing import TYPE_CHECKING

import pytest

from core.tools.read_tool_result import ReadToolResultTool
from utils.text import tool_result_store as store

if TYPE_CHECKING:
    from pathlib import Path


def _write(base: Path, content: str = "hello world", cid: str = "conv_1", call: str = "call_1") -> Path:
    return store.write_result(content, call, cid, base=base)


def test_write_and_read_roundtrip(tmp_path: Path) -> None:
    path = _write(tmp_path)
    assert path.exists()
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["content"] == "hello world"
    assert payload["tool_call_id"] == "call_1"
    assert payload["conversation_id"] == "conv_1"
    assert store.read_result(path, base=tmp_path) == "hello world"


def test_read_rejects_path_outside_base(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        store.read_result(outside, base=tmp_path)


def test_read_rejects_non_json(tmp_path: Path) -> None:
    plain = tmp_path / "note.txt"
    plain.write_text("x", encoding="utf-8")
    with pytest.raises(ValueError):
        store.read_result(plain, base=tmp_path)


def test_read_missing_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        store.read_result(tmp_path / "conv_1" / "nope.json", base=tmp_path)


def test_prune_removes_expired(tmp_path: Path) -> None:
    old = _write(tmp_path, cid="conv_old", call="old")
    fresh = _write(tmp_path, cid="conv_new", call="new")
    expired = time.time() - 40 * 86400
    old.touch()
    import os

    os.utime(old, (expired, expired))
    stats = store.prune(base=tmp_path, retention_days=7)
    assert stats["removed"] == 1
    assert not old.exists()
    assert fresh.exists()


def test_prune_enforces_total_size(tmp_path: Path) -> None:
    first = _write(tmp_path, content="a" * 100, cid="c1", call="1")
    second = _write(tmp_path, content="b" * 100, cid="c2", call="2")
    import os

    for idx, path in enumerate((first, second)):
        stamp = time.time() - (100 - idx * 10)
        os.utime(path, (stamp, stamp))
    stats = store.prune(base=tmp_path, retention_days=365, max_total_bytes=1)
    assert stats["removed"] == 2
    assert stats["remaining_files"] == 0


def test_safe_component_blocks_traversal() -> None:
    assert "/" not in store._safe_component("../../etc/passwd")
    assert ".." not in store._safe_component("..")


def test_read_tool_returns_content(tmp_path: Path) -> None:
    path = _write(tmp_path, content="X" * 50)
    tool = ReadToolResultTool(base=tmp_path)
    out = asyncio.run(tool.execute(path=str(path)))
    assert out == "X" * 50


def test_read_tool_truncates(tmp_path: Path) -> None:
    path = _write(tmp_path, content="Y" * 500)
    tool = ReadToolResultTool(base=tmp_path)
    out = asyncio.run(tool.execute(path=str(path), max_chars=10))
    assert out.startswith("Y" * 10)
    assert "已截断" in out


def test_read_tool_rejects_outside_base(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside_tool_result.json"
    outside.write_text('{"content": "x"}', encoding="utf-8")
    tool = ReadToolResultTool(base=tmp_path)
    out = asyncio.run(tool.execute(path=str(outside)))
    assert out.startswith("读取失败")


def test_read_tool_reports_error_for_missing() -> None:
    tool = ReadToolResultTool()
    out = asyncio.run(tool.execute(path="data/tool-results/none/none.json"))
    assert out.startswith("读取失败")
