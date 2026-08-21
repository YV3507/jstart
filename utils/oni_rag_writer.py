# utils/oni_rag_writer.py
"""
《缺氧》知识库 Markdown 写入器 — 明文 Markdown 即数据库（SSOT）。

数据模型：data/oni_rag/**/*.md 明文 Markdown 是《缺氧》数据库的唯一事实来源，
运行时由 OniRagLoader（utils/oni_rag.py）解析成文档块。本模块负责
**写入/更新**这一侧，保证写入结果能被 loader 无损读回：

  - serialize_frontmatter()   — 将字段字典序列化为 YAML front-matter
                                （严格引号规则，与现有文件的书写风格一致）
  - update_chunk_body()       — 按标题就地更新某文件中的文档块正文，
                                保留全部既有 front-matter 字段（含未知键）
  - append_chunk()            — 向文件末尾追加新文档块（自动创建文件）

设计约束：
  - **生产环境**：query_oni_wiki 的后台刷新就地更新已有条目，新条目追加到
    自动更新文件（17_wiki_auto.md），数据库随工具使用持续演进，不做长期保护。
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

# ── 常量 ─────────────────────────────────────────────────────────────

# 文档块分隔模式（与 oni_rag._split_chunks 完全一致）：
# 块与块之间为 `---\n\n---`，块内为 `---\n{frontmatter}\n---\n\n{body}`
_BLOCK_SEP_RE = re.compile(r"\n---\n(?=\n---\n)")

# front-matter 键的书写顺序（仅决定输出顺序，不解析顺序）
_KNOWN_KEYS = ("title", "category", "subcategory", "id", "source", "tags", "section")

# 写操作互斥锁：并发后台刷新 / 查询落盘都经由此锁串行化
_write_lock = threading.Lock()


# ── YAML 标量序列化（严格引号规则） ────────────────────────────────

def _yaml_scalar(value: Any) -> str:
    """将值序列化为安全的 YAML 标量。

    规则：空值 / 含 YAML 特殊字符 / 首尾空白 / 含引号反斜杠的字符串
    一律双引号包裹并转义；否则原样输出（与现有文件 `category: 资源` 风格一致）。
    """
    if value is None:
        return '""'
    s = str(value)
    if s == "":
        return '""'
    # YAML 中需要引号保护的字符
    if re.search(r'[:{}[\],&#*?|\-!%@`"\'\n\r\t]|^\s|\s$|^[-?]|^[0-9]', s) or s.lower() in (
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
            lines.append(f"{key}: {_yaml_scalar(value)}")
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


_TITLE_RE = re.compile(r'^title:\s*["\']?([^"\'\n]+)["\']?$', re.MULTILINE)


def _block_title(block_text: str) -> str:
    """从文档块的 front-matter 中提取 title（未找到返回空串）。"""
    # block_text 形如 '\n---\ntitle: "X"\n...\n---\n\nbody'
    m = _TITLE_RE.search(block_text)
    return m.group(1).strip() if m else ""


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
                out.append(f"{key}: {_yaml_scalar(value)}")
                existing.add(key)
                matched = True
                break
        if not matched:
            out.append(line)
    for key, value in extra.items():
        if key not in existing:
            out.append(f"{key}: {_yaml_scalar(value)}")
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
        file_path: 目标 Markdown 文件（生产为 17_wiki_auto.md，测试为临时文件）
        meta: 新文档块的 front-matter 字段（title 必填）
        body: 新文档块正文（markdown 文本）

    Raises:
        ValueError: 追加后的文本无法被 loader 规则回读（序列化缺陷，未落盘）
    """
    path = Path(file_path)
    block_text = build_chunk_text(meta, body)
    title = str(meta.get("title") or "").strip()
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
        if not _validate_markdown(new_text, title, min_blocks):
            logger.warning(
                f"[OniRagWriter] 追加校验未通过，已放弃写入: {path} ({title})"
            )
            raise ValueError(f"追加文档块校验失败: {path} ({title})")
        _atomic_write_text(path, new_text)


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

    for line in lines:
        line = line.rstrip()
        if not line:
            continue
        m_title = re.fullmatch(r"【(.+?)】", line)
        if m_title:
            # 正文开头的【标题】；小节也以此形式出现，靠位置区分：
            # 信息框之前的第一个【】视为标题
            if not title and not infobox_rows and not body_lines:
                title = m_title.group(1)
            else:
                flush_infobox()
                body_lines.append(f"## {m_title.group(1)}")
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
