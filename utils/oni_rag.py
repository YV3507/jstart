# utils/oni_rag.py
"""
《缺氧》知识库 Markdown **读取层**（RagChunk + OniRagLoader）。

数据模型：data/oni_rag/**/*.md 明文 Markdown 是《缺氧》数据库的唯一事实来源
（SSOT），运行时解析、无二进制索引。本模块只负责**读取**：

核心特征（数据模型不变量）——本数据库是《缺氧》Wiki 的**镜像**，Wiki 侧会持续
**新增 / 删除 / 大改**词条，因此它不是静态语料，而是随 Wiki 演进的活数据。
读写逻辑都必须假定：
  - 词条会被**新增** → 需落到正确的分类文件与位置，而非简单堆到某个文件末尾；
  - 词条会被**删除 / 重命名** → 本地副本需相应移除 / 改名，避免过期残留；
  - 词条会被**大改** → 正文与 section 结构变化，同页多块需整体同步（同页块以
    `source` 为页面键，见 utils/oni_rag_index.py 的 page_key）。

  - RagChunk     — 文档块数据结构（front-matter + 正文）
  - OniRagLoader — 目录扫描 / Markdown 解析 / 文档块切分 / mtime 签名缓存

Markdown 的**写入/更新**（就地更新、追加、API→Markdown 转换）见
utils/oni_rag_writer.py；Agent 工具（oni_rag_search / query_oni_wiki）位于
core/tools/，均消费本模块的读取层。
"""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from utils.infra.logger import logger
from utils.oni_rag_writer import unquote_scalar


@dataclass
class RagChunk:
    """RAG 文档块"""
    title: str
    category: str
    tags: list[str]
    source_url: str
    section: str
    content: str
    file_path: str
    # 块唯一标识（front-matter 的 id；部分历史数据被截断，仅作辅助键）
    id: str = ""
    # 二级分类（front-matter 的 subcategory，如 resources_gas）
    subcategory: str = ""


class OniRagLoader:
    """
    RAG 文档加载器。
    负责扫描目录、解析 Markdown 文件、分割文档块。

    缓存策略：记录每个 Markdown 文件的 (路径 → (mtime_ns, size)) 签名。
    任意文件的新增 / 修改 / 删除都会使签名变化并触发重载——
    比"仅比较最大 mtime"更可靠（新文件 mtime 可能不大于现有最大值，
    删除文件则完全不改变最大 mtime）。

    签名同时纳入**文件大小**：文件系统 mtime 存在时钟粒度（如 ext4 通常
    1 秒），同一刻度内的连续两次写入 mtime 相同但 size 几乎必然不同
    （追加/替换），因此 (mtime_ns, size) 组合能识别"快速连续更新"。
    """

    def __init__(self, data_dir: str = "data/oni_rag"):
        self.data_dir = Path(data_dir).resolve()
        self._chunks: list[RagChunk] = []
        # 文件签名：{文件路径: (mtime_ns, size)}。签名不变 → 跳过重载；变化 → 全量重扫
        self._file_signatures: dict[str, tuple[int, int]] = {}
        self._loaded = False

    def _scan_signatures(self) -> dict[str, tuple[int, int]]:
        """扫描数据目录下所有 Markdown 文件的 (路径 → (mtime_ns, size)) 签名。

        仅跳过数据根目录下的 INDEX.md（索引文档，非内容），
        子目录中名为 index.md 的**内容文件**（如 02_resources/index.md）
        应正常加载，避免大小写不敏感匹配误伤。
        """
        sig: dict[str, tuple[int, int]] = {}
        if not self.data_dir.exists():
            return sig
        root_index = self.data_dir / "INDEX.md"
        for f in self.data_dir.rglob("*.md"):
            if f.is_file() and f != root_index:
                st = f.stat()
                sig[str(f)] = (st.st_mtime_ns, st.st_size)
        return sig

    def invalidate(self) -> None:
        """强制下次 load() 重新扫描（热重载 / 外部写入后调用）。"""
        self._loaded = False
        self._file_signatures = {}

    def _parse_yaml_header(self, header_text: str) -> dict[str, Any]:
        """解析 YAML 头部（简化实现，只提取关键字段）"""
        result = {
            "title": "",
            "category": "",
            "subcategory": "",
            "id": "",
            "tags": [],
            "source_url": "",
            "section": "",
        }
        in_tags_list = False
        for line in header_text.strip().split("\n"):
            line = line.strip()
            if line.startswith("title:"):
                result["title"] = unquote_scalar(line[len("title:"):])
                in_tags_list = False
            elif line.startswith("category:"):
                result["category"] = unquote_scalar(line[len("category:"):])
                in_tags_list = False
            elif line.startswith("subcategory:"):
                result["subcategory"] = unquote_scalar(line[len("subcategory:"):])
                in_tags_list = False
            elif line.startswith("id:"):
                result["id"] = unquote_scalar(line[len("id:"):])
                in_tags_list = False
            elif line.startswith("source:"):
                result["source_url"] = unquote_scalar(line[len("source:"):])
                in_tags_list = False
            elif line.startswith("section:"):
                result["section"] = unquote_scalar(line[len("section:"):])
                in_tags_list = False
            elif line.startswith("tags:"):
                # tags 支持三种格式：
                #   1. 内联数组: tags: ["tag1", "tag2"]
                #   2. 内联逗号: tags: tag1, tag2
                #   3. 列表格式: tags: 后接多行 "- tagN"
                tag_part = line[len("tags:"):].strip()
                in_tags_list = True
                result["tags"] = []
                if tag_part.startswith("["):
                    inner = tag_part.strip("[]")
                    result["tags"] = [
                        unquote_scalar(t)
                        for t in inner.split(",") if t.strip()
                    ]
                elif tag_part:
                    result["tags"] = [
                        unquote_scalar(t)
                        for t in tag_part.split(",") if t.strip()
                    ]
            elif line.startswith("- "):
                # YAML 列表项：仅当处于 tags 列表上下文时收集
                if in_tags_list:
                    result["tags"].append(unquote_scalar(line[2:]))
            else:
                # 其他键出现则退出 tags 列表上下文
                in_tags_list = False
        return result

    def _split_chunks(self, text: str, file_path: str) -> list[RagChunk]:
        """将 Markdown 文本按 YAML front-matter 边界切分为文档块"""
        chunks = []

        # 预处理：将连续的两个 --- 之间的空白归一化
        # 块之间分隔模式：...\n---\n\n---\ntitle:...
        # 先按 \n---\n\n---\n 切分，得到完整的 YAML+内容块
        raw_blocks = re.split(r"\n---\n(?=\n---\n)", text)

        for block in raw_blocks:
            block = block.strip()
            if not block:
                continue
            if not block.startswith("---"):
                continue

            # 移除开头的 ---\n
            header_end = block.find("---", 3)
            if header_end == -1:
                continue

            header = block[3:header_end].strip()
            body = block[header_end + 3:].strip()

            meta = self._parse_yaml_header(header)
            if not meta["title"] and not body:
                continue

            chunks.append(RagChunk(
                title=meta["title"] or Path(file_path).stem,
                category=meta["category"] or "",
                tags=meta["tags"] or [],
                source_url=meta["source_url"] or "",
                section=meta["section"] or "",
                content=body,
                file_path=str(file_path),
                id=meta["id"] or "",
                subcategory=meta["subcategory"] or "",
            ))

        return chunks

    def load(self, force: bool = False) -> list[RagChunk]:
        """
        加载 RAG 文档。如果文件签名未变化则使用缓存。

        Args:
            force: 是否强制重新加载

        Returns:
            文档块列表
        """
        if not self.data_dir.exists():
            # 正常初始状态：知识库不随仓库分发，目录在首次写入时才创建。
            logger.debug(f"RAG 数据目录尚未创建（按需增长）: {self.data_dir}")
            return []

        current_sig = self._scan_signatures()

        if self._loaded and not force and current_sig == self._file_signatures:
            return self._chunks

        self._chunks = []
        md_files = sorted(self.data_dir.rglob("*.md"))
        root_index = self.data_dir / "INDEX.md"

        for md_file in md_files:
            # 仅跳过数据根目录的 INDEX.md；子目录 index.md 是内容文件
            if md_file == root_index:
                continue
            try:
                text = md_file.read_text(encoding="utf-8")
                file_chunks = self._split_chunks(text, str(md_file))
                self._chunks.extend(file_chunks)
            except Exception as e:
                logger.warning(f"解析 RAG 文件失败: {md_file} - {e}")

        self._file_signatures = current_sig
        self._loaded = True
        logger.info(f"RAG 知识库已加载: {len(self._chunks)} 个文档块，来自 {len(md_files)} 个文件")
        return self._chunks


