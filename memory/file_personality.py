# memory/file_personality.py
"""
人格文件生成与实体图谱提取（FilePersonalityMixin）

作为 FileMemoryBackend 的混入类，提供两项独立职责：
  1. 人格文件生成：定期从记忆记录汇总 core_facts.md + user_facts.md
  2. 实体与关系提取：调用 LLM 从摘要中抽取命名实体和语义关系
"""

import json
import os
import time
from collections import defaultdict
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from base.service_registry import Services
from memory.summary_utils import generate_narrative_summary
from utils.infra.logger import logger


def _extract_json(content: str) -> dict:
    """从 LLM 输出中提取 JSON 对象。

    兼容常见输出格式：
      - 纯 JSON：{"entities": [...]}
      - Markdown 代码块：```json\n{...}\n```
      - 带语言标记的代码块：```json ... ``` 或 ``` ... ```
      - 前后夹杂说明文字（取第一个 { 到最后一个 } 之间的内容）

    Raises:
        json.JSONDecodeError: 无法提取出合法的 JSON 对象
    """
    text = content.strip()
    # 去掉首尾的 ``` 围栏
    if text.startswith("```"):
        text = text.strip("`").strip()
    if text.startswith("json") and not text[4:5].isalnum():
        text = text[4:].strip()
    try:
        data = json.loads(text)
        if not isinstance(data, dict):
            raise json.JSONDecodeError("JSON 顶层不是对象", text, 0)
        return data
    except json.JSONDecodeError:
        # 退路：截取第一个 { 到最后一个 } 之间的内容再解析
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            data = json.loads(text[start : end + 1])
            if not isinstance(data, dict):
                raise json.JSONDecodeError("JSON 顶层不是对象", text, 0) from None
            return data
        raise


class FilePersonalityMixin:
    """人格文件生成与实体关系提取混入。"""
    if TYPE_CHECKING:
        _cfg: Any
        _personality_dir: Any
        _recent_facts: dict[str, list[str]]
        _facts_lock: Any
        def _get_cfg(self) -> Any: ...
        async def _get_conn(self) -> Any: ...
    async def _update_personality_file(self, all_records: list[dict], retention_days: int = 90):
        """汇总记忆记录生成 core_facts.md 与 user_facts.md（记录量大时追加叙事摘要）。"""
        self._personality_dir.mkdir(parents=True, exist_ok=True)

        now = time.time()
        if retention_days > 0:
            cutoff = now - retention_days * 86400
            all_records = [r for r in all_records if r.get("timestamp", 0) >= cutoff]

        has_recent = bool(self._recent_facts)
        if not all_records and not has_recent:
            logger.debug("人格文件：无活跃记录，跳过更新")
            return

        if not all_records and has_recent:
            logger.debug("人格文件：仅更新近期发现事实")
            now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
            user_facts = f"# 用户事实\n\n> 自动整理生成 · {now_iso}\n\n"
            for uid, facts in sorted(self._recent_facts.items()):
                user_facts += f"## 用户 {uid}\n"
                user_facts += "- 近期发现:\n"
                for f in facts:
                    user_facts += f"  - {f}\n"
                user_facts += "\n"
            user_tmp = self._personality_dir / "user_facts.md.tmp"
            user_tmp.write_text(user_facts, encoding="utf-8")
            os.replace(str(user_tmp), str(self._personality_dir / "user_facts.md"))
            recent_count = len(self._recent_facts)
            async with self._facts_lock:
                self._recent_facts.clear()
            facts_json = self._personality_dir / "recent_facts.json"
            if facts_json.exists():
                facts_json.unlink()
            logger.debug(f"人格文件已更新: user_facts.md (仅 {recent_count} 个用户的事实)")
            return

        stats = defaultdict(lambda: {"count": 0, "user_ids": set(), "time_range": [float("inf"), 0]})
        total = len(all_records)
        for rec in all_records:
            conv_id = rec["conversation_id"]
            stats[conv_id]["count"] += 1
            uid = rec.get("user_id", "")
            if uid:
                stats[conv_id]["user_ids"].add(uid)
            ts = rec.get("timestamp", 0)
            stats[conv_id]["time_range"][0] = min(stats[conv_id]["time_range"][0], ts)
            stats[conv_id]["time_range"][1] = max(stats[conv_id]["time_range"][1], ts)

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
        retention_note = f"\n> 仅展示近 {retention_days} 天的活跃记录\n" if retention_days > 0 else ""
        core_facts = (
            f"# 核心人格事实\n\n"
            f"> 自动整理生成 · {now_iso}{retention_note}"
            f"\n## 概览\n\n"
            f"- 总消息数: {total}\n"
            f"- 总会话数: {len(stats)}\n\n"
            f"## 会话分布\n\n"
            f"| 会话 | 消息数 | 用户 | 时间跨度 |\n"
            f"|------|--------|------|----------|\n"
        )
        for conv_id, s in sorted(stats.items(), key=lambda x: x[1]["time_range"][1], reverse=True):
            users = ", ".join(s["user_ids"]) if s["user_ids"] else "(未知)"
            ts_start = s["time_range"][0]
            ts_end = s["time_range"][1]
            time_start = datetime.fromtimestamp(ts_start, tz=timezone.utc).strftime("%Y-%m-%d") if ts_start != float("inf") else "?"
            time_end = datetime.fromtimestamp(ts_end, tz=timezone.utc).strftime("%Y-%m-%d") if ts_end != 0 else "?"
            core_facts += f"| {conv_id[:32]} | {s['count']} | {users} | {time_start} ~ {time_end} |\n"

        core_facts += "\n## 对话样例片段\n\n```\n"
        for msg in sample_messages:
            core_facts += f"{msg}\n"
        core_facts += "```\n"

        core_tmp = self._personality_dir / "core_facts.md.tmp"
        core_tmp.write_text(core_facts, encoding="utf-8")
        os.replace(str(core_tmp), str(self._personality_dir / "core_facts.md"))

        user_groups = defaultdict(list)
        for rec in all_records:
            uid = rec.get("user_id", "")
            if uid:
                user_groups[uid].append(rec)

        user_facts = f"# 用户事实\n\n> 自动整理生成 · {now_iso}\n\n"
        for uid, records in sorted(user_groups.items()):
            sample = [r["content"][:150] for r in records[-5:] if r.get("content")]
            user_facts += f"## 用户 {uid}\n"
            user_facts += f"- 消息数: {len(records)}\n"
            for msg in sample:
                user_facts += f"- {msg}\n"
            recent = self._recent_facts.get(uid, [])
            if recent:
                user_facts += "- 近期发现:\n"
                for f in recent:
                    user_facts += f"  - {f}\n"
            user_facts += "\n"

        user_tmp = self._personality_dir / "user_facts.md.tmp"
        user_tmp.write_text(user_facts, encoding="utf-8")
        os.replace(str(user_tmp), str(self._personality_dir / "user_facts.md"))
        async with self._facts_lock:
            self._recent_facts.clear()
        facts_json = self._personality_dir / "recent_facts.json"
        if facts_json.exists():
            facts_json.unlink()
        logger.debug(f"人格文件已更新: core_facts.md ({total} 条记录) + user_facts.md ({len(user_groups)} 个用户)")

        if total > 10:
            try:
                user_names = []
                for uid, recs in sorted(user_groups.items(), key=lambda x: len(x[1]), reverse=True):
                    name = recs[-1].get("user_name", "") or uid
                    user_names.append(f"{name}({len(recs)}条)")
                users_str = ", ".join(user_names[:5])
                samples_str = "\n".join(m for m in sample_messages[:10])
                cfg = self._get_cfg()
                persona_text = getattr(cfg, "system_prompt", "") or ""
                narrative = await generate_narrative_summary(
                    total=total,
                    conversations=len(stats),
                    users=users_str,
                    samples=samples_str,
                    persona=persona_text,
                    cfg=cfg,
                )
                if narrative:
                    core_file = self._personality_dir / "core_facts.md"
                    existing = core_file.read_text(encoding="utf-8")
                    updated = existing + f"\n\n## 小叽的记忆\n\n{narrative}\n"
                    core_tmp = self._personality_dir / "core_facts.md.tmp"
                    core_tmp.write_text(updated, encoding="utf-8")
                    os.replace(str(core_tmp), str(core_file))
                    logger.debug("叙事摘要已追加到 core_facts.md")
            except Exception as e:
                logger.error(f"生成叙事摘要失败: {e}")

    async def _extract_entities_from_summary(self, summary_text: str, conversation_id: str) -> None:
        """调用 LLM 从摘要中提取实体与关系并写入图谱表（受配置开关控制）。"""
        if not summary_text:
            return
        cfg = self._get_cfg()
        if not cfg.memory_entity_extraction_enable:
            return
        # 模板的 JSON 示例含字面花括号，str.format 会把 "entities" 误解析为字段名
        # 抛 KeyError（曾导致整个会话摘要事务被回滚），改用 replace 规避花括号冲突
        prompt = cfg.memory_entity_extraction_prompt.replace("{text}", summary_text)
        try:
            llm_service = Services.require_llm()
            content = await llm_service.call(
                model=cfg.memory_summary_model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.1,
                max_tokens=500,
            )
            if not content:
                return
            data = _extract_json(content)
            conn = await self._get_conn()
            now = time.time()
            for ent in data.get("entities", []):
                name = ent.get("name", "").strip()
                etype = ent.get("type", "concept").strip()
                if not name:
                    continue
                await conn.execute(
                    "INSERT OR IGNORE INTO memory_entities(name, entity_type, conversation_id, first_seen, last_seen) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (name, etype, conversation_id, now, now),
                )
                cursor = await conn.execute(
                    "SELECT id FROM memory_entities WHERE name=? AND entity_type=? AND conversation_id=?",
                    (name, etype, conversation_id),
                )
                row = await cursor.fetchone()
                if row:
                    eid = row[0]
                    await conn.execute(
                        "UPDATE memory_entities SET mention_count=mention_count+1, last_seen=? WHERE id=?",
                        (now, eid),
                    )
            for rel in data.get("relations", []):
                subj_name = rel.get("subject", "").strip()
                pred = rel.get("predicate", "").strip()
                obj_name = rel.get("object", "").strip()
                if not subj_name or not pred or not obj_name:
                    continue
                subj_type = "person"
                obj_type = "concept"
                for ent in data.get("entities", []):
                    if ent.get("name", "").strip() == subj_name:
                        subj_type = ent.get("type", "person")
                    if ent.get("name", "").strip() == obj_name:
                        obj_type = ent.get("type", "concept")
                for name, etype in [(subj_name, subj_type), (obj_name, obj_type)]:
                    await conn.execute(
                        "INSERT OR IGNORE INTO memory_entities(name, entity_type, conversation_id, first_seen, last_seen) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (name, etype, conversation_id, now, now),
                    )
                cursor = await conn.execute(
                    "SELECT id FROM memory_entities WHERE name=? AND entity_type=? AND conversation_id=?",
                    (subj_name, subj_type, conversation_id),
                )
                subj_row = await cursor.fetchone()
                cursor = await conn.execute(
                    "SELECT id FROM memory_entities WHERE name=? AND entity_type=? AND conversation_id=?",
                    (obj_name, obj_type, conversation_id),
                )
                obj_row = await cursor.fetchone()
                if subj_row and obj_row:
                    await conn.execute(
                        "INSERT INTO memory_relations(subject_id, predicate, object_id, timestamp, conversation_id) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (subj_row[0], pred, obj_row[0], now, conversation_id),
                    )
            await conn.commit()
            logger.debug(f"实体提取完成: {len(data.get('entities', []))} 实体, {len(data.get('relations', []))} 关系")
        except (json.JSONDecodeError, KeyError) as e:
            logger.debug(f"LLM 实体提取输出格式异常: {e}")
        except Exception as e:
            logger.error(f"实体提取失败: {e}")

    async def search_by_entity(self, query: str, conversation_id: str = "", top_k: int = 5) -> list[str]:
        """按实体名模糊检索关联关系，返回 "主语 谓词 宾语" 文本行。"""
        try:
            conn = await self._get_conn()
            cursor = await conn.execute(
                "SELECT id, name FROM memory_entities WHERE name LIKE ? LIMIT 5",
                (f"%{query}%",),
            )
            entity_rows = await cursor.fetchall()
            if not entity_rows:
                return []
            eids = [r[0] for r in entity_rows]
            placeholders = ",".join("?" for _ in eids)
            cursor = await conn.execute(
                f"SELECT DISTINCT me2.name, mr.predicate, me.name, mr.confidence "
                f"FROM memory_relations mr "
                f"JOIN memory_entities me ON mr.object_id=me.id "
                f"JOIN memory_entities me2 ON mr.subject_id=me2.id "
                f"WHERE mr.subject_id IN ({placeholders}) OR mr.object_id IN ({placeholders}) "
                f"ORDER BY mr.confidence DESC LIMIT ?",
                eids + eids + [top_k],
            )
            rel_rows = await cursor.fetchall()
            if not rel_rows:
                return []
            result_lines = []
            for subj, pred, obj, _conf in rel_rows:
                result_lines.append(f"{subj} {pred} {obj}")
            return result_lines or []
        except Exception as e:
            logger.error(f"实体检索失败: {e}")
            return []
