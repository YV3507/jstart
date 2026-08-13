#!/usr/bin/env python3
# scripts/inspect_oni_message.py
"""
OniChat 消息格式检查脚本

使用方法：
  1. 部署到服务器上，机器人收到 oniChat 消息后会自动 dump 结构到 debug_dump.json
  2. 运行此脚本分析 debug_dump.json：
     python scripts/inspect_oni_message.py

分析内容：
  - 顶层字段列表
  - 搜索 inlineKeyboardElement 及所在路径
  - 提取所有按钮 data/url 字段及对应 label
  - 输出可用于 _extract_urls_from_raw 的提取路径建议
"""

import json
import os
import sys


def find_key_paths(data, target_key, path=""):
    """递归查找 target_key 的所有路径"""
    results = []
    if isinstance(data, dict):
        for k, v in data.items():
            cur = f"{path}.{k}" if path else k
            if k == target_key:
                results.append((cur, v))
            results.extend(find_key_paths(v, target_key, cur))
    elif isinstance(data, list):
        for i, item in enumerate(data):
            cur = f"{path}[{i}]"
            results.extend(find_key_paths(item, target_key, cur))
    return results


def find_keys_at_level(data, target_key, max_depth=3, path="", depth=0):
    """在指定深度内查找某个 key"""
    results = []
    if depth > max_depth:
        return results
    if isinstance(data, dict):
        for k, v in data.items():
            cur = f"{path}.{k}" if path else k
            if k == target_key:
                results.append((cur, v))
            results.extend(find_keys_at_level(v, target_key, max_depth, cur, depth + 1))
    elif isinstance(data, list):
        for i, item in enumerate(data):
            cur = f"{path}[{i}]"
            results.extend(find_keys_at_level(item, target_key, max_depth, cur, depth + 1))
    return results


def main():
    """分析 debug_dump.json：输出顶层字段，并给出 inlineKeyboardElement / elements / message / raw 的提取路径建议。"""
    # 查找 debug_dump.json
    script_dir = os.path.dirname(os.path.abspath(__file__))
    project_dir = os.path.dirname(script_dir)
    dump_path = os.path.join(project_dir, "debug_dump.json")

    if not os.path.exists(dump_path):
        print(f"❌ 未找到 {dump_path}")
        print("请先确保机器人收到一次 oniChat 消息后重试")
        sys.exit(1)

    print(f"📄 分析文件: {dump_path}")
    with open(dump_path, encoding="utf-8") as f:
        data = json.load(f)

    # 1. 顶层字段
    print(f"\n{'='*60}")
    print("📋 顶层字段列表")
    print(f"{'='*60}")
    for k, v in data.items():
        vtype = type(v).__name__
        preview = ""
        if isinstance(v, str) and len(v) > 80:
            preview = f" = {v[:80]}..."
        elif isinstance(v, str):
            preview = f" = {v}"
        elif isinstance(v, list):
            preview = f" (len={len(v)})"
        elif isinstance(v, dict):
            preview = f" (keys={list(v.keys())[:5]})"
        print(f"  {k}: {vtype}{preview}")

    # 2. 搜索 inlineKeyboardElement
    print(f"\n{'='*60}")
    print("🔍 搜索 inlineKeyboardElement")
    print(f"{'='*60}")
    results = find_key_paths(data, "inlineKeyboardElement")
    if results:
        for path, val in results:
            rows = val.get("rows", [])
            btn_count = sum(len(row.get("buttons", [])) for row in rows)
            print(f"  ✅ 找到路径: {path}")
            print(f"     按钮行数: {len(rows)}，按钮总数: {btn_count}")
            for ri, row in enumerate(rows):
                for bi, btn in enumerate(row.get("buttons", [])):
                    label = btn.get("label", "")
                    url = btn.get("data", "")
                    print(f"     [{ri}][{bi}] label={label!r}, data={url!r}")
    else:
        print("  ❌ 未找到 inlineKeyboardElement")

    # 3. 搜索 elements 数组
    print(f"\n{'='*60}")
    print("🔍 搜索 elements 数组（NapCat 扩展字段）")
    print(f"{'='*60}")
    elem_results = find_keys_at_level(data, "elements", max_depth=4)
    if elem_results:
        for path, val in elem_results:
            print(f"  ✅ 找到路径: {path} (len={len(val)})")
            for i, elem in enumerate(val):
                if isinstance(elem, dict):
                    keys = list(elem.keys())
                    print(f"    [{i}] keys: {keys}")
                    # 检查是否有 inlineKeyboardElement
                    if "inlineKeyboardElement" in elem:
                        kb = elem["inlineKeyboardElement"]
                        print("         🔘 包含 inlineKeyboardElement!")
                        for ri, row in enumerate(kb.get("rows", [])):
                            for bi, btn in enumerate(row.get("buttons", [])):
                                print(f"           [{ri}][{bi}] {btn.get('label')} -> {btn.get('data')}")
    else:
        print("  ❌ 未找到 elements 数组")

    # 4. 搜索 message 消息段
    print(f"\n{'='*60}")
    print("🔍 搜索 message 消息段")
    print(f"{'='*60}")
    msg_results = find_keys_at_level(data, "message", max_depth=2)
    if msg_results:
        for path, val in msg_results:
            print(f"  ✅ 找到路径: {path} (len={len(val)})")
            for i, seg in enumerate(val):
                if isinstance(seg, dict):
                    seg_type = seg.get("type", "?")
                    seg_data = seg.get("data", {})
                    print(f"    [{i}] type={seg_type}, data={json.dumps(seg_data, ensure_ascii=False)[:100]}")
    else:
        print("  ❌ 未找到 message")

    # 5. 搜索 raw 字段（兼容性）
    print(f"\n{'='*60}")
    print("🔍 搜索 raw 字段")
    print(f"{'='*60}")
    raw_results = find_keys_at_level(data, "raw", max_depth=2)
    if raw_results:
        for path, val in raw_results:
            if isinstance(val, dict):
                print(f"  ✅ 找到路径: {path}, keys={list(val.keys())[:10]}")
                # 检查 elements
                if "elements" in val:
                    print(f"     包含 elements (len={len(val['elements'])})")
                    for i, elem in enumerate(val["elements"]):
                        if isinstance(elem, dict) and "inlineKeyboardElement" in elem:
                            kb = elem["inlineKeyboardElement"]
                            print(f"       ✅ [{i}] 包含 inlineKeyboardElement!")
                            for ri, row in enumerate(kb.get("rows", [])):
                                for bi, btn in enumerate(row.get("buttons", [])):
                                    print(f"           [{ri}][{bi}] {btn.get('label')} -> {btn.get('data')}")
            else:
                print(f"  ⚠️  路径: {path}, 类型: {type(val).__name__}")
    else:
        print("  ❌ 未找到 raw")

    # 6. 总结与建议
    print(f"\n{'='*60}")
    print("💡 提取建议")
    print(f"{'='*60}")
    if results:
        path, val = results[0]
        print(f"  直接路径: _get_event_dict(event)[{path}]")
        print("  即可提取按钮 URL")
    else:
        print("  ⚠️  未找到 inlineKeyboardElement，检查以下几项：")
        print("  1. NapCat 是否配置为输出扩展字段")
        print("  2. OneBot 版本是否为 V11")
        print("  3. 消息是否为 oniChat 回复")

    print("\n✅ 分析完成")


if __name__ == "__main__":
    main()
