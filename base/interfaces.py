# base/interfaces.py
"""
服务接口定义（Protocol）。

本项目全面采用 PEP 544 Protocol 定义服务接口，实现隐式类型检查：
  - 各服务实现类无需显式继承接口，只需满足方法签名即可
  - runtime_checkable 装饰的 Protocol 可在运行时用 isinstance() 判断
  - 所有方法签名是 SSOT，文档以注释形式标注参数/返回值含义

使用方式：
  from base.interfaces import LLMService, MemoryService
  # 类型注解即可，实现类自动满足接口
  llm: LLMService = my_llm_implementation()

关联文档：
  - 服务注册：base/service_registry.py（Services.llm() 等类型化访问器）
  - 接口实现：core/services/ 下的各服务类
"""

from typing import Protocol, List, Dict, Any, Optional, Tuple, runtime_checkable


class LLMService(Protocol):
    """大语言模型（LLM）服务接口。

    封装与 LLM API 的通信，支持多模型路由、自适应路由评估和缓存监控。
    实现类见 core/services/llm.py。
    """

    async def call(self, messages: List[Dict[str, str]], model: str, **kwargs) -> str:
        """调用 LLM 生成回复。

        Args:
            messages: OpenAI 格式的消息列表 [{"role": "user", "content": "..."}, ...]
            model: 模型名称（如 "deepseek-v4-flash"）
            **kwargs: 额外参数（temperature, max_tokens, response_format 等）

        Returns:
            模型生成的文本回复

        Raises:
            OpenAIError: API 调用失败或超时时抛出
        """
        ...

    async def adaptive_router(self, query: str, send_func=None) -> tuple[int, str, bool]:
        """自适应路由：评估用户消息的复杂度、effort 级别和安全性。

        使用低延迟模型快速分类消息，决定走简单回复、Agent 模式、还是拦截。

        Args:
            query: 用户消息文本
            send_func: 可选，用于在路由过程中发送中间提示

        Returns:
            (复杂度等级, effort级别, 是否为注入攻击)
            复杂度: 0=简单, 1=中等, 2=复杂
            effort: "low" | "medium" | "high" — 由 complexity 初始映射
            注入: True=检测到提示注入
        """
        ...


class MemoryService(Protocol):
    """长期记忆服务接口。

    提供对话记忆的存储、检索和管理能力。
    后端可切换（FileMemory / ChromaDB），接口保持一致。
    实现类见 core/services/memory.py（门面模式）及 memory/ 下各后端。
    """

    async def add(self, conversation_id: str, role: str, content: str, metadata: Optional[Dict[str, Any]] = None):
        """添加一条记忆记录。

        Args:
            conversation_id: 会话唯一标识（如 "group_123456"）
            role: 消息角色（"user" / "assistant" / "system"）
            content: 消息文本内容
            metadata: 附加元数据（时间戳、消息ID、来源等）
        """
        ...

    async def search(self, conversation_id: str, query: str, top_k: int = 5, source_type: Optional[str] = None) -> List[str]:
        """检索与查询最相关的记忆条目。

        Args:
            conversation_id: 会话ID，限定检索范围
            query: 查询文本（语义相似度匹配）
            top_k: 返回的最相关结果数
            source_type: 可选，限定检索来源类型

        Returns:
            相关记忆文本列表，按相关性降序排列
        """
        ...

    async def search_adaptive(self, conversation_id: str, query: str, effort: str = "low") -> List[str]:
        """自适应检索：根据 effort 级别动态调整检索策略。

        简单问题（effort="low"）使用较少 top_k 快速检索，
        复杂问题（effort="high"）使用更多 top_k 深度检索。

        Args:
            conversation_id: 会话ID
            query: 查询文本
            effort: effort 级别（"low" | "medium" | "high"）

        Returns:
            相关记忆文本列表
        """
        ...

    async def search_by_entity(self, query: str, conversation_id: str = "", top_k: int = 5) -> List[str]:
        """基于实体关系的精确检索。

        利用从对话中提取的实体关系图，精确匹配相关记忆。
        仅支持具有实体提取能力的后端（FileMemory）。

        Args:
            query: 查询文本
            conversation_id: 会话ID，为空时全局检索
            top_k: 返回结果数

        Returns:
            相关记忆文本列表
        """
        ...

    async def get_stats(self) -> dict:
        """获取记忆系统的运行统计信息。

        Returns:
            {"total_memories": int, "total_conversations": int,
             "storage_size_mb": float, "backend": str, ...}
        """
        ...

    @property
    def supports_personality(self) -> bool:
        """是否支持人格记忆（角色设定持久化）。"""
        ...

    async def get_personality_text(self, user_id: str = "") -> str:
        """获取当前用户的人格记忆文本（角色设定描述）。

        Args:
            user_id: 用户ID，为空时获取全局人格设定

        Returns:
            人格记忆文本，为空表示无设定
        """
        ...

    async def append_user_fact(self, user_id: str, user_name: str, content: str) -> None:
        """追加一条用户事实到人格记忆。

        用于在对话中动态学习关于用户的个性化信息。

        Args:
            user_id: 用户ID
            user_name: 用户昵称
            content: 事实描述文本（如"用户喜欢猫"）
        """
        ...


@runtime_checkable
class MemoryAdminService(Protocol):
    """记忆管理接口（管理员操作）。

    提供对话列表浏览、记忆条目增删改查等管理功能。
    运行时可通过 isinstance() 检查服务实例是否支持管理操作。
    """

    async def get_conversation_ids(self) -> List[Dict[str, Any]]:
        """获取所有会话ID列表。

        Returns:
            [{"conversation_id": str, "message_count": int, "last_time": float}, ...]
        """
        ...

    async def list_memories(self, conversation_id: Optional[str] = None, page: int = 1, page_size: int = 20, keyword: Optional[str] = None, role: Optional[str] = None, sort_order: str = "desc") -> dict:
        """分页查询记忆条目。

        Args:
            conversation_id: 限定会话ID，None 时查询所有
            page: 页码（从1开始）
            page_size: 每页条数
            keyword: 关键词过滤
            role: 角色过滤（"user"/"assistant"）
            sort_order: 排序方向 "desc"/"asc"

        Returns:
            {"items": [...], "total": int, "page": int, "page_size": int}
        """
        ...

    async def delete_memory(self, memory_id: str) -> bool:
        """删除指定记忆条目。

        Returns: 是否删除成功
        """
        ...

    async def update_memory(self, memory_id: str, new_content: str) -> bool:
        """更新指定记忆条目的内容。

        Returns: 是否更新成功
        """
        ...


class OCRService(Protocol):
    """光学字符识别（OCR）服务接口。

    将图片中的文字提取为可读文本。
    当前使用百度云 OCR 实现。
    """

    async def extract_text(self, image_data: bytes) -> str:
        """从图片中提取文字。

        Args:
            image_data: 图片二进制数据（支持 JPEG/PNG/BMP）

        Returns:
            提取的文本内容，空字符串表示未识别到文字
        """
        ...


class AuditService(Protocol):
    """内容审核服务接口。

    对用户输入和 LLM 输出进行内容安全审核。
    当前使用百度云文本审核服务。
    """

    async def audit_text(self, text: str, audit_type: str = "input") -> tuple[bool, str, dict]:
        """审核文本内容的安全性。

        Args:
            text: 待审核的文本
            audit_type: 审核类型 "input"（用户输入）或 "output"（模型输出）

        Returns:
            (是否通过, 拒绝原因, 审核详情字典)
            通过时 (True, "", {})；不通过时 (False, 原因, 详情)
        """
        ...


class ImageCaptionService(Protocol):
    """图像描述服务接口。

    对图片内容生成自然语言描述。
    支持百度云、阿里云、自定义 API 等多 Provider。
    """

    async def caption_image(self, image_data: bytes) -> str | None:
        """生成图片的文字描述。

        Args:
            image_data: 图片二进制数据

        Returns:
            图片描述文本，None 表示描述失败
        """
        ...


class MemeService(Protocol):
    """表情包管理服务接口。

    提供表情包的增删查改操作，支持标签模糊匹配、使用统计、
    自动收集和随机抽取等功能。
    """

    async def get_by_tag(self, tag: str) -> Optional[str]:
        """根据标签查找表情包文件路径。

        Args:
            tag: 精确标签名

        Returns:
            表情包文件路径，None 表示未找到
        """
        ...

    async def add_meme(self, file_hash: str, file_path: str, source: str, group_id: Optional[int] = None, user_id: Optional[int] = None, tags: Optional[List[str]] = None) -> int:
        """添加表情包记录。

        Args:
            file_hash: 文件 SHA256 哈希
            file_path: 存储路径
            source: 来源标识（如 "auto_collect"）
            group_id: 来源群号
            user_id: 上传用户ID
            tags: 关联标签列表

        Returns:
            新增的表情包记录ID
        """
        ...

    async def check_hash_exists(self, file_hash: str) -> bool:
        """检查文件哈希是否已存在（去重）。

        Returns: 是否存在
        """
        ...

    async def get_meme_id_by_path(self, file_path: str) -> Optional[int]:
        """根据文件路径获取表情包 ID。

        Args:
            file_path: 表情包文件路径

        Returns:
            表情包 ID，未找到时返回 None
        """
        ...

    async def get_meme_info(self, meme_id: int) -> Optional[dict]:
        """获取表情包详情。

        Returns: 表情包信息字典或 None
        """
        ...

    async def update_tags(self, meme_id: int, new_tags: List[str]):
        """更新表情包标签。

        Args:
            meme_id: 表情包ID
            new_tags: 新标签列表（全覆盖替换）
        """
        ...

    async def increment_usage(self, file_path: str):
        """增加表情包使用次数统计。

        Args:
            file_path: 表情包文件路径
        """
        ...

    async def random_meme(self) -> Optional[str]:
        """随机返回一个表情包文件路径。

        Returns: 文件路径，None 表示无可用表情包
        """
        ...

    async def delete_meme(self, meme_id: int, delete_file: bool = False) -> bool:
        """删除表情包记录。

        Args:
            meme_id: 表情包ID
            delete_file: 是否同时删除磁盘文件

        Returns: 是否删除成功
        """
        ...

    async def add_meme_from_url(self, url: str, source: str, user_id: Optional[int] = None,
                                 group_id: Optional[int] = None, tags: Optional[List[str]] = None) -> int:
        """从 URL 下载并添加表情包。

        Args:
            url: 图片下载地址
            source: 来源标识
            user_id: 上传用户ID
            group_id: 来源群号
            tags: 关联标签列表

        Returns:
            新增的表情包记录ID
        """
        ...

    async def get_meme_by_tag_fuzzy(self, tag: str) -> Optional[str]:
        """模糊匹配标签查找表情包。

        支持部分匹配，返回最相似的表情包。

        Args:
            tag: 模糊标签名

        Returns:
            表情包文件路径，None 表示未找到
        """
        ...

    async def list_memes(self, page: int = 1, page_size: int = 10,
                         tag_filter: Optional[str] = None) -> Tuple[List[dict], int]:
        """分页列出表情包。

        Args:
            page: 页码
            page_size: 每页数量
            tag_filter: 标签过滤

        Returns:
            (表情包列表, 总记录数)
        """
        ...

    # 内部异步数据库连接（具体实现提供）
    def _get_conn(self) -> Any:
        """获取底层数据库连接（内部使用）。"""
        ...
