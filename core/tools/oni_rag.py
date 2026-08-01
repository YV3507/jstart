# core/tools/oni_rag.py
"""
《缺氧》本地 RAG 知识库查询工具。
扫描 data/oni_rag 目录下的 Markdown 文件，基于关键词匹配检索相关游戏知识。
"""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.tools.base import BaseTool
from utils.infra.logger import logger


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


class OniRagLoader:
    """
    RAG 文档加载器。
    负责扫描目录、解析 Markdown 文件、分割文档块。
    """

    def __init__(self, data_dir: str = "data/oni_rag"):
        self.data_dir = Path(data_dir).resolve()
        self._chunks: list[RagChunk] = []
        self._last_mtime: float = 0
        self._loaded = False

    def _get_latest_mtime(self) -> float:
        """获取目录下最新的文件修改时间"""
        if not self.data_dir.exists():
            return 0
        latest = 0
        for f in self.data_dir.rglob("*.md"):
            if f.is_file():
                latest = max(latest, f.stat().st_mtime)
        return latest

    def _parse_yaml_header(self, header_text: str) -> dict[str, Any]:
        """解析 YAML 头部（简化实现，只提取关键字段）"""
        result = {
            "title": "",
            "category": "",
            "tags": [],
            "source_url": "",
            "section": "",
        }
        in_tags_list = False
        for line in header_text.strip().split("\n"):
            line = line.strip()
            if line.startswith("title:"):
                result["title"] = line[len("title:"):].strip().strip('"').strip("'")
                in_tags_list = False
            elif line.startswith("category:"):
                result["category"] = line[len("category:"):].strip().strip('"').strip("'")
                in_tags_list = False
            elif line.startswith("source:"):
                result["source_url"] = line[len("source:"):].strip().strip('"').strip("'")
                in_tags_list = False
            elif line.startswith("section:"):
                result["section"] = line[len("section:"):].strip().strip('"').strip("'")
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
                        t.strip().strip('"').strip("'")
                        for t in inner.split(",") if t.strip()
                    ]
                elif tag_part:
                    result["tags"] = [
                        t.strip().strip('"').strip("'")
                        for t in tag_part.split(",") if t.strip()
                    ]
            elif line.startswith("- "):
                # YAML 列表项：仅当处于 tags 列表上下文时收集
                if in_tags_list:
                    result["tags"].append(
                        line[2:].strip().strip('"').strip("'")
                    )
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
            ))

        return chunks

    def load(self, force: bool = False) -> list[RagChunk]:
        """
        加载 RAG 文档。如果文件未变更则使用缓存。

        Args:
            force: 是否强制重新加载

        Returns:
            文档块列表
        """
        if not self.data_dir.exists():
            logger.warning(f"RAG 数据目录不存在: {self.data_dir}")
            return []

        current_mtime = self._get_latest_mtime()

        if self._loaded and not force and current_mtime <= self._last_mtime:
            return self._chunks

        self._chunks = []
        md_files = sorted(self.data_dir.rglob("*.md"))

        for md_file in md_files:
            # 跳过 INDEX.md
            if md_file.name.upper() == "INDEX.md" or md_file.name.upper() == "INDEX.MD":
                continue
            try:
                text = md_file.read_text(encoding="utf-8")
                file_chunks = self._split_chunks(text, str(md_file))
                self._chunks.extend(file_chunks)
            except Exception as e:
                logger.warning(f"解析 RAG 文件失败: {md_file} - {e}")

        self._last_mtime = current_mtime
        self._loaded = True
        logger.info(f"RAG 知识库已加载: {len(self._chunks)} 个文档块，来自 {len(md_files)} 个文件")
        return self._chunks


class OniRagSearchTool(BaseTool):
    """
    《缺氧》本地知识库搜索工具。
    基于本地 RAG 数据库，通过关键词匹配检索游戏攻略、物品属性、建筑信息等内容。
    """

    name = "oni_rag_search"
    description = (
        "从本地《缺氧》知识库中搜索游戏攻略信息，包括建筑、资源、植物、小动物、食物、"
        "复制人、科技树、房间、疾病、小行星、游戏机制、故事特质、教程等内容。"
        "当用户询问缺氧具体物品属性、合成配方、建筑用途、游戏机制时使用此工具。"
        "比联网 Wiki 查询更快更稳定。需注意其中URL不可靠且时效性欠佳（平均半年一更新）。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "搜索关键词，如'精炼金属'、'高压制氧'、'塑料'等"
            },
            "category": {
                "type": "string",
                "description": "可选的分类过滤，如'建筑'、'资源'、'植物'、'小动物'、'食物'、'复制人'、'科技'、'房间'、'疾病'、'小行星'",
                "default": ""
            },
            "top_k": {
                "type": "integer",
                "description": "返回结果数量（1-10），默认 5",
                "default": 5
            }
        },
        "required": ["query"],
    }

    # 共享加载器（类级别缓存）
    _loader: OniRagLoader = OniRagLoader()

    def _score_chunk(self, chunk: RagChunk, query: str) -> float:
        """
        计算文档块与查询的相关性分数。

        匹配规则：
        - 标题精确匹配: +10
        - 标题包含查询词: +5
        - 标签匹配: +3/个
        - 内容包含查询词: +1/次
        - section 匹配: +2
        """
        query_lower = query.lower()
        score = 0.0

        # 标题匹配（最高权重）
        title_lower = chunk.title.lower()
        if title_lower == query_lower:
            score += 10.0
        elif query_lower in title_lower:
            score += 5.0
        elif any(word in title_lower for word in query_lower.split()):
            score += 2.0

        # 标签匹配
        for tag in chunk.tags:
            tag_lower = tag.lower()
            if query_lower == tag_lower:
                score += 3.0
            elif query_lower in tag_lower or tag_lower in query_lower:
                score += 2.0

        # section 匹配
        section_lower = chunk.section.lower()
        if section_lower and (query_lower == section_lower or query_lower in section_lower):
            score += 2.0

        # 内容匹配
        content_lower = chunk.content.lower()
        score += content_lower.count(query_lower) * 1.0
        # 对查询中的每个词也加分
        for word in query_lower.split():
            if len(word) > 1:
                score += content_lower.count(word) * 0.5

        return score

    def _format_chunk(self, chunk: RagChunk, rank: int, score: float) -> str:
        """格式化单个文档块为输出文本"""
        lines = [f"[{rank}] {chunk.title}"]
        if chunk.section:
            lines[-1] += f" - {chunk.section}"
        if chunk.category:
            lines.append(f"    分类: {chunk.category}")
        lines.append(f"    来源: {chunk.source_url or chunk.file_path}")

        # 截取内容前 600 字符
        content_preview = chunk.content[:600].strip()
        if content_preview:
            lines.append(f"    内容:\n{content_preview}")
        return "\n".join(lines)

    async def execute(self, query: str, category: str = "", top_k: int = 5, **kwargs) -> str:  # type: ignore[override]
        """
        执行 RAG 知识库搜索。

        Args:
            query: 搜索关键词
            category: 可选的分类过滤
            top_k: 返回结果数量

        Returns:
            格式化后的搜索结果文本
        """
        logger.info(f"[OniRagSearchTool] 开始搜索，关键词: {query}, 分类: {category}, top_k: {top_k}")

        try:
            # 空查询直接返回
            if not query or not query.strip():
                return "请输入有效的搜索关键词。"

            # 限制 top_k
            top_k = max(1, min(10, int(top_k)))

            # 加载文档块
            chunks = self._loader.load()
            if not chunks:
                return "本地知识库尚未加载，请稍后再试。"

            # 按分类过滤
            if category:
                category_lower = category.lower().strip()
                # 支持模糊分类名匹配
                category_map = {
                    "建筑": ["建筑", "buildings", "01_buildings"],
                    "资源": ["资源", "resources", "02_resources"],
                    "植物": ["植物", "plants", "03_plants"],
                    "小动物": ["小动物", "critters", "动物", "04_critters"],
                    "食物": ["食物", "food", "05_food"],
                    "复制人": ["复制人", "duplicants", "06_duplicants"],
                    "科技": ["科技", "technology", "07_technology"],
                    "房间": ["房间", "rooms", "08_rooms"],
                    "疾病": ["疾病", "diseases", "09_diseases"],
                    "小行星": ["小行星", "asteroids", "11_asteroids"],
                }
                matched_aliases: list[str] | None = None
                for cat_key, aliases in category_map.items():
                    if category_lower in [a.lower() for a in aliases]:
                        matched_aliases = [cat_key, *aliases]
                        break
                if matched_aliases:
                    chunks = [
                        c for c in chunks
                        if any(ma in c.category for ma in matched_aliases)
                        or any(ma in c.file_path for ma in matched_aliases)
                    ]
                else:
                    # 直接按文件路径过滤
                    chunks = [
                        c for c in chunks
                        if category_lower in c.file_path.lower() or category_lower in c.category.lower()
                    ]

                if not chunks:
                    return f"分类「{category}」下未找到相关内容。"

            # 计算分数并排序
            scored: list[tuple[float, RagChunk]] = []
            for chunk in chunks:
                score = self._score_chunk(chunk, query)
                if score > 0:
                    scored.append((score, chunk))

            # 按分数降序排列
            scored.sort(key=lambda x: (-x[0], x[1].title))
            top_results = scored[:top_k]

            if not top_results:
                # 尝试更宽松的匹配：用查询中的每个单字（CJK 场景按字符匹配）
                retry_words = [w for w in query if w.strip()]
                if retry_words and len(retry_words) <= len(query):
                    for chunk in chunks:
                        score = 0
                        for w in retry_words:
                            if w in chunk.title or w in chunk.content:
                                score += 0.5
                        if score > 0:
                            top_results.append((score, chunk))
                    top_results.sort(key=lambda x: -x[0])
                    top_results = top_results[:top_k]

            if not top_results:
                return f"未找到与「{query}」相关的知识。可以尝试使用 oni_wiki 工具进行联网查询。"

            # 格式化输出
            output_parts = [f"找到 {len(top_results)} 个相关结果（共检索 {len(chunks)} 个文档块）：\n"]
            for i, (score, chunk) in enumerate(top_results, 1):
                output_parts.append(self._format_chunk(chunk, i, score))

            result = "\n\n".join(output_parts)
            logger.info(f"[OniRagSearchTool] 搜索完成，返回 {len(top_results)} 条结果")
            return result

        except Exception as e:
            logger.error(f"[OniRagSearchTool] 搜索失败: {e}", exc_info=True)
            return f"知识库搜索异常: {e!s}"


# 模块级单例
oni_rag_search_tool = OniRagSearchTool()
