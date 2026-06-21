# 文件记忆方案

替代 ChromaDB 向量的轻量级本地记忆方案，解决容器内存受限下的 OOM 问题。

| 指标 | 值 |
|------|-----|
| 常驻内存 | <10MB |
| 存储路径延迟 | O(1) 文件追加 |
| 检索延迟 | 毫米级（SQLite FTS5） |
| 外部依赖 | 无 |

---

## 一、数据架构

```
data/
├── raw_logs/                      # 原始对话日志（按 ISO 周分文件）
│   ├── 2026-W22.jsonl
│   └── 2026-W23.jsonl
├── memory_index.db                # SQLite 全文索引
│   ├── memory_fts (FTS5)          # 全文搜索引擎
│   ├── memory_meta                # 元数据（doc_id, importance, access_count）
│   ├── memory_entities            # 实体表（person | location | preference...）
│   └── memory_relations           # 关系表（subject → predicate → object）
└── personality/                   # 人格记忆文件
    ├── core_facts.md              # 核心人格事实（会话概览 + 叙事摘要）
    ├── user_facts.md              # 用户相关事实（按用户分组）
    └── recent_facts.json          # 即时事实持久化缓冲
```

### 三层存储

| 层级 | 内容 | 更新时机 |
|------|------|---------|
| 原始日志 | 完整消息 JSONL，按周分片，O(1) 追加 | 每轮对话即时写入 |
| 检索索引 | SQLite FTS5 全文索引 + 元数据 | 每轮对话即时写入 |
| 人格记忆 | core_facts.md（全局画像）+ user_facts.md（用户画像）+ _recent_facts 内存缓冲 | 即时提取 + 每小时重写 |

### 关键数据流

**写入流**：`add(conv_id, role, content, metadata)` 依次执行：
1. JSONL 日志追加写（O(1)，使用 aiofiles）
2. FTS5 索引写入（aiosqlite）
3. 元数据写入（importance 由规则匹配生成，0.0~1.0）
4. 事实提取：从用户消息中提取身份、偏好等事实 → `_recent_facts` 缓冲（同时持久化到 JSON 文件）

**检索流**：`search(conv_id, query, top_k)` 三级退避：
1. FTS5 MATCH 搜索 → 排序评分 → 返回 top_k
2. LIKE 模糊搜索（退避，仅 enhanced_search 启用时）
3. 时间倒序 SELECT（最终退避）

排序公式（各权重通过 `memory_rank_weight_*` 配置）：
```
score = w_time × exp(-0.1 × age_days) + w_importance × importance
      + w_access × log(1 + access_count) + role_bonus + cjk_boost
```

**后台摘要循环**（默认每小时）：
1. 查询过期消息 → LLM 生成摘要 → 写入 FTS（source_type='summary'）
2. 实体提取（entities + relations）→ 写入 SQLite
3. 重写人格文件（core_facts.md + user_facts.md）→ 原子写入（.tmp → os.replace）
4. 将 `_recent_facts` 缓冲持久化到 user_facts.md → 清空缓冲
5. SQLite 维护（PRAGMA optimize）

## 二、增强检索

| 特性 | 说明 | 配置 |
|------|------|------|
| jieba 分词扩展 | FTS5 查询自动扩展词组，提升中文召回 | `FILE_MEMORY_ENHANCED_SEARCH=True` |
| 查询改写 | LLM 生成同义查询变体 | `FILE_MEMORY_QUERY_REWRITE_ENABLE=True` |
| 多路召回 | 多个 top_k 值分别检索后合并去重 | `RAG_ENABLE_MULTI_RECALL=True` |
| Rerank 重排序 | DashScope Rerank API 语义重排 | `RAG_ENABLE_RERANK=True` |

## 三、人格记忆系统

人格记忆是文件记忆方案（`MEMORY_BACKEND=file`）的独有特性。

| 层级 | 载体 | 内容 | 生命周期 |
|------|------|------|----------|
| 持久全局 | `core_facts.md` | 会话数、消息量、会话分布、对话样例、叙事摘要 | 每次对话读取，每小时重写 |
| 持久用户 | `user_facts.md` | 用户昵称变化、历史消息片段、发现的事实 | 仅该用户对话时读取，每小时重写 |
| 内存即时 | `_recent_facts` | 本轮对话中提取的用户事实 | 对话时即时写入，每轮读取时合并 |

人格文件通过 LLM 生成叙事性记忆总结（注入完整角色设定），`core_facts.md` 中包含有温度的 `## 记忆` 章节，而非干巴巴的统计数据。

## 四、配置项

| 配置项 | 默认值 | 说明 |
|--------|--------|------|
| `FILE_MEMORY_ENHANCED_SEARCH` | True | 启用 jieba 增强搜索 |
| `FILE_MEMORY_FTS_FETCH_CANDIDATES` | 20 | FTS5 首次召回候选数 |
| `FILE_MEMORY_AUTO_BACKUP` | True | 自动备份开关 |
| `FILE_MEMORY_BACKUP_INTERVAL` | 86400 | 备份间隔（秒） |
| `FILE_MEMORY_LOG_RETENTION_WEEKS` | 52 | 日志保留周数 |
| `MEMORY_SUMMARY_ENABLE` | True | 启用记忆摘要 |
| `MEMORY_SUMMARY_INTERVAL` | 3600 | 摘要间隔（秒） |
| `MEMORY_NARRATIVE_SUMMARY_ENABLE` | True | 启用叙事性摘要 |
| `MEMORY_ENTITY_EXTRACTION_ENABLE` | True | 启用实体提取 |
| `RAG_SIMPLE_TOP_K` | 2 | 简单问题检索数 |
| `RAG_MEDIUM_TOP_K` | 5 | 中等问题检索数 |
| `RAG_DEEP_TOP_K` | 10 | 复杂问题检索数 |
| `MEMORY_RANK_WEIGHT_TIME` | 0.3 | 排序-时间衰减权重 |
| `MEMORY_RANK_WEIGHT_IMPORTANCE` | 0.1 | 排序-重要性权重 |
| `MEMORY_RANK_WEIGHT_ACCESS` | 0.1 | 排序-访问频率权重 |
| `MEMORY_RANK_ROLE_BONUS` | 0.1 | 排序-角色加成 |

## 五、数据生命周期

| 维护任务 | 周期 | 行为 |
|---------|------|------|
| 自动备份 | 24h | 拷贝 memory_index.db → backups/，保留 3 份 |
| SQLite 维护 | 每次摘要后 | PRAGMA optimize + incremental_vacuum |
| 日志清理 | 24h | 删除超过 52 周的 JSONL 文件 |
| 数据对账 | 1h | 扫描 JSONL，修复 FTS5 缺失记录 |

---

> 完整的数据库 Schema（FTS5 表结构、实体/关系表 DDL、索引定义）见 [architecture.md 附 D](architecture.md#附-d数据库-schema-定义)。
> 关键算法（FTS5 查询构建、排序公式、重要性估算）见 [architecture.md 附 C](architecture.md#附-c关键算法)。
