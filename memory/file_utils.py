# memory/file_utils.py
"""
文件记忆通用工具函数

包含不依赖具体类实例的纯函数工具集：
  - expand_query()            : jieba 分词查询扩展
  - cjk_relevance_boost()     : 中文字符重叠度评分
  - guess_importance()        : 基于关键词的内容重要性估算
  - extract_facts()           : 基于正则的用户事实提取
  - iso_week()                : 当前 UTC 周键（原始日志分片）
  - load_from_raw_logs()      : 读取 raw_logs 原始对话日志
  - load_from_fts()           : 读取 SQLite FTS 索引记录
  - load_entities()           : 读取实体关系表
  - init_file_backend()       : 初始化文件记忆后端建表
  - build_export_lines()      : 会话记录组装为微调格式 JSONL 行

scripts/ 下的记忆管理脚本（导出/导入/迁移）复用本模块作为公共对外接口，
脚本之间互不依赖。
"""

import json
import re
import sqlite3
import warnings
from datetime import datetime, timezone
from pathlib import Path

import jieba

_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]")

_HAS_JEBA = False
_HAS_JEBA_IMPORT: bool
# jieba 的 _compat.py 使用已弃用的 pkg_resources，屏蔽该警告
# 上游 jieba 长期未修复此问题，故在导入时抑制
with warnings.catch_warnings():
    warnings.filterwarnings("ignore", message="pkg_resources is deprecated")
    try:
        import jieba
        _HAS_JEBA = True
        _HAS_JEBA_IMPORT = True
    except ImportError:
        _HAS_JEBA_IMPORT = False


if _HAS_JEBA:
    import logging
    logging.getLogger("jieba").setLevel(logging.ERROR)


# ── SQLite 写库语句（file_backend / file_maintenance 共享） ──────────
# memory_fts / memory_meta 的插入语句在多处重复，收敛为公共常量，
# 保证列清单与占位符数量一致（新增列时只需修改此处）。
FTS_INSERT_SQL = (
    "INSERT INTO memory_fts(conversation_id, role, content, timestamp, source_type) "
    "VALUES (?, ?, ?, ?, ?)"
)
META_INSERT_SQL = (
    "INSERT OR IGNORE INTO memory_meta("
    "doc_id, conversation_id, role, source_type, timestamp, "
    "user_id, user_name, importance) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
)

# ── SQLite 建表语句（scripts 导入/迁移脚本复用） ────────────────────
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


def has_cjk(text: str) -> bool:
    """判断文本是否包含 CJK（中日韩统一表意）字符。"""
    return bool(_CJK_RE.search(text))


def expand_query(query: str, enabled: bool) -> str:
    """jieba 分词查询扩展：追加 2 字以上词元以增强 FTS 召回。"""
    if not enabled or not has_cjk(query):
        return query
    if not _HAS_JEBA:
        return query
    words = jieba.lcut(query, cut_all=False)
    expanded = set()
    for w in words:
        w = w.strip()
        if len(w) >= 2 and has_cjk(w):
            expanded.add(w)
    if not expanded:
        return query
    result_parts = [query]
    for w in sorted(expanded, key=len, reverse=True):
        if w not in query:
            result_parts.append(w)
    return " ".join(result_parts)


_NEGATION_WORDS = {"不", "没", "别", "不要", "不喜欢"}


def _extract_phrases(text: str) -> list[str]:
    """提取所有2字以上连续CJK子串"""
    if not text:
        return []
    phrases: list[str] = []
    i = 0
    while i < len(text):
        if _CJK_RE.match(text[i]):
            j = i
            while j < len(text) and _CJK_RE.match(text[j]):
                j += 1
            if j - i >= 2:
                block = text[i:j]
                for start in range(len(block)):
                    for end in range(start + 2, len(block) + 1):
                        phrases.append(block[start:end])
            i = j
        else:
            i += 1
    return phrases


def cjk_relevance_boost(query: str, content: str) -> float:
    """CJK 相关性加分：字符重叠度 + 短语匹配 − 否定词惩罚，钳制在 [0, 0.5]。"""
    if not query or not content:
        return 0.0
    query_chars = set(_CJK_RE.findall(query))
    content_chars = set(_CJK_RE.findall(content))
    if not query_chars:
        return 0.0

    # 1. 字符重叠度（原逻辑）
    intersection = query_chars & content_chars
    overlap_ratio = len(intersection) / len(query_chars)
    score = overlap_ratio * 0.3

    # 2. 连续多字短语匹配加分
    query_phrases = set(_extract_phrases(query))
    content_phrases = set(_extract_phrases(content))
    matched_phrases = query_phrases & content_phrases
    score += len(matched_phrases) * 0.1

    # 3. 否定词惩罚
    for neg in _NEGATION_WORDS:
        if neg in query and neg not in content:
            score -= 0.2
            break

    # 4. 钳制在 [0.0, 0.5] 范围
    return max(0.0, min(0.5, score))


def guess_importance(content: str, role: str) -> float:
    """基于关键词与消息长度估算用户消息的重要性评分（0~0.8）。"""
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


def extract_facts(content: str) -> list:
    """基于正则从用户消息中提取事实（自我介绍/偏好/位置等类别）。"""
    facts = []
    patterns = [
        (r"(?:我)?(?:叫|是|的名字(?:是|叫))\s*(.+?)(?:，|。|$|\,)", "自我介绍"),
        (r"(?:我)?(?:喜欢|不喜欢|讨厌|爱|恨)\s*(.+?)(?:，|。|$|\,)", "偏好"),
        (r"(?:我)?(?:住在|来自|在)\s*(.+?)(?:，|。|$|\,)", "位置"),
        (r"(?:我)?(?:今年|生日|出生)\s*(.+?)(?:，|。|$|\,)", "个人信息"),
        (r"(?:我是|我是一名|我从事)\s*(.+?)(?:，|。|$|\,)", "职业"),
    ]
    for pattern, category in patterns:
        matches = re.findall(pattern, content)
        for m in matches:
            fact = f"[{category}] {m.strip()}"
            if fact not in facts:
                facts.append(fact)
    return facts


# ── 数据读取与导出（scripts 导出/迁移脚本复用） ────────────────────

def iso_week() -> str:
    """当前 UTC 周键（如 '2026-W33'），用于原始日志分片。"""
    now = datetime.now(timezone.utc)
    iso = now.isocalendar()
    return f"{iso[0]}-W{iso[1]:02d}"


def load_from_raw_logs(log_dir: Path) -> list:
    """逐行读取 data/raw_logs/*.jsonl，跳过空行与损坏行。"""
    records = []
    for f in sorted(log_dir.glob("*.jsonl")):
        with open(f, encoding="utf-8") as fh:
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
    """从 SQLite FTS 索引读取记忆记录（raw_logs 缺失时的回退源）。"""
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
    """读取实体关系表 memory_entities / memory_relations（仅导出时使用）。"""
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


def init_file_backend(db_path: Path, log_dir: Path) -> sqlite3.Connection:
    """初始化文件记忆后端（raw_logs 目录 + SQLite FTS 索引），返回连接。"""
    log_dir.mkdir(parents=True, exist_ok=True)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.executescript(FTS_TABLE_SQL + META_TABLE_SQL + META_INDEX_SQL)
    conn.commit()
    return conn


def build_export_lines(sessions: dict, system_prompt: str) -> list:
    """将会话记录分组转换为模型微调格式的 JSONL 行。

    统一两个导出脚本的组装逻辑：system_prompt 注入 → summary 转 assistant
    → 过滤非 user/assistant → 有效消息数 <=1 的会话跳过。
    """
    output_lines = []
    for _conv_id, messages in sorted(sessions.items()):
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
    return output_lines
