# core/tools/oni_rag_search.py
"""
《缺氧》本地 RAG 知识库搜索工具（Agent 可调用）。

以 data/oni_rag/**/*.md 明文 Markdown 为唯一事实来源（SSOT）：
运行时经 utils/oni_rag.OniRagLoader 解析为文档块，基于关键词打分检索，
无二进制索引、无 JSON 缓存；文件修改后 loader 按 mtime 签名自动热加载。

本文件仅包含工具本体（OniRagSearchTool）；读取层（RagChunk / OniRagLoader）
见 utils/oni_rag.py，写入层（就地更新 / 追加 / API→Markdown）见
utils/oni_rag_writer.py。
"""

from base.tool_base import BaseTool
from utils.infra.logger import logger
from utils.oni_rag import OniRagLoader, RagChunk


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

    # 共享加载器（类级别缓存，mtime 签名自动热加载）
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
