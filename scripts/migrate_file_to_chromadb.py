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

import argparse
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from memory.chroma_backend import ChromaMemoryBackend as ChromaMemoryService
from memory.file_utils import guess_importance, load_from_fts, load_from_raw_logs

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_LOG_DIR = PROJECT_ROOT / "data" / "raw_logs"
DB_PATH = PROJECT_ROOT / "data" / "memory_index.db"


async def migrate(dry_run: bool = False, batch_size: int = 50):
    """将文件记忆（raw_logs / FTS）迁移到 ChromaDB。

    数据来源优先 raw_logs，缺失时回退 FTS；按 batch_size 分批写入。

    Args:
        dry_run: 仅预览统计，不连接 ChromaDB
        batch_size: 每批写入条数
    """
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
        users = {r.get("user_id", "") for r in records if r.get("user_id")}
        convs = {r["conversation_id"] for r in records}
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
    # 确认 long_term_memory 集合已初始化，避免在空库上误导入
    collections = service._client.list_collections()
    if "long_term_memory" not in [c.name for c in collections]:
        print("❌ 未找到 'long_term_memory' 集合，请确认记忆库已初始化")
        sys.exit(1)

    total_imported = 0
    total_skipped = 0
    batch = []

    for _idx, rec in enumerate(records):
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
    """命令行入口：解析参数并执行迁移。"""
    parser = argparse.ArgumentParser(description="将文件记忆迁移到 ChromaDB")
    parser.add_argument("--dry-run", action="store_true", help="仅预览，不写入")
    parser.add_argument("--batch-size", type=int, default=50, help="每批写入条数（默认 50）")
    args = parser.parse_args()
    await migrate(args.dry_run, args.batch_size)


if __name__ == "__main__":
    asyncio.run(main())
