#!/usr/bin/env python3
# scripts/migrate_file_to_chromadb.py
"""
将文件记忆方案（JSONL + SQLite FTS5）中的长期记忆迁移到 ChromaDB。

数据来源：
  - data/raw_logs/*.jsonl（原始对话日志）
  - data/memory_index.db（FTS 索引，作为 raw_logs 缺失时的回退）

用法：
    python scripts/migrate_file_to_chromadb.py
    python scripts/migrate_file_to_chromadb.py --dry-run
    python scripts/migrate_file_to_chromadb.py --batch-size 50

要求：
    - ChromaDB 容器正在运行（localhost:8000）
    - 虚拟环境已激活，依赖已安装
"""

import json
import sys
import os
import argparse
import asyncio
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from memory.chroma_backend import ChromaMemoryBackend as ChromaMemoryService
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
    import sqlite3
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


def guess_importance(content: str, role: str) -> float:
    if role != "user" or not content:
        return 0.0
    if any(kw in content for kw in ["我叫", "我是", "我的名字", "我是做", "我是学"]):
        return 0.8
    if any(kw in content for kw in ["我喜欢", "我不喜欢", "我讨厌", "我很喜欢", "我最爱"]):
        return 0.7
    if any(kw in content for kw in ["我住在", "我来自", "我在", "我今年", "我生日"]):
        return 0.7
    if len(content) > 100:
        return 0.5
    return 0.0


async def migrate(dry_run: bool = False, batch_size: int = 50):
    records = load_from_raw_logs(RAW_LOG_DIR)
    source = "raw_logs"
    if not records:
        records = load_from_fts(DB_PATH)
        source = "fts"
        print("⚠️  未找到原始日志文件，回退到 FTS 索引")

    if not records:
        print("没有找到任何记忆，无数据可迁移。")
        return

    print(f"数据来源：{source} | 共读取 {len(records)} 条记录")

    if dry_run:
        users = set(r.get("user_id", "") for r in records if r.get("user_id"))
        convs = set(r["conversation_id"] for r in records)
        print(f"🧪 预览模式：{len(convs)} 个会话，{len(users)} 个用户，{len(records)} 条消息")
        print("   未连接 ChromaDB，未写入任何数据")
        return

    try:
        service = ChromaMemoryService("")
        print("✅ 已连接到 ChromaDB 服务")
    except RuntimeError as e:
        print(f"❌ 无法连接 ChromaDB 服务: {e}")
        print("请先启动容器：sudo systemctl start jstart-chromadb")
        sys.exit(1)

    assert service._client is not None
    collections = service._client.list_collections()
    if "long_term_memory" not in [c.name for c in collections]:
        print("❌ 未找到 'long_term_memory' 集合，请确认记忆库已初始化")
        sys.exit(1)

    total_imported = 0
    total_skipped = 0
    batch = []

    for idx, rec in enumerate(records):
        role = rec.get("role", "")
        content = rec.get("content", "")
        conversation_id = rec.get("conversation_id", "")

        if not content or not content.strip():
            total_skipped += 1
            continue
        if role == "system":
            total_skipped += 1
            continue

        importance = guess_importance(content, role)
        metadata = {
            "user_id": rec.get("user_id", ""),
            "user_name": rec.get("user_name", ""),
            "timestamp": rec.get("timestamp", time.time()),
            "type": rec.get("type", role),
            "importance": importance,
            "source": "file_migration",
        }

        batch.append((conversation_id, role, content, metadata))

        if len(batch) >= batch_size:
            for cid, rl, ct, meta in batch:
                try:
                    await service.add(conversation_id=cid, role=rl, content=ct, metadata=meta)
                    total_imported += 1
                except Exception as e:
                    print(f"  ❌ 导入失败: {ct[:30]}...: {e}")
                    total_skipped += 1
            batch = []
            await asyncio.sleep(0.1)
            print(f"  进度：已导入 {total_imported} 条...")

    for cid, rl, ct, meta in batch:
        try:
            await service.add(conversation_id=cid, role=rl, content=ct, metadata=meta)
            total_imported += 1
        except Exception as e:
            print(f"  ❌ 导入失败: {ct[:30]}...: {e}")
            total_skipped += 1

    print(f"\n🎉 迁移完成！成功 {total_imported} 条，跳过 {total_skipped} 条")
    print("切换到 ChromaDB 后端：echo 'MEMORY_BACKEND=chromadb' >> .env")


async def main():
    parser = argparse.ArgumentParser(description="将文件记忆迁移到 ChromaDB")
    parser.add_argument("--dry-run", action="store_true", help="仅预览，不写入")
    parser.add_argument("--batch-size", type=int, default=50, help="每批写入条数（默认 50）")
    args = parser.parse_args()
    await migrate(args.dry_run, args.batch_size)


if __name__ == "__main__":
    asyncio.run(main())
