# utils/oni_rag_writer.py
"""
《缺氧》知识库 Markdown 写入器 — 明文 Markdown 即数据库（SSOT）。

数据模型：data/oni_rag/**/*.md 明文 Markdown 是《缺氧》数据库的唯一事实来源，
运行时由 OniRagLoader（utils/oni_rag.py）解析成文档块。本模块负责
**写入/更新**这一侧，保证写入结果能被 loader 无损读回：

核心特征（数据模型不变量）——本数据库是《缺氧》Wiki 的**镜像**，Wiki 侧会持续
**新增 / 删除 / 大改**词条，因此它不是静态语料，而是随 Wiki 演进的活数据。
写入侧必须支持：
  - **新增** → 落到正确的分类文件与位置，而非堆到文件末尾；
  - **删除 / 重命名** → 能被移除 / 就地改名，避免过期残留；
  - **大改** → 同页多块的正文与 section 结构整体同步。

  - serialize_frontmatter()   — 将字段字典序列化为 YAML front-matter
                                （严格引号规则，与现有文件的书写风格一致）
  - update_chunk_body()       — 按标题就地更新某文件中的文档块正文，
                                保留全部既有 front-matter 字段（含未知键）
  - insert_chunk()            — 新条目按**标题序**插入同分类文件（不堆到末尾）
  - delete_chunk()            — 删除某标题的全部文档块（Wiki 词条消失时）
  - rename_chunk()            — 就地改写标题（Wiki 词条重命名时）
  - append_chunk()            — 向文件末尾追加新文档块（自动创建文件）
  - resolve_category()        — 分类输入 → (规范分类名, 目录名)，供写入路由
  - resolve_wiki_category()   — Wiki 分类词汇 → (规范分类名, 目录名)，供写入路由

设计约束：
  - **生产环境**：query_oni_wiki 的后台刷新就地更新已有条目；新条目按分类插入
    data/oni_rag/<分类目录>/_auto.md（无法判定分类则落 99_uncategorized/_auto.md），
    不再集中堆到单一 auto 文件的末尾；数据库随工具使用持续演进，不做长期保护。
  - **测试环境**：所有函数接受显式路径，测试一律使用临时目录，绝不触碰
    真实数据目录。
  - **原子性**：tmp + os.replace 写入，避免半写文件被 loader 读到；
    os.replace 失败时清理残留 tmp 文件并抛出。
  - **写前校验（回退逻辑）**：写盘前用与 loader 相同的切分规则回读校验
    （块数不减少 + 期望标题存在），校验不过则不落盘、原文件保持不动，
    避免因序列化缺陷把知识库写坏。
  - **并发**：模块级 threading.Lock 串行化"读-改-写"。
"""

import contextlib
import os
import re
import threading
from pathlib import Path
from typing import Any

from utils.infra.logger import logger
from utils.parser.bwiki_api_parser import strip_wiki_markup

# ── 常量 ─────────────────────────────────────────────────────────────

# 文档块分隔模式（与 oni_rag._split_chunks 完全一致）：
# 块与块之间为 `---\n\n---`，块内为 `---\n{frontmatter}\n---\n\n{body}`
_BLOCK_SEP_RE = re.compile(r"\n---\n(?=\n---\n)")

# front-matter 键的书写顺序（仅决定输出顺序，不解析顺序）
_KNOWN_KEYS = ("title", "category", "subcategory", "id", "source", "tags", "section")

# 强制加引号的键：既有数据一律写 `title: "氧气"`（见 _yaml_scalar 说明）
_FORCE_QUOTE_KEYS = ("title",)

# 纯 http(s) URL：既有数据写 `source: https://…`（裸值，与手工数据同风格）。
# 排除空白与 YAML 敏感字符（引号/反斜杠/逗号/#），拿不准的一律回落到加引号分支。
_PLAIN_URL_RE = re.compile(r"^https?://[^\s\"'\\,]+$")

# 写操作互斥锁：并发后台刷新 / 查询落盘都经由此锁串行化
_write_lock = threading.Lock()


# ── YAML 标量序列化（严格引号规则） ────────────────────────────────

def _yaml_scalar(value: Any, force_quote: bool = False) -> str:
    """将值序列化为安全的 YAML 标量。

    规则：空值 / 含 YAML 特殊字符 / 首尾空白 / 含引号反斜杠的字符串
    一律双引号包裹并转义；否则原样输出（与现有文件 `category: 资源` 风格一致）。
    两处与既有数据风格对齐的例外：
      - `force_quote=True`（title 用）：既有数据一律写 `title: "氧气"`，
        新条目同样加引号，避免同一份库内风格分叉；
      - 纯 http(s) URL：既有数据写 `source: https://…`（不加引号），
        这类值不含 YAML 危险字符，裸值同样可被 loader 无损读回。
    """
    if value is None:
        return '""'
    s = str(value)
    if s == "":
        return '""'
    if not force_quote and _PLAIN_URL_RE.match(s):
        return s
    # YAML 中需要引号保护的字符
    if force_quote or re.search(r'[:{}[\],&#*?|\-!%@`"\'\n\r\t]|^\s|\s$|^[-?]|^[0-9]', s) or s.lower() in (
        "true", "false", "null", "yes", "no", "on", "off",
    ):
        escaped = s.replace("\\", "\\\\").replace('"', '\\"')
        escaped = escaped.replace("\n", "\\n").replace("\t", "\\t")
        return f'"{escaped}"'
    return s


def serialize_frontmatter(meta: dict[str, Any]) -> str:
    """将元数据字典序列化为 YAML front-matter 文本（不含 --- 定界符）。

    Args:
        meta: 字段字典。仅输出存在的键；tags 输出为内联数组。

    Returns:
        形如 'title: "氧气"\ncategory: 资源\ntags: ["气体"]' 的多行文本。
    """
    lines: list[str] = []
    # 已知键按约定顺序输出，未知键（如 updated_at）追加在后
    keys = [k for k in _KNOWN_KEYS if k in meta] + [
        k for k in meta if k not in _KNOWN_KEYS
    ]
    for key in keys:
        value = meta[key]
        if value is None:
            continue
        if key == "tags":
            if isinstance(value, (list, tuple, set)):
                # 与现有文件风格一致：tags 内联数组元素一律双引号
                items = ", ".join(
                    '"' + str(t).replace("\\", "\\\\").replace('"', '\\"') + '"'
                    for t in value
                )
                lines.append(f"tags: [{items}]")
            else:
                lines.append(f"tags: {_yaml_scalar(value)}")
        else:
            lines.append(f"{key}: {_yaml_scalar(value, force_quote=key in _FORCE_QUOTE_KEYS)}")
    return "\n".join(lines)


# ── 文档块构建 / 定位 ──────────────────────────────────────────────

def build_chunk_text(meta: dict[str, Any], body: str) -> str:
    """构建一个完整文档块文本：---\\n{frontmatter}\\n---\\n\\n{body}。"""
    frontmatter = serialize_frontmatter(meta)
    return f"---\n{frontmatter}\n---\n\n{body.strip()}\n"


def _split_raw_blocks(text: str) -> list[tuple[int, int, str]]:
    """将文件文本按块分隔模式切分为 [(start, end, block_text), ...]。

    与 OniRagLoader._split_chunks 使用同一正则，保证定位与解析一致。
    """
    matches = list(_BLOCK_SEP_RE.finditer(text))
    starts = [0] + [m.end() for m in matches]
    ends = [m.start() for m in matches] + [len(text)]
    blocks: list[tuple[int, int, str]] = []
    for i in range(len(starts)):
        block_text = text[starts[i]:ends[i]]
        if block_text.strip():
            blocks.append((starts[i], ends[i], block_text))
    return blocks


_TITLE_RE = re.compile(r"^title:\s*(.+)$", re.MULTILINE)


def unquote_scalar(raw: str) -> str:
    """把 front-matter 里的标量还原为原始值（`_yaml_scalar` 的逆运算）。

    写入侧会做三重处理：加双引号、`\\`→`\\\\`、`"`→`\\"`、换行/制表转义。
    读取侧若只 `strip('"')`，含引号或反斜杠的值就永远还原不回来——表现为
    `_block_title` 返回空串（块定位不到）、loader 读出带转义符的脏标题。

    本函数是**读写两侧共用的唯一还原实现**（writer 的 `_block_title` 与
    OniRagLoader 都调用它），保证不会再次出现"写一套、读另一套"。

    兼容性：对不带外层引号的值原样返回（仅去首尾空白），因此既有裸值
    （`category: 资源`、`source: https://…`）行为不变。
    """
    s = (raw or "").strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        quote_char = s[0]
        inner = s[1:-1]
        if quote_char == '"':
            # 顺序与写入相反：先还原转义序列，再还原被转义的双引号
            inner = (
                inner.replace("\\\\", "\x00")
                .replace('\\"', '"')
                .replace("\\n", "\n")
                .replace("\\t", "\t")
                .replace("\x00", "\\")
            )
        return inner
    return s


def _block_title(block_text: str) -> str:
    """从文档块的 front-matter 中提取 title（未找到返回空串）。

    用与 loader 相同的还原逻辑（`unquote_scalar`），否则含引号/反斜杠的标题
    会因转义符残留而定位不到该块（进而无法更新/删除/改名）。
    """
    # block_text 形如 '\n---\ntitle: "X"\n...\n---\n\nbody'
    m = _TITLE_RE.search(block_text)
    return unquote_scalar(m.group(1)) if m else ""


def find_chunk_block(
    text: str, title: str
) -> tuple[int, int, str] | None:
    """在文件文本中定位标题为 title 的文档块。

    Returns:
        (start, end, block_text)；未找到返回 None。
    """
    for start, end, block in _split_raw_blocks(text):
        if _block_title(block) == title:
            return start, end, block
    return None


# ── 原子写入 ───────────────────────────────────────────────────────

def _atomic_write_text(path: Path, text: str) -> None:
    """tmp + os.replace 原子写入，避免半写文件被 loader 读到。

    os.replace 失败时清理残留 tmp 文件后抛出（原文件不受影响）。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(path.name + ".tmp")
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp_path, path)
    except Exception:
        # 回退：移除残留 tmp，保留原文件
        with contextlib.suppress(OSError):
            tmp_path.unlink(missing_ok=True)
        raise


def _validate_markdown(text: str, expected_title: str, min_blocks: int) -> bool:
    """写前校验：文本能被 loader 同规则切分，块数与预期**完全一致**、标题存在。

    使用精确相等而非 "不少于"：正文若意外包含块分隔符（`---\\n\\n---`），
    会凭空多出一个块，破坏文档结构——此处拦截，调用方不落盘，原文件保持原样。
    """
    blocks = _split_raw_blocks(text)
    if len(blocks) != min_blocks:
        return False
    if not expected_title:
        return True
    return expected_title in {_block_title(b[2]) for b in blocks}


# ── 就地更新 / 追加 ────────────────────────────────────────────────

def update_chunk_body(
    file_path: str | Path,
    title: str,
    new_body: str,
    extra_meta: dict[str, Any] | None = None,
) -> bool:
    """按标题就地更新文档块正文（保留全部既有 front-matter 字段）。

    流程：读文件 → 定位标题块 → 替换正文 + 合并 extra_meta（如 updated_at）→
    原子写回。未找到标题时返回 False，不修改文件。

    Args:
        file_path: 目标 Markdown 文件（写入测试时可为临时目录下文件）
        title: 要更新的文档块标题（精确匹配）
        new_body: 新正文（markdown 文本）
        extra_meta: 需要新增/覆盖的 front-matter 字段（如 {"updated_at": "..."}）

    Returns:
        True 表示更新成功；False 表示未找到该标题（文件未改动）。
    """
    path = Path(file_path)
    with _write_lock:
        if not path.exists():
            return False
        text = path.read_text(encoding="utf-8")
        block = find_chunk_block(text, title)
        if block is None:
            return False
        # 正文含块分隔符（---\n\n---）会注入新块边界 → 序列化缺陷，拒绝写入
        if _BLOCK_SEP_RE.search(new_body):
            logger.warning(
                f"[OniRagWriter] 正文含块分隔符，拒绝写入: {path} ({title})"
            )
            return False
        start, end, block_text = block

        # 保留原块头部（---\n{frontmatter}\n---\n\n），仅替换正文并合并 meta
        header_end = block_text.find("\n---\n\n")
        if header_end == -1:
            return False
        # header_end 指向第一个 '\n---\n\n' 的起始：header = 到其前的 '---'
        # 注意 header 本身以 '\n' 开头（块分隔符残留），保留之
        header = block_text[:header_end]
        # 在 front-matter 中新增/覆盖 extra_meta 键（保留其余键及其顺序）
        header = _merge_header_fields(header, extra_meta or {})
        new_block = f"{header}\n---\n\n{new_body.strip()}\n"

        new_text = text[:start] + new_block + text[end:]
        # 写前校验（回退防线）：块数不减少 + 目标标题仍存在；不过则不动盘
        if not _validate_markdown(new_text, title, min_blocks=len(_split_raw_blocks(text))):
            logger.warning(
                f"[OniRagWriter] 就地更新校验未通过，已放弃写入: {path} ({title})"
            )
            return False
        _atomic_write_text(path, new_text)
        return True


def _merge_header_fields(header: str, extra: dict[str, Any]) -> str:
    """在 front-matter 文本中合并字段：已有键整行替换，新键追加到末尾。

    header 形如 '\\n---\\ntitle: "X"\\ncategory: 资源\\n'（不含闭合 ---）。
    仅适用于标量（单行）键；tags 等列表键不会被本函数改写。
    """
    lines = header.split("\n")
    # 去除尾部空行，避免新键前出现多余空行
    while lines and lines[-1] == "":
        lines.pop()
    out: list[str] = []
    existing: set[str] = set()
    for line in lines:
        matched = False
        for key, value in extra.items():
            if re.match(rf"^{re.escape(key)}:", line):
                out.append(
                    f"{key}: {_yaml_scalar(value, force_quote=key in _FORCE_QUOTE_KEYS)}"
                )
                existing.add(key)
                matched = True
                break
        if not matched:
            out.append(line)
    for key, value in extra.items():
        if key not in existing:
            out.append(
                f"{key}: {_yaml_scalar(value, force_quote=key in _FORCE_QUOTE_KEYS)}"
            )
    return "\n".join(out)


def append_chunk(
    file_path: str | Path,
    meta: dict[str, Any],
    body: str,
) -> None:
    """向文件末尾追加一个新文档块（文件不存在则创建）。

    追加格式与现有文件一致：`...body\\n\\n---\\n\\n---\\n{frontmatter}\\n---\\n\\n{body}`，
    保证 OniRagLoader 能按同一规则切分回读。

    Args:
        file_path: 目标 Markdown 文件（生产为 <分类目录>/_auto.md，测试为临时文件）
        meta: 新文档块的 front-matter 字段（title 必填）
        body: 新文档块正文（markdown 文本）

    Raises:
        ValueError: 追加后的文本无法被 loader 规则回读（序列化缺陷，未落盘）
    """
    path = Path(file_path)
    block_text = build_chunk_text(meta, body)
    # 校验用原始标题：序列化时首尾空白由 _yaml_scalar 加引号保留，
    # 若用 strip() 后的值比对，含首尾空格的标题会被误判为「读不回来」。
    raw_title = str(meta.get("title") or "")
    title = raw_title.strip()
    if not title:
        raise ValueError(f"追加文档块缺少 title: {path}")
    # 正文含块分隔符（---\n\n---）会注入新块边界 → 序列化缺陷，拒绝写入
    if _BLOCK_SEP_RE.search(body):
        raise ValueError(f"追加文档块正文含块分隔符: {path} ({title})")
    with _write_lock:
        text = ""
        if path.exists():
            text = path.read_text(encoding="utf-8")
        if text.strip():
            new_text = f"{text.rstrip(chr(10))}\n\n---\n\n{block_text}"
        else:
            new_text = block_text
        # 写前校验（回退防线）：块数 +1 且新标题可被读回；不过则不动盘
        min_blocks = len(_split_raw_blocks(text)) + 1
        if not _validate_markdown(new_text, raw_title, min_blocks):
            logger.warning(
                f"[OniRagWriter] 追加校验未通过，已放弃写入: {path} ({title})"
            )
            raise ValueError(f"追加文档块校验失败: {path} ({title})")
        _atomic_write_text(path, new_text)


# ── 分类目录（写入路由与本地过滤共用） ──────────────────────────────

# 规范分类名 → (目录名, *别名)。别名用于匹配分类输入（中文名/英文/目录名）。
CATEGORY_DIRS: dict[str, tuple[str, ...]] = {
    "建筑": ("01_buildings", "buildings"),
    "资源": ("02_resources", "resources"),
    "植物": ("03_plants", "plants"),
    "小动物": ("04_critters", "critters", "动物"),
    "食物": ("05_food", "food"),
    "复制人": ("06_duplicants", "duplicants"),
    "技术": ("07_technology", "technology", "科技"),
    "房间": ("08_rooms", "rooms"),
    "疾病": ("09_diseases", "diseases"),
    "小行星": ("11_asteroids", "asteroids"),
    "游戏机制": ("12_game_mechanics",),
    "故事特质": ("13_story_traits",),
    "教程": ("14_tutorials",),
    "物品": ("15_items",),
    "DLC": ("16_dlc",),
}

# Wiki（bwiki）**分类词汇** → 规范分类名；仅供 core/tools/oni_wiki._match_category
# 的"精确匹配"阶段使用，不参与用户输入解析（用户侧词汇见 CATEGORY_DIRS）。
# 存在的必要性：Wiki 的分类粒度比本地目录细，且用词不同——氧气/氢气的分类是
# "气体 / 可呼吸的气体 / 氧"，而本地资源目录叫"资源 / 02_resources"；若只按
# CATEGORY_DIRS 匹配，这类词条会全部落进 99_uncategorized（实测如此）。
WIKI_CATEGORY_ALIASES: dict[str, tuple[str, ...]] = {
    "资源": ("气体", "液体", "固体", "金属", "矿物", "矿石", "材料", "元素", "资源类"),
    "物品": ("装备", "服装", "医疗用品", "消耗品", "道具"),
    "小动物": ("生物", "动物"),
    "植物": ("作物",),
    "技术": ("研究",),
}


def resolve_wiki_category(name: str) -> tuple[str, str] | None:
    """Wiki 分类名 → (规范分类名, 目录名)；先查 Wiki 词汇表，再回落到通用解析。

    与 resolve_category 一样只做**精确**匹配（大小写不敏感）：Wiki 分类包含大量
    维护类分类（"未找到过时信息的页面"等），宽松匹配极易误路由。
    """
    v = (name or "").strip().lower()
    if not v:
        return None
    for canonical, aliases in WIKI_CATEGORY_ALIASES.items():
        if v in (a.lower() for a in aliases):
            return canonical, CATEGORY_DIRS[canonical][0]
    return resolve_category(name)


def resolve_category(value: str) -> tuple[str, str] | None:
    """把分类输入（中文名 / 英文别名 / 目录名）解析为 (规范分类名, 目录名)。

    仅做**精确**匹配（大小写不敏感），避免把无关词条路由到错误分类；
    无法判定时返回 None，由调用方落到未分类目录。
    """
    v = (value or "").strip().lower()
    if not v:
        return None
    for canonical, aliases in CATEGORY_DIRS.items():
        if v == canonical.lower() or v in (a.lower() for a in aliases):
            return canonical, aliases[0]
    return None


def _render_blocks(blocks: list[str]) -> str:
    """用规范分隔符重组全部文档块（末尾补换行）。"""
    return "\n\n---\n\n".join(b.strip("\n") for b in blocks) + "\n"


def _insert_index(blocks: list[str], new_title: str) -> int:
    """按标题序计算插入下标：同标题块相邻，其余按标题升序定位。"""
    titles = [_block_title(b) for b in blocks]
    last_same = None
    for i, t in enumerate(titles):
        if t == new_title:
            last_same = i
    if last_same is not None:
        return last_same + 1
    for i, t in enumerate(titles):
        if t > new_title:
            return i
    return len(blocks)


def _split_block_parts(block_text: str) -> tuple[str, str] | None:
    """切分块文本为 (header, body)：header 含 front-matter，body 为正文。"""
    header_end = block_text.find("\n---\n\n")
    if header_end == -1:
        return None
    return block_text[:header_end], block_text[header_end + len("\n---\n\n"):]


def insert_chunk(
    file_path: str | Path,
    meta: dict[str, Any],
    body: str,
) -> None:
    """把新文档块**按标题序**插入文件（文件不存在则创建）。

    与 append_chunk 的区别：不再一律堆到文件末尾——新词条会落到同分类文件中
    与标题相邻的位置（同标题块保持相邻），使 Wiki 持续新增时数据库仍可读可 diff。

    Raises:
        ValueError: 缺少 title / 正文含块分隔符 / 写前校验不通过（均不落盘）
    """
    path = Path(file_path)
    block_text = build_chunk_text(meta, body)
    # 排序与校验都用原始标题（首尾空白由 _yaml_scalar 加引号保留），
    # 与块内实际 title 保持一致，否则含首尾空格的标题会被误判为插入失败。
    raw_title = str(meta.get("title") or "")
    title = raw_title.strip()
    if not title:
        raise ValueError(f"插入文档块缺少 title: {path}")
    if _BLOCK_SEP_RE.search(body):
        raise ValueError(f"插入文档块正文含块分隔符: {path} ({title})")
    with _write_lock:
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        blocks = [b for _, _, b in _split_raw_blocks(text)]
        blocks.insert(_insert_index(blocks, raw_title), block_text)
        new_text = _render_blocks(blocks)
        if not _validate_markdown(new_text, raw_title, min_blocks=len(blocks)):
            logger.warning(
                f"[OniRagWriter] 插入校验未通过，已放弃写入: {path} ({title})"
            )
            raise ValueError(f"插入文档块校验失败: {path} ({title})")
        _atomic_write_text(path, new_text)


def delete_chunk(file_path: str | Path, title: str) -> bool:
    """删除文件中标题为 title 的全部文档块；文件变空时一并删除文件。

    Returns:
        True 表示确有块被删除；False 表示文件不存在或无该标题。
    """
    path = Path(file_path)
    with _write_lock:
        if not path.exists():
            return False
        text = path.read_text(encoding="utf-8")
        blocks = [b for _, _, b in _split_raw_blocks(text)]
        kept = [b for b in blocks if _block_title(b) != title]
        if len(kept) == len(blocks):
            return False
        if not kept:
            path.unlink()
            return True
        new_text = _render_blocks(kept)
        if not _validate_markdown(new_text, "", min_blocks=len(kept)):
            logger.warning(
                f"[OniRagWriter] 删除后校验未通过，已放弃写入: {path} ({title})"
            )
            return False
        _atomic_write_text(path, new_text)
        return True


def rename_chunk(
    file_path: str | Path,
    old_title: str,
    new_title: str,
    extra_meta: dict[str, Any] | None = None,
) -> bool:
    """就地把标题为 old_title 的**全部**文档块改写为 new_title，正文保持不变。

    与 delete_chunk 一致按标题作用到文件内全部同名块：Wiki 词条重命名时
    同页多块（正文/小节）会一起改名，避免留下过期标题或产生重复条目。

    Returns:
        True 表示确有块被改写；False 表示文件/标题不存在（原文件不变）。
    """
    if not new_title or old_title == new_title:
        return False
    path = Path(file_path)
    with _write_lock:
        if not path.exists():
            return False
        text = path.read_text(encoding="utf-8")
        blocks = [b for _, _, b in _split_raw_blocks(text)]
        new_blocks: list[str] = []
        renamed = False
        for block in blocks:
            if _block_title(block) != old_title:
                new_blocks.append(block)
                continue
            parts = _split_block_parts(block)
            if parts is None:
                new_blocks.append(block)
                continue
            header, body = parts
            header = _merge_header_fields(
                header, {"title": new_title, **(extra_meta or {})}
            )
            new_blocks.append(f"{header}\n---\n\n{body.strip()}\n")
            renamed = True
        if not renamed:
            return False
        new_text = _render_blocks(new_blocks)
        if not _validate_markdown(new_text, new_title, min_blocks=len(blocks)):
            logger.warning(
                f"[OniRagWriter] 重命名校验未通过，已放弃写入: {path} ({old_title}→{new_title})"
            )
            return False
        _atomic_write_text(path, new_text)
        return True


# ── bwiki API 文本 → Markdown 转换 ────────────────────────────────

def convert_api_text_to_markdown(
    api_text: str,
    default_title: str = "",
) -> tuple[dict[str, Any], str]:
    """将 parse_bwiki_page_by_api() 的扁平输出转换为可读 Markdown 块。

    API 输出形如：
        【标题】
        --------------------
        【键1】: 值1
        【键2】: 值2
        --------------------
        正文…【小节】…正文

    转换规则：
      - 【标题】 → 正文首行 `## 标题`（meta.title 取该标题）
      - 信息框（--- 分隔的【键】: 值 行） → Markdown 表格
      - 正文中的【小节】 → `## 小节`
      - 标题/小节名一律经 strip_wiki_markup() 净化：Wiki 正文常写
        `'''[[精炼金属]]'''`，若原样转换会把 `[[ ]]` 写进 front-matter 与正文标题。

    Returns:
        (meta, body) — meta 含 title / source 等，body 为 Markdown 正文。
    """
    lines = api_text.split("\n")
    title = ""
    body_lines: list[str] = []
    in_infobox = False
    infobox_rows: list[tuple[str, str]] = []

    def flush_infobox() -> None:
        nonlocal infobox_rows
        if infobox_rows:
            body_lines.append("| 属性 | 值 |")
            body_lines.append("|---|---|")
            for k, v in infobox_rows:
                body_lines.append(f"| {k} | {v} |")
            body_lines.append("")
            infobox_rows = []

    def clean(name: str) -> str:
        """去 wiki 标记；净化后为空则保留原文，避免产出空标题。"""
        return strip_wiki_markup(name) or name

    for line in lines:
        line = line.rstrip()
        if not line:
            continue
        m_title = re.fullmatch(r"【(.+?)】", line)
        if m_title:
            # 正文开头的【标题】；小节也以此形式出现，靠位置区分：
            # 信息框之前的第一个【】视为标题
            if not title and not infobox_rows and not body_lines:
                title = clean(m_title.group(1))
            else:
                flush_infobox()
                body_lines.append(f"## {clean(m_title.group(1))}")
            continue
        if set(line) == {"-"} and len(line) >= 10:
            # 信息框分隔线：进入/离开信息框
            if in_infobox:
                flush_infobox()
                in_infobox = False
            else:
                in_infobox = True
            continue
        if in_infobox:
            m_kv = re.fullmatch(r"【(.+?)】:\s*(.*)", line)
            if m_kv and m_kv.group(2):
                infobox_rows.append((m_kv.group(1).strip(), m_kv.group(2).strip()))
            continue
        body_lines.append(line)

    flush_infobox()

    if not title:
        title = default_title
    body = "\n".join(body_lines).strip()
    if title:
        body = f"## {title}\n\n{body}".strip() if body else f"## {title}"
    return {"title": title}, body
