"""
Read Gate Lite — 工具结果去重模块。

对 Agent 工具返回的内容做 hash 比对，避免重复内容占用 token。
per-conversation 级别缓存，TTL 300s。

用法：
    from core.services.read_gate import read_gate

    # 在工具结果返回时检查去重
    result, cached = read_gate.check("conv_123", "some content here", "tool_result_key")
    # 返回：(去重后的内容, 是否命中缓存)

    read_gate.cleanup("conv_123")  # 会话结束时清理

对应 Firefly: pkg/readgate/gate.go (简化版，per-conversation 而非 per-scope)
"""

import hashlib
import time

from cachetools import TTLCache

__all__ = ["ReadGate", "read_gate"]

# 每个 conversation 的缓存 TTL（秒）
_CACHE_TTL = 300
# 每个 conversation 的最大缓存条目数
_MAX_CACHE_SIZE = 1024
# 同时缓存的 conversation 数上限（防止 _caches 无界增长）
_MAX_CONVERSATION_CACHES = 512
# 摘要截取长度
_SUMMARY_MAX_CHARS = 200


class ReadGate:
    """工具结果去重门。

    对 Agent 工具返回的内容做 hash 去重，减少重复内容的 token 浪费。
    使用 cachetools.TTLCache 实现 per-conversation 的自动过期缓存。
    """

    def __init__(self) -> None:
        # conversation_id → TTLCache[str, dict]
        # 内层 cache: cache_key → {"hash": str, "summary": str, "timestamp": float}
        self._caches: dict[str, TTLCache] = {}

    def _get_or_create_cache(self, conversation_id: str) -> TTLCache:
        """获取或创建 conversation 对应的缓存"""
        cache = self._caches.get(conversation_id)
        if cache is None:
            # 触顶时先清理过期条目，仍满则淘汰最久未访问的 conversation，
            # 保证 _caches 不会因会话累积而无界增长
            if len(self._caches) >= _MAX_CONVERSATION_CACHES:
                self.clear_expired()
            if len(self._caches) >= _MAX_CONVERSATION_CACHES:
                self._caches.pop(next(iter(self._caches)), None)
            cache = TTLCache(maxsize=_MAX_CACHE_SIZE, ttl=_CACHE_TTL)
            self._caches[conversation_id] = cache
        return cache

    @staticmethod
    def _compute_hash(content: str) -> str:
        """计算内容的 SHA256 hash"""
        return hashlib.sha256(content.encode("utf-8")).hexdigest()

    @staticmethod
    def _make_summary(content: str) -> str:
        """取 content 前 200 字符，去除换行符"""
        stripped = content.replace("\n", " ").replace("\r", " ")
        return stripped[:_SUMMARY_MAX_CHARS]

    def check(self, conversation_id: str, content: str, cache_key: str = "") -> tuple[str, bool]:
        """检查工具结果是否需要去重。

        Args:
            conversation_id: 会话 ID
            content: 工具返回的原始内容
            cache_key: 备注键（如 tool_call_id），仅作日志/调试用途。
                不以其为缓存键：tool_call_id 由 Provider 每轮生成、全局唯一，
                若以它为键则同一内容的记录永远不会被再次命中，去重失效。

        Returns:
            (去重后的内容, 是否命中缓存)
            - 内容哈希相同（缓存命中）→ ([unchanged] {summary}, True)
            - 没有旧记录 → (content, False) + 记录哈希
        """
        content_hash = self._compute_hash(content)
        summary = self._make_summary(content)
        cache = self._get_or_create_cache(conversation_id)

        # 缓存键绑定内容哈希而非 cache_key：
        # 旧实现以 tool_call_id 为键（每次调用唯一），cache.get() 永远 miss，
        # hash 去重分支不可达、缓存条目只会累积永不命中，去重形同虚设。
        old_record = cache.get(content_hash)

        if old_record is not None and old_record["hash"] == content_hash:
            # 内容哈希一致 → 返回摘要
            return f"[unchanged] {old_record['summary']}", True

        # 更新缓存
        cache[content_hash] = {
            "hash": content_hash,
            "summary": summary,
            "timestamp": time.time(),
        }

        # 没有旧记录 → 返回全量内容
        return content, False

    def cleanup(self, conversation_id: str) -> None:
        """会话结束时清理该 conversation 的缓存，释放内存。"""
        self._caches.pop(conversation_id, None)

    def clear_expired(self) -> None:
        """清理所有已过期的缓存条目。

        TTLCache 会自动移除过期条目，此方法用于显式触发清理，
        在需要主动回收内存时调用。同时移除已清空的 conversation
        缓存本身，避免 _caches 字典随会话累积无界增长。
        """
        empty_conv_ids: list[str] = []
        for conv_id, cache in self._caches.items():
            cache.expire()
            if len(cache) == 0:
                empty_conv_ids.append(conv_id)
        for conv_id in empty_conv_ids:
            self._caches.pop(conv_id, None)


# 模块级单例
read_gate = ReadGate()
