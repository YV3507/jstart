# 表情包系统

基于 SQLite 的本地表情库 + JSON 驱动的三层映射表，支持标签检索、随机发送、群图片自动收集、WebUI 上传修改，与 LLM 决策联动。

---

## 一、存储架构

### 1.1 数据库

表情包存储在 `data/memes/memes.db`（SQLite），包含三张表：

| 表名 | 用途 |
|------|------|
| `memes` | 表情包记录（文件哈希、路径、上传时间等） |
| `tags` | 标签字典表 |
| `meme_tags` | 表情包-标签关联表 |

### 1.2 文件存储

图片以 SHA256 哈希值重命名存储在 `data/memes/images/`，自动去重。

### 1.3 映射表

三张 JSON 映射表位于 `data/memes/`：

| 文件 | 条目数 | 用途 |
|------|--------|------|
| `emoji_map.json` | 29 条默认 | 标签 → Unicode emoji |
| `face_map.json` | 118 条默认 | 标签 → QQ 小黄豆表情 ID |
| `mface_map.json` | 27 条默认 | 标签 → 商城表情参数（支持自动学习） |

---

## 二、五级回退链

`[表情:标签]` 标记通过五级回退链实现完整表情发送：

```
LLM 输出 "[表情:开心]"
    │
    ├─ 1️⃣ resolve_meme_tag() → MemeService.get_meme_by_tag_fuzzy()
    │      ↓ 命中 → image（本地表情包图片）
    │
    ├─ 2️⃣ _TAG_MFACE_MAP（标签→商城表情参数，由 data/memes/mface_map.json 驱动）
    │      ↓ 命中 → mface（QQ 商城表情，仅 NapCat/LLOneBot）
    │
    ├─ 3️⃣ _TAG_FACE_ID_MAP（标签→QQ 小黄豆 ID，由 data/memes/face_map.json 驱动）
    │      ↓ 命中 → face（QQ 原生表情，所有 OneBot 实现兼容）
    │
    ├─ 4️⃣ _TAG_EMOJI_MAP（标签→Unicode emoji，由 data/memes/emoji_map.json 驱动）
    │      ↓ 命中 → text（通用 emoji 字符）
    │
    └─ 5️⃣ 无匹配 → 静默（不发送）
```

标签匹配通过 `get_meme_by_tag_fuzzy()` 实现三级匹配：**精确 → LIKE 模糊 → None**。

---

## 三、自动学习机制

`adapters/onebot_v11/message.py` 中的 `_try_learn_mface()` 实现自动学习：

- 收到 mface 商城表情时自动检查其 `key` 字段
- 若 `enable_auto_learn_mface=True` 且 key 非空且不存在于映射表中
- 自动注册新映射并持久化到 `data/memes/mface_map.json`

无需手动管理映射表。

---

## 四、文本-表情交替发送

`split_meme_segments()` 将含 `[表情:标签]` 的文本切分为 text/tag 片段列表：

```
"今天天气真不错 [表情:开心] 一起去玩吧 [表情:加油]"
    → [("今天天气真不错 ", "text"), ("开心", "tag"), (" 一起去玩吧 ", "text"), ("加油", "tag")]
```

按原始位置交替发送文本和表情，实现自然的图文混排。

---

## 五、管理接口

### 5.1 命令管理

| 命令 | 说明 |
|------|------|
| `/查看标签 [ID]` | 查看表情包标签 |
| `/修改标签 [ID] [标签]` | 修改表情包标签 |
| `/添加表情包 [标签]` | 上传新表情包对话 |
| `/列出表情 [页码]` | 分页查看表情包 |
| `/删除表情 [ID]` | 删除表情包 |
| `/发 [标签]` | 发送表情包 |

### 5.2 WebUI 管理

| 端点 | 功能 |
|------|------|
| `/api/meme/` | 表情包 CRUD + 图片上传 |
| `/api/expression/` | emoji / mface / face 三张映射表的 CRUD，变更即时持久化 |

---

## 六、群图片自动收集

开启 `enable_auto_collect_meme` 后，`handlers/collector.py` 自动收集群聊中的图片：

- 检测群聊消息中的图片
- 计算图片哈希，去重后存入 `data/memes/images/`
- 自动生成标签（基于发送者和上下文）
- 存入 `memes.db` 供后续检索

---

## 七、配置项

| 参数 | 说明 |
|------|------|
| `enable_auto_collect_meme` | 自动收集群聊图片到本地表情库 |
| `enable_auto_learn_mface` | 自动学习 QQ 商城表情映射 |
| `meme_storage_path` | 表情包图片存储路径（默认 `data/memes/images`） |
