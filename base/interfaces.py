# base/interfaces.py
from typing import Protocol, List, Dict, Any, Optional, Tuple, runtime_checkable


class LLMService(Protocol):
    async def call(self, messages: List[Dict[str, str]], model: str, **kwargs) -> str:
        ...

    async def adaptive_router(self, query: str, send_func=None) -> tuple[int, bool]:
        ...


class MemoryService(Protocol):
    async def add(self, conversation_id: str, role: str, content: str, metadata: Optional[Dict[str, Any]] = None):
        ...

    async def search(self, conversation_id: str, query: str, top_k: int = 5, source_type: Optional[str] = None) -> List[str]:
        ...

    async def search_adaptive(self, conversation_id: str, query: str, complexity: int) -> List[str]:
        ...

    async def search_by_entity(self, query: str, conversation_id: str = "", top_k: int = 5) -> List[str]:
        ...

    async def get_stats(self) -> dict:
        ...

    @property
    def supports_personality(self) -> bool:
        ...

    async def get_personality_text(self, user_id: str = "") -> str:
        ...

    async def append_user_fact(self, user_id: str, user_name: str, content: str) -> None:
        ...


@runtime_checkable
class MemoryAdminService(Protocol):
    async def get_conversation_ids(self) -> List[Dict[str, Any]]:
        ...

    async def list_memories(self, conversation_id: Optional[str] = None, page: int = 1, page_size: int = 20, keyword: Optional[str] = None, role: Optional[str] = None, sort_order: str = "desc") -> dict:
        ...

    async def delete_memory(self, memory_id: str) -> bool:
        ...

    async def update_memory(self, memory_id: str, new_content: str) -> bool:
        ...


class OCRService(Protocol):
    async def extract_text(self, image_data: bytes) -> str:
        ...


class AuditService(Protocol):
    async def audit_text(self, text: str, audit_type: str = "input") -> tuple[bool, str, dict]:
        ...


class ImageCaptionService(Protocol):
    async def caption_image(self, image_data: bytes) -> str | None:
        ...


class MemeService(Protocol):
    async def get_by_tag(self, tag: str) -> Optional[str]:
        ...

    async def add_meme(self, file_hash: str, file_path: str, source: str, group_id: Optional[int] = None, user_id: Optional[int] = None, tags: Optional[List[str]] = None) -> int:
        ...

    async def check_hash_exists(self, file_hash: str) -> bool:
        ...

    async def get_meme_info(self, meme_id: int) -> Optional[dict]:
        ...

    async def update_tags(self, meme_id: int, new_tags: List[str]):
        ...

    async def increment_usage(self, file_path: str):
        ...

    async def random_meme(self) -> Optional[str]:
        ...

    async def delete_meme(self, meme_id: int, delete_file: bool = False) -> bool:
        ...

    async def add_meme_from_url(self, url: str, source: str, user_id: Optional[int] = None,
                                 group_id: Optional[int] = None, tags: Optional[List[str]] = None) -> int:
        ...

    async def get_meme_by_tag_fuzzy(self, tag: str) -> Optional[str]:
        ...

    async def list_memes(self, page: int = 1, page_size: int = 10,
                         tag_filter: Optional[str] = None) -> Tuple[List[dict], int]:
        ...

    # 内部异步数据库连接（具体实现提供）
    def _get_conn(self) -> Any:
        ...
