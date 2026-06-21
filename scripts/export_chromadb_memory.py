#!/usr/bin/env python3
# scripts/export_chromadb_memory.py
"""
从 ChromaDB 后端导出长期记忆为 JSONL 格式（用于模型微调或迁移）。
仅适用于 memory_backend="chromadb" 的场景。

使用方法：
    python scripts/export_chromadb_memory.py [输出文件路径]
    python scripts/export_chromadb_memory.py --dry-run   # 预览，不实际写入

注意：需要 ChromaDB 服务（localhost:8000）正在运行。
"""

import json
import sys
import os
import argparse
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.config_view import EntryConfig
from memory.chroma_backend import ChromaMemoryBackend as ChromaMemoryService
from utils.infra.logger import logger


def export_memory(output_file: str = "memory_export.jsonl", dry_run: bool = False) -> None:
    try:
        memory_service = ChromaMemoryService("")
    except RuntimeError as e:
        print(f"❌ 无法连接到 ChromaDB 服务：{e}")
        print("请确保 Docker 容器正在运行：sudo systemctl start jstart-chromadb")
        sys.exit(1)

    all_data = memory_service.export_all()
    if not all_data:
        print("没有找到任何记忆，导出文件为空。")
        if not dry_run:
            with open(output_file, "w", encoding="utf-8") as f:
                pass
            print(f"空文件已创建：{os.path.abspath(output_file)}")
        return

    sessions = defaultdict(list)
    for item in all_data:
        meta = item["metadata"]
        conv_id = meta.get("conversation_id")
        if conv_id is None:
            print(f"警告：记录 {item['id']} 缺少 conversation_id，跳过")
            continue
        sessions[conv_id].append({
            "id": item["id"],
            "content": item["content"],
            "role": meta.get("role", "unknown"),
            "type": meta.get("type", "message"),
            "timestamp": meta.get("timestamp", 0),
            "user_id": meta.get("user_id"),
            "user_name": meta.get("user_name"),
        })

    total_sessions = len(sessions)
    total_messages = sum(len(v) for v in sessions.values())
    print(f"共找到 {total_sessions} 个会话，{total_messages} 条消息。")

    output_lines = []
    for conv_id, messages in sessions.items():
        messages.sort(key=lambda x: x["timestamp"])
        msgs = [{"role": "system", "content": EntryConfig.from_global().system_prompt.strip()}]

        for msg in messages:
            role = msg["role"]
            content = msg["content"]
            if msg["type"] == "summary":
                role = "assistant"
            if role not in ("user", "assistant"):
                continue

            if role == "user" and msg.get("user_name"):
                msgs.append({
                    "role": "user",
                    "name": msg["user_name"],
                    "content": content,
                })
            else:
                msgs.append({"role": role, "content": content})

        if len(msgs) <= 1:
            continue
        output_lines.append(json.dumps({"messages": msgs}, ensure_ascii=False))

    print(f"构建完成：{len(output_lines)} 个有效会话")

    if dry_run:
        print("🧪 预览模式，未写入文件")
        return

    with open(output_file, "w", encoding="utf-8") as f:
        for line in output_lines:
            f.write(line + "\n")

    abs_path = os.path.abspath(output_file)
    print(f"成功导出到 {abs_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="从 ChromaDB 导出记忆")
    parser.add_argument("output_file", nargs="?", default="memory_export.jsonl", help="输出文件路径")
    parser.add_argument("--dry-run", action="store_true", help="仅预览，不写入")
    args = parser.parse_args()
    export_memory(args.output_file, args.dry_run)
