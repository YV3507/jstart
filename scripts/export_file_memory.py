#!/usr/bin/env python3
# scripts/export_file_memory.py
"""
从文件记忆后端（JSONL + SQLite FTS5）导出长期记忆为 JSONL 格式（用于模型微调或迁移）。
仅适用于 memory_backend="file" 的场景。

数据来源：
  - 优先读取原始日志 data/raw_logs/*.jsonl（保留完整对话时间线）
  - 回退到 FTS 索引 data/memory_index.db（不含 raw_logs 时）
  - 同时导出实体关系表 memory_entities / memory_relations（可选 --with-entities）

用法：
    python scripts/export_file_memory.py [输出文件路径]
    python scripts/export_file_memory.py --with-entities   # 同时导出实体关系
    python scripts/export_file_memory.py --dry-run         # 预览，不实际写入
"""

import argparse
import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.config_view import EntryConfig
from memory.file_utils import (
    build_export_lines,
    load_entities,
    load_from_fts,
    load_from_raw_logs,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_LOG_DIR = PROJECT_ROOT / "data" / "raw_logs"
DB_PATH = PROJECT_ROOT / "data" / "memory_index.db"


def export_memory(output_file: str = "file_memory_export.jsonl", with_entities: bool = False, dry_run: bool = False) -> None:
    """从文件记忆后端导出记忆为 JSONL。

    数据来源优先 data/raw_logs/*.jsonl，缺失时回退到 FTS 索引。

    Args:
        output_file: 输出 JSONL 文件路径
        with_entities: 是否同时导出实体关系（以 _meta 首行标注）
        dry_run: 仅预览统计，不写入文件
    """
    records = load_from_raw_logs(RAW_LOG_DIR)
    source = "raw_logs"
    if not records:
        records = load_from_fts(DB_PATH)
        source = "fts"
        print("⚠️  未找到原始日志文件，回退到 FTS 索引")

    if not records:
        print("没有找到任何记忆，导出文件为空。")
        if not dry_run:
            with open(output_file, "w", encoding="utf-8") as f:
                pass
            print(f"空文件已创建：{os.path.abspath(output_file)}")
        return

    sessions = defaultdict(list)
    for rec in records:
        conv_id = rec.get("conversation_id")
        if not conv_id:
            continue
        sessions[conv_id].append(rec)

    total_sessions = len(sessions)
    total_messages = sum(len(v) for v in sessions.values())
    print(f"数据来源：{source} | 共 {total_sessions} 个会话，{total_messages} 条消息")

    system_prompt = EntryConfig.from_global().system_prompt.strip()
    output_lines = build_export_lines(sessions, system_prompt)

    print(f"构建完成：{len(output_lines)} 个有效会话")

    if with_entities:
        entity_data = load_entities(DB_PATH)
        if entity_data["entities"] or entity_data["relations"]:
            output_lines.insert(0, json.dumps({
                "_meta": {"type": "entity_graph", "exported_at": datetime.now(timezone.utc).isoformat()},
                "entities": entity_data["entities"],
                "relations": entity_data["relations"],
            }, ensure_ascii=False))
            print(f"附加实体 {len(entity_data['entities'])} 个，关系 {len(entity_data['relations'])} 条")

    if dry_run:
        print("🧪 预览模式，未写入文件")
        return

    with open(output_file, "w", encoding="utf-8") as f:
        f.writelines(line + "\n" for line in output_lines)

    abs_path = os.path.abspath(output_file)
    print(f"成功导出到 {abs_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="从文件记忆后端导出记忆")
    parser.add_argument("output_file", nargs="?", default="file_memory_export.jsonl", help="输出文件路径")
    parser.add_argument("--with-entities", action="store_true", help="同时导出实体关系数据")
    parser.add_argument("--dry-run", action="store_true", help="仅预览，不写入")
    args = parser.parse_args()
    export_memory(args.output_file, args.with_entities, args.dry_run)
