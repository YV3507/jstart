#!/usr/bin/env python3
# scripts/import_memory.py
"""
将导出的记忆 JSONL 文件导入到指定记忆后端。

支持导入的格式：
  - export_chromadb_memory.py 导出的文件（JSONL，每行 {"messages": [...]}）
  - export_file_memory.py 导出的文件（同上格式）
  - 首行包含 {"_meta": {"type": "entity_graph"}} 时可导入实体关系

支持导入到的后端：
  - file（默认）：写入 raw_logs + FTS 索引
  - chromadb：写入 ChromaDB 向量库

用法：
    python scripts/import_memory.py <输入文件.jsonl> [--backend file|chromadb]
    python scripts/import_memory.py <输入文件.jsonl> --dry-run
    python scripts/import_memory.py <输入文件.jsonl> --backend chromadb --batch-size 30
"""

import json
import sys
import os
import argparse
import asyncio
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from utils.infra.logger import logger


PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_LOG_DIR = PROJECT_ROOT / "data" / "raw_logs"
DB_PATH = PROJECT_ROOT / "data" / "memory_index.db"


# ==================== 文件后端导入 ====================

def _init_file_backend():
    RAW_LOG_DIR.mkdir(parents=True, exist_ok=True)
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.executescript("""
        CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(
            conversation_id, role, content, timestamp, source_type,
            tokenize='unicode61'
        );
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
        CREATE INDEX IF NOT EXISTS idx_meta_conv ON memory_meta(conversation_id);
        CREATE INDEX IF NOT EXISTS idx_meta_type ON memory_meta(source_type);
        CREATE INDEX IF NOT EXISTS idx_meta_time ON memory_meta(timestamp);
    """)
    conn.commit()
    return conn


def _iso_week() -> str:
    now = datetime.now(timezone.utc)
    iso = now.isocalendar()
    return f"{iso[0]}-W{iso[1]:02d}"


def _log_path(log_dir: Path, week_key: Optional[str] = None) -> Path:
    log_dir.mkdir(parents=True, exist_ok=True)
    return log_dir / f"{week_key or _iso_week()}.jsonl"


def _guess_importance(content: str, role: str) -> float:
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


def _write_to_file_backend(conn: sqlite3.Connection, conversation_id: str, role: str, content: str,
                            user_id: str = "", user_name: str = "", msg_type: str = "message",
                            timestamp: Optional[float] = None):
    if timestamp is None:
        timestamp = time.time()
    record = {
        "timestamp": timestamp,
        "role": role,
        "content": content,
        "conversation_id": conversation_id,
        "user_id": user_id,
        "user_name": user_name,
        "type": msg_type,
        "source": "import_memory",
        "imported_at": datetime.now(timezone.utc).isoformat(),
    }
    log_file = _log_path(RAW_LOG_DIR)
    with open(log_file, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")

    importance = _guess_importance(content, role)
    conn.execute(
        "INSERT INTO memory_fts(conversation_id, role, content, timestamp, source_type) "
        "VALUES (?, ?, ?, ?, ?)",
        (conversation_id, role, content, timestamp, msg_type),
    )
    doc_id = f"{conversation_id}_{int(timestamp * 1000)}_{role}"
    conn.execute(
        "INSERT OR IGNORE INTO memory_meta(doc_id, conversation_id, role, source_type, timestamp, "
        "user_id, user_name, importance) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (doc_id, conversation_id, role, msg_type, timestamp, user_id, user_name, importance),
    )
    conn.commit()


# ==================== ChromaDB 后端导入 ====================

async def _write_to_chromadb(service, conversation_id: str, role: str, content: str,
                              user_id: str = "", user_name: str = "", msg_type: str = "message",
                              timestamp: Optional[float] = None):
    if timestamp is None:
        timestamp = time.time()
    importance = _guess_importance(content, role)
    await service.add(
        conversation_id=conversation_id,
        role=role,
        content=content,
        metadata={
            "user_id": user_id,
            "user_name": user_name,
            "timestamp": timestamp,
            "type": msg_type,
            "importance": importance,
            "source": "import_memory",
        },
    )


# ==================== 主流程 ====================

def load_export_file(file_path: str) -> list:
    sessions = []
    with open(file_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as e:
                print(f"⚠️  跳过无效行: {line[:60]}... 错误: {e}")
                continue

            if "_meta" in obj:
                if obj["_meta"].get("type") == "entity_graph":
                    print(f"📦 跳过实体图谱元数据行（导入时不处理实体关系）")
                continue

            if "messages" in obj:
                sessions.append(obj["messages"])
            else:
                sessions.append([obj])
    return sessions


def import_to_file(conversations: list, dry_run: bool = False):
    conn = _init_file_backend() if not dry_run else None
    total_imported = 0
    total_skipped = 0

    for conv_idx, messages in enumerate(conversations):
        conv_id = f"imported_conv_{conv_idx}"
        for msg in messages:
            role = msg.get("role", "")
            content = msg.get("content", "")
            name = msg.get("name", "")

            if role == "system":
                total_skipped += 1
                continue
            if not content or not content.strip():
                total_skipped += 1
                continue

            if dry_run:
                print(f"  🧪 [{role}] {content[:50]}...")
                total_imported += 1
                continue

            user_id = ""
            user_name = name if role == "user" else ""
            _write_to_file_backend(conn, conv_id, role, content, user_id=user_id, user_name=user_name)  # type: ignore[arg-type]
            total_imported += 1

    if dry_run:
        print(f"\n🧪 预览模式：将导入 {total_imported} 条消息，跳过 {total_skipped} 条")
    else:
        conn.close()  # type: ignore[union-attr]
        print(f"\n✅ 导入到文件后端完成：{total_imported} 条，跳过 {total_skipped} 条")


async def import_to_chromadb(conversations: list, dry_run: bool = False, batch_size: int = 50):
    if dry_run:
        total = sum(len(msgs) for msgs in conversations)
        skipped = sum(1 for msgs in conversations for m in msgs if m.get("role") == "system" or not m.get("content", "").strip())
        print(f"\n🧪 预览模式：将导入约 {total - skipped} 条消息到 ChromaDB")
        return

    try:
        from memory.chroma_backend import ChromaMemoryBackend as ChromaMemoryService
        service = ChromaMemoryService("")
        print("✅ 已连接到 ChromaDB 服务")
    except RuntimeError as e:
        print(f"❌ 无法连接 ChromaDB 服务: {e}")
        print("请先启动容器：sudo systemctl start jstart-chromadb")
        sys.exit(1)
    except ImportError:
        print("❌ ChromaDB 依赖未安装，无法导入到 chromadb 后端")
        print("请安装：pip install chromadb")
        sys.exit(1)

    total_imported = 0
    total_skipped = 0
    batch = []

    for conv_idx, messages in enumerate(conversations):
        conv_id = f"imported_conv_{conv_idx}"
        for msg in messages:
            role = msg.get("role", "")
            content = msg.get("content", "")
            name = msg.get("name", "")

            if role == "system":
                total_skipped += 1
                continue
            if not content or not content.strip():
                total_skipped += 1
                continue

            user_name = name if role == "user" else ""
            metadata = {
                "user_id": "",
                "user_name": user_name,
                "timestamp": time.time(),
                "type": role,
                "source": "import_memory",
            }
            batch.append((conv_id, role, content, metadata))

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

    for cid, rl, ct, meta in batch:
        try:
            await service.add(conversation_id=cid, role=rl, content=ct, metadata=meta)
            total_imported += 1
        except Exception as e:
            print(f"  ❌ 导入失败: {ct[:30]}...: {e}")
            total_skipped += 1

    print(f"\n✅ 导入到 ChromaDB 完成：{total_imported} 条，跳过 {total_skipped} 条")


async def main():
    parser = argparse.ArgumentParser(description="通用记忆导入工具")
    parser.add_argument("input_file", help="导出的 JSONL 文件路径")
    parser.add_argument("--backend", choices=["file", "chromadb"], default="file",
                        help="目标记忆后端（默认 file）")
    parser.add_argument("--dry-run", action="store_true", help="仅预览，不写入")
    parser.add_argument("--batch-size", type=int, default=50, help="ChromaDB 批量写入数（默认 50）")
    args = parser.parse_args()

    if not os.path.exists(args.input_file):
        print(f"❌ 文件不存在: {args.input_file}")
        sys.exit(1)

    print(f"📂 读取文件: {args.input_file}")
    conversations = load_export_file(args.input_file)
    if not conversations:
        print("没有找到有效的对话数据。")
        return
    print(f"   找到 {len(conversations)} 个会话")

    print(f"🔧 目标后端: {args.backend}")
    if args.backend == "file":
        import_to_file(conversations, args.dry_run)
    else:
        await import_to_chromadb(conversations, args.dry_run, args.batch_size)


if __name__ == "__main__":
    asyncio.run(main())
