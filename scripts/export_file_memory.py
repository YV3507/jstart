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

import json
import sys
import os
import argparse
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from collections import defaultdict

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.config_view import EntryConfig
from utils.infra.logger import logger


PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_LOG_DIR = PROJECT_ROOT / "data" / "raw_logs"
DB_PATH = PROJECT_ROOT / "data" / "memory_index.db"


def load_from_raw_logs(log_dir: Path) -> list:
    records = []
    for f in sorted(log_dir.glob("*.jsonl")):
        with open(f, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return records


def load_from_fts(db_path: Path) -> list:
    if not db_path.exists():
        return []
    conn = sqlite3.connect(str(db_path))
    cursor = conn.execute(
        "SELECT mf.conversation_id, mf.role, mf.content, mf.timestamp, mf.source_type, "
        "COALESCE(mm.user_id, ''), COALESCE(mm.user_name, '') "
        "FROM memory_fts mf "
        "LEFT JOIN memory_meta mm ON "
        "  mm.doc_id = (mf.conversation_id || '_' || CAST(CAST(mf.timestamp * 1000 AS INTEGER) AS TEXT) || '_' || mf.role) "
        "ORDER BY mf.timestamp"
    )
    rows = cursor.fetchall()
    conn.close()
    return [
        {"conversation_id": r[0], "role": r[1], "content": r[2],
         "timestamp": r[3], "type": r[4], "user_id": r[5], "user_name": r[6]}
        for r in rows
    ]


def load_entities(db_path: Path) -> dict:
    if not db_path.exists():
        return {"entities": [], "relations": []}
    conn = sqlite3.connect(str(db_path))
    cursor = conn.execute("SELECT name, entity_type, user_id, mention_count FROM memory_entities")
    entities = [{"name": r[0], "type": r[1], "user_id": r[2], "mention_count": r[3]} for r in cursor.fetchall()]
    cursor = conn.execute(
        "SELECT me1.name, mr.predicate, me2.name, mr.confidence "
        "FROM memory_relations mr "
        "JOIN memory_entities me1 ON mr.subject_id = me1.id "
        "JOIN memory_entities me2 ON mr.object_id = me2.id"
    )
    relations = [{"subject": r[0], "predicate": r[1], "object": r[2], "confidence": r[3]} for r in cursor.fetchall()]
    conn.close()
    return {"entities": entities, "relations": relations}


def export_memory(output_file: str = "file_memory_export.jsonl", with_entities: bool = False, dry_run: bool = False) -> None:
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

    output_lines = []
    system_prompt = EntryConfig.from_global().system_prompt.strip()

    for conv_id, messages in sorted(sessions.items()):
        messages.sort(key=lambda x: x.get("timestamp", 0))
        msgs = [{"role": "system", "content": system_prompt}]

        for msg in messages:
            role = msg["role"]
            content = msg["content"]
            mtype = msg.get("type", role)

            if role == "system":
                continue
            if mtype == "summary":
                role = "assistant"
            if role not in ("user", "assistant"):
                continue

            if role == "user" and msg.get("user_name"):
                msgs.append({"role": "user", "name": msg["user_name"], "content": content})
            else:
                msgs.append({"role": role, "content": content})

        if len(msgs) <= 1:
            continue
        output_lines.append(json.dumps({"messages": msgs}, ensure_ascii=False))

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
        for line in output_lines:
            f.write(line + "\n")

    abs_path = os.path.abspath(output_file)
    print(f"成功导出到 {abs_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="从文件记忆后端导出记忆")
    parser.add_argument("output_file", nargs="?", default="file_memory_export.jsonl", help="输出文件路径")
    parser.add_argument("--with-entities", action="store_true", help="同时导出实体关系数据")
    parser.add_argument("--dry-run", action="store_true", help="仅预览，不写入")
    args = parser.parse_args()
    export_memory(args.output_file, args.with_entities, args.dry_run)
