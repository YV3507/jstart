#!/usr/bin/env python3
# scripts/migrate_chromadb_to_file.py
"""
将 ChromaDB 中的长期记忆迁移到文件记忆方案（JSONL + SQLite FTS）。

数据分流逻辑：
  - user/assistant 消息  → raw_logs/*.jsonl（对话历史）
  - summary 摘要        → SQLite FTS 索引（仅检索，不入日志）
  - image 图片描述      → raw_logs/*.jsonl + SQLite FTS 索引

用法：
    python scripts/migrate_chromadb_to_file.py
    python scripts/migrate_chromadb_to_file.py --dry-run
    python scripts/migrate_chromadb_to_file.py --raw-only   # 只导出原始日志，不建索引

要求：
    - ChromaDB 容器正在运行（localhost:8000）
    - 虚拟环境已激活，依赖已安装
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

from memory.chroma_backend import ChromaMemoryBackend as ChromaMemoryService
from utils.infra.logger import logger


# ==================== 路径常量 ====================

PROJECT_ROOT = Path(__file__).resolve().parent.parent

RAW_LOG_DIR = PROJECT_ROOT / "data" / "raw_logs"
DB_PATH = PROJECT_ROOT / "data" / "memory_index.db"
PERSONALITY_DIR = PROJECT_ROOT / "data" / "personality"
CHECKPOINT_FILE = PROJECT_ROOT / "data" / ".migrate_checkpoint"

FTS_TABLE_SQL = """
CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(
    conversation_id,
    role,
    content,
    timestamp,
    source_type,
    tokenize='unicode61'
);
"""

META_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS memory_meta (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id TEXT UNIQUE NOT NULL,
    conversation_id TEXT NOT NULL,
    role TEXT NOT NULL,
    source_type TEXT NOT NULL DEFAULT 'message',
    timestamp REAL NOT NULL,
    user_id TEXT DEFAULT '',
    user_name TEXT DEFAULT '',
    importance REAL DEFAULT 0,
    access_count INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now'))
);
"""

META_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS idx_meta_conv ON memory_meta(conversation_id);
CREATE INDEX IF NOT EXISTS idx_meta_type ON memory_meta(source_type);
CREATE INDEX IF NOT EXISTS idx_meta_time ON memory_meta(timestamp);
"""


# ==================== 目标数据构建 ====================

def get_iso_week() -> str:
    now = datetime.now(timezone.utc)
    iso = now.isocalendar()
    return f"{iso[0]}-W{iso[1]:02d}"


def build_record(conversation_id: str, role: str, content: str, metadata: dict) -> dict:
    return {
        "timestamp": metadata.get("timestamp", time.time()),
        "role": role,
        "content": content,
        "conversation_id": conversation_id,
        "user_id": metadata.get("user_id", ""),
        "user_name": metadata.get("user_name", ""),
        "type": metadata.get("type", role),
        "source": "chromadb_migration",
        "migrated_at": datetime.now(timezone.utc).isoformat(),
    }


# ==================== 写入目标 ====================

def init_fts(db_path: Path):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute(FTS_TABLE_SQL)
    conn.execute(META_TABLE_SQL)
    for stmt in META_INDEX_SQL.split(";"):
        s = stmt.strip()
        if s:
            conn.execute(s)
    conn.commit()
    return conn


def write_raw_log(records: list, log_dir: Path, week_key: str):
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / f"{week_key}.jsonl"
    with open(log_file, "a", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return log_file


def write_fts(conn: sqlite3.Connection, records: list):
    cursor = conn.cursor()
    for rec in records:
        cursor.execute(
            "INSERT OR IGNORE INTO memory_fts(conversation_id, role, content, timestamp, source_type) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                rec["conversation_id"],
                rec["role"],
                rec["content"],
                rec["timestamp"],
                rec.get("type", rec["role"]),
            ),
        )
        cursor.execute(
            "INSERT OR IGNORE INTO memory_meta(doc_id, conversation_id, role, source_type, timestamp, user_id, user_name) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                f"{rec['conversation_id']}_{int(rec['timestamp'] * 1000)}_{rec['role']}",
                rec["conversation_id"],
                rec["role"],
                rec.get("type", rec["role"]),
                rec["timestamp"],
                rec.get("user_id", ""),
                rec.get("user_name", ""),
            ),
        )
    conn.commit()


def save_personality_files(personality_dir: Path, all_records: list, retention_days: int = 0):
    personality_dir.mkdir(parents=True, exist_ok=True)

    if retention_days > 0:
        cutoff = time.time() - retention_days * 86400
        all_records = [r for r in all_records if r.get("timestamp", 0) >= cutoff]

    if not all_records:
        print("  ⚠️  无活跃记录，跳过人格文件生成")
        return 0, 0

    stats = defaultdict(lambda: {"count": 0, "user_ids": set(), "time_range": [float("inf"), 0]})
    total = 0
    for rec in all_records:
        conv_id = rec["conversation_id"]
        stats[conv_id]["count"] += 1
        uid = rec.get("user_id", "")
        if uid:
            stats[conv_id]["user_ids"].add(str(uid))
        ts = rec.get("timestamp", 0)
        if ts < stats[conv_id]["time_range"][0]:
            stats[conv_id]["time_range"][0] = ts
        if ts > stats[conv_id]["time_range"][1]:
            stats[conv_id]["time_range"][1] = ts
        total += 1

    max_sample = 20
    sample_messages = []
    for rec in all_records:
        if len(sample_messages) >= max_sample:
            break
        if rec.get("role") in ("user", "assistant"):
            content = rec.get("content", "")
            if content:
                sample_messages.append(f"[{rec['role']}] {content[:200]}")

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    core_facts = f"""# 核心人格事实

> 由 ChromaDB 数据迁移生成 · {now_iso}

## 迁移概览

- 总消息数: {total}
- 总会话数: {len(stats)}
- 数据来源: ChromaDB 长期记忆库

## 会话分布

| 会话 | 消息数 | 用户 | 时间跨度 |
|------|--------|------|----------|
"""
    for conv_id, s in sorted(stats.items(), key=lambda x: x[1]["time_range"][1], reverse=True):
        users = ", ".join(s["user_ids"]) if s["user_ids"] else "(未知)"
        time_start = datetime.fromtimestamp(s["time_range"][0], tz=timezone.utc).strftime("%Y-%m-%d") if s["time_range"][0] != float("inf") else "?"
        time_end = datetime.fromtimestamp(s["time_range"][1], tz=timezone.utc).strftime("%Y-%m-%d") if s["time_range"][1] != 0 else "?"
        core_facts += f"| {conv_id[:32]} | {s['count']} | {users} | {time_start} ~ {time_end} |\n"

    core_facts += f"""
## 对话样例片段

```
"""
    for msg in sample_messages:
        core_facts += f"{msg}\n"
    core_facts += "```\n"

    (personality_dir / "core_facts.md").write_text(core_facts, encoding="utf-8")

    user_facts = "# 用户相关事实\n\n> 由 ChromaDB 数据迁移生成\n\n"
    user_records = [r for r in all_records if r.get("user_id")]
    user_groups = defaultdict(list)
    for r in user_records:
        uid = str(r.get("user_id", ""))
        user_groups[uid].append(r)

    for uid, records in sorted(user_groups.items()):
        user_facts += f"## 用户 {uid}\n\n"
        user_facts += f"- 相关消息数: {len(records)}\n"
        user_names = set(r.get("user_name", "") for r in records
                         if r.get("role") == "user" and r.get("user_name"))
        if user_names:
            user_facts += f"- 曾用昵称: {', '.join(user_names)}\n"

        user_messages = [r for r in records if r.get("role") == "user"]
        if user_messages:
            user_facts += "- 最近消息片段:\n"
            for r in user_messages[-5:]:
                content = r.get("content", "")[:150]
                if content:
                    user_facts += f"  - {content}\n"
        user_facts += "\n"

    (personality_dir / "user_facts.md").write_text(user_facts, encoding="utf-8")

    return len(stats), total


# ==================== 断点续传 ====================

def save_checkpoint(count: int):
    CHECKPOINT_FILE.parent.mkdir(parents=True, exist_ok=True)
    CHECKPOINT_FILE.write_text(
        json.dumps({
            "migrated_count": count,
            "timestamp": time.time(),
            "date": datetime.now(timezone.utc).isoformat(),
        }),
        encoding="utf-8",
    )


def load_checkpoint() -> int:
    if CHECKPOINT_FILE.exists():
        try:
            data = json.loads(CHECKPOINT_FILE.read_text(encoding="utf-8"))
            return data.get("migrated_count", 0)
        except (json.JSONDecodeError, KeyError):
            pass
    return 0


# ==================== 主流程 ====================

def migrate(dry_run: bool = False, raw_only: bool = False):
    print("=" * 60)
    print("  ChromaDB → 文件记忆 迁移工具")
    print("=" * 60)

    if dry_run:
        print("  🧪 DRY RUN 模式：仅预览，不写入任何数据\n")

    # 1. 连接 ChromaDB
    print("\n[1/5] 连接 ChromaDB 服务...")
    try:
        memory_service = ChromaMemoryService("")
        print("  ✅ 已连接到 ChromaDB")
    except RuntimeError as e:
        print(f"  ❌ 无法连接 ChromaDB: {e}")
        print(f"     请确保容器正在运行：sudo systemctl start jstart-chromadb")
        sys.exit(1)

    # 2. 导出全部数据
    print("\n[2/5] 导出 ChromaDB 数据...")
    all_data = memory_service.export_all()
    if not all_data:
        print("  ⚠️  没有找到任何记忆，无需迁移")
        return

    # 按类型分流
    raw_records = []
    fts_records = []
    type_counts = defaultdict(int)

    for item in all_data:
        meta = item["metadata"]
        conv_id = meta.get("conversation_id", "unknown")
        role = meta.get("role", "unknown")
        content = item.get("content", "")
        record_type = meta.get("type", role)

        if not content or not content.strip():
            type_counts["skipped_empty"] += 1
            continue

        if record_type == "summary":
            rec = build_record(conv_id, "assistant", content, meta)
            rec["type"] = "summary"
            fts_records.append(rec)
            type_counts["summary"] += 1
        elif record_type == "image":
            rec = build_record(conv_id, "user", content, meta)
            rec["type"] = "image"
            raw_records.append(rec)
            fts_records.append(rec)
            type_counts["image"] += 1
        elif role in ("user", "assistant"):
            rec = build_record(conv_id, role, content, meta)
            rec["type"] = "message"
            raw_records.append(rec)
            fts_records.append(rec)
            type_counts[role] += 1
        else:
            type_counts["skipped_unknown"] += 1

    total_raw = len(raw_records)
    total_fts = len(fts_records)
    total_all = total_raw + type_counts["summary"]

    print(f"  ┌──────────────────────┬─────────┐")
    print(f"  │ 类型                  │ 数量     │")
    print(f"  ├──────────────────────┼─────────┤")
    for k in ("user", "assistant", "summary", "image", "skipped_empty", "skipped_unknown"):
        v = type_counts.get(k, 0)
        if v > 0:
            label = {"user": "用户消息", "assistant": "助手回复", "summary": "摘要合并",
                     "image": "图片描述", "skipped_empty": "跳过(空内容)", "skipped_unknown": "跳过(未知类型)"}
            print(f"  │ {label.get(k, k):<20} │ {v:>7} │")
    print(f"  ├──────────────────────┼─────────┤")
    print(f"  │ {'写入日志':<20} │ {total_raw:>7} │")
    print(f"  │ {'写入索引':<20} │ {total_fts:>7} │")
    print(f"  │ {'总计(有效)':<20} │ {total_all:>7} │")
    print(f"  └──────────────────────┴─────────┘")

    if dry_run:
        print("\n  🧪 DRY RUN 完成，未写入任何数据")
        return

    # 3. 初始化 FTS 索引
    print("\n[3/5] 初始化 SQLite FTS 索引...")
    conn = init_fts(DB_PATH)
    print(f"  ✅ FTS 数据库: {DB_PATH}")

    # 4. 写入原始对话日志（仅 message/image 类型，不包括 summary）
    print("\n[4/5] 写入原始对话日志...")
    if raw_records:
        week_key = get_iso_week()
        log_file = write_raw_log(raw_records, RAW_LOG_DIR, week_key)
        record_count = len(raw_records)
        file_size = os.path.getsize(log_file) if log_file.exists() else 0
        print(f"  ✅ 已写入 {record_count} 条记录到 {log_file}")
        print(f"     (文件大小: {file_size / 1024:.1f} KB)")
    else:
        print("  ⚠️  无原始日志需要写入")

    # 5. 写入 FTS 索引 + 人格文件
    if not raw_only and fts_records:
        print("\n[5/5] 写入 FTS 全文索引...")
        write_fts(conn, fts_records)
        cursor = conn.execute("SELECT COUNT(*) FROM memory_fts")
        fts_count = cursor.fetchone()[0]
        print(f"  ✅ FTS 索引共 {fts_count} 条记录")

        print("\n  └─ 生成人格事实文件...")
        conv_count, msg_count = save_personality_files(PERSONALITY_DIR, fts_records)
        print(f"     ✅ 已生成 {conv_count} 个会话、{msg_count} 条消息的人格预览")
        print(f"     📄 {PERSONALITY_DIR / 'core_facts.md'}")
        print(f"     📄 {PERSONALITY_DIR / 'user_facts.md'}")
    elif raw_only:
        print("\n[5/5] 跳过（--raw-only 模式，未写入索引）")

    conn.close()

    # 保存断点
    save_checkpoint(total_all)

    print("\n" + "=" * 60)
    print("  ✅ 迁移完成！")
    print("=" * 60)
    print(f"\n  输出目录:")
    print(f"    📁 {RAW_LOG_DIR}/        - 原始对话日志")
    print(f"    📁 {DB_PATH}             - SQLite FTS 索引")
    print(f"    📁 {PERSONALITY_DIR}/    - 人格事实文件")
    print(f"\n  数据量: {total_raw} 条日志 + {total_fts} 条索引 = {total_all} 条有效记录")


def main():
    parser = argparse.ArgumentParser(
        description="将 ChromaDB 长期记忆迁移到文件记忆方案",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
使用示例:
  python scripts/migrate_chromadb_to_file.py
  python scripts/migrate_chromadb_to_file.py --dry-run
  python scripts/migrate_chromadb_to_file.py --raw-only
        """,
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="仅预览数据分布，不实际写入",
    )
    parser.add_argument(
        "--raw-only",
        action="store_true",
        help="只导出原始对话日志，跳过 FTS 索引构建和人格文件生成",
    )
    args = parser.parse_args()

    migrate(dry_run=args.dry_run, raw_only=args.raw_only)


if __name__ == "__main__":
    main()
