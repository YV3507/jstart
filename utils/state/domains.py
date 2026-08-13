# utils/state/domains.py
"""
全局可变状态域定义（由 utils/global_state/domains.py 迁移至此）

每个域类管理一个独立的状态领域，互不耦合。
GlobalState 组合（Composition）所有域类，通过属性委托暴露统一的接口。

utils/global_state/ 保留为向后兼容的 re-export 层。
"""

import asyncio
import gc
from collections import defaultdict, deque
from collections.abc import Callable
from typing import Any

from cachetools import TTLCache

from utils.infra.circuit_breaker import get_breakers, get_cb_lock, set_breakers
from utils.state import cache_cleaners as _cache_cleaners
from utils.state import cache_usage as _cache_usage
from utils.state import compaction as _compaction
from utils.state import conversation_store as _conversation_store
from utils.state import message_dedup as _message_dedup
from utils.state.compaction import CompactionHistoryEntry
from utils.throttle.throttle import (
    get_global_lock,
    get_global_requests,
    get_user_limits,
    get_user_locks,
    set_global_requests,
    set_user_limits,
    set_user_locks,
)


class _CacheCleanerDomain:
    """缓存清理器注册表域（委托到 utils.cache_cleaners）"""

    def __init__(self):
        self.cleaners: list[Callable[[], None]] = _cache_cleaners.get_cleaners()

    def register(self, cleaner: Callable[[], None]) -> None:
        _cache_cleaners.register(cleaner)

    def clear_all(self) -> int:
        return _cache_cleaners.clear_all()

    def reset(self) -> int:
        return _cache_cleaners.reset()


class _MessageDedupDomain:
    """消息去重域（代理到 utils.state.message_dedup 模块级状态）"""

    _PROXIED_ATTRS = {"processed_message_ids", "active_handlers", "handlers_lock"}

    def __getattribute__(self, name):
        if name in type(self)._PROXIED_ATTRS:
            return getattr(_message_dedup, name)
        return super().__getattribute__(name)

    def __setattr__(self, name, value):
        if name in type(self)._PROXIED_ATTRS:
            setattr(_message_dedup, name, value)
        else:
            super().__setattr__(name, value)

    def reset(self) -> dict[str, int]:
        return _message_dedup.reset()


class _ConversationDomain:
    """短期上下文域（代理到 utils.conversation_store 模块级状态）"""

    @property
    def context(self) -> dict[str, dict[str, Any]]:
        return _conversation_store.get_context()

    @context.setter
    def context(self, value: dict[str, dict[str, Any]]) -> None:
        _conversation_store.set_context(value)

    @property
    def lock(self) -> asyncio.Lock:
        return _conversation_store.get_lock()

    async def reset(self) -> int:
        return await _conversation_store.clear()


class _RateLimitDomain:
    """限流域（代理到 utils.throttle.throttle 模块级状态）"""

    @property
    def global_requests(self) -> deque:
        return get_global_requests()

    @global_requests.setter
    def global_requests(self, value: deque) -> None:
        set_global_requests(value)

    @property
    def global_lock(self) -> asyncio.Lock:
        return get_global_lock()

    @property
    def user_limits(self) -> defaultdict:
        return get_user_limits()

    @user_limits.setter
    def user_limits(self, value: defaultdict) -> None:
        set_user_limits(value)

    @property
    def user_locks(self) -> defaultdict:
        return get_user_locks()

    @user_locks.setter
    def user_locks(self, value: defaultdict) -> None:
        set_user_locks(value)

    def reset(self) -> dict[str, int]:
        sizes = {
            "global_requests": len(get_global_requests()),
            "user_limits": len(get_user_limits()),
        }
        get_global_requests().clear()
        get_user_limits().clear()
        get_user_locks().clear()
        return sizes


class _CircuitBreakerDomain:
    """熔断器注册表域（代理到 utils.infra.circuit_breaker 模块级状态）"""

    @property
    def breakers(self) -> dict:
        return get_breakers()

    @breakers.setter
    def breakers(self, value: dict) -> None:
        set_breakers(value)

    @property
    def lock(self) -> asyncio.Lock:
        return get_cb_lock()

    def reset(self) -> int:
        count = len(get_breakers())
        get_breakers().clear()
        return count


class _CacheUsageDomain:
    """LLM 缓存用量追踪域（委托到 utils.cache_usage.tracker）"""

    _PROXIED_ATTRS = {
        "total_requests", "cache_read_tokens", "cache_miss_tokens",
        "total_prompt_tokens", "total_completion_tokens", "low_hit_streak",
        "_recent_ratios",
    }

    def __getattribute__(self, name):
        if name in type(self)._PROXIED_ATTRS:
            return getattr(_cache_usage.tracker, name)
        return super().__getattribute__(name)

    def __setattr__(self, name, value):
        if name in type(self)._PROXIED_ATTRS:
            setattr(_cache_usage.tracker, name, value)
        else:
            super().__setattr__(name, value)

    def reset(self) -> dict[str, int]:
        return _cache_usage.tracker.reset()

    @property
    def hit_rate(self) -> float:
        return _cache_usage.tracker.hit_rate


class _CompactionDomain:
    """上下文压缩追踪域（委托到 utils.compaction）"""

    def __init__(self):
        pass

    @property
    def history(self):
        return _compaction.get_history()

    @history.setter
    def history(self, value):
        pass

    @property
    def backoff_count(self):
        return _compaction.get_backoff_count()

    @backoff_count.setter
    def backoff_count(self, value):
        pass

    @property
    def _lock(self):
        return _compaction.get_lock()

    def record(self, entry: CompactionHistoryEntry) -> None:
        _compaction.record(entry)

    def reset_backoff(self) -> None:
        _compaction.reset_backoff()

    def get_backoff_count(self) -> int:
        return _compaction.get_backoff_count()

    def get_latest(self) -> CompactionHistoryEntry | None:
        return _compaction.get_latest()

    def reset(self) -> int:
        return _compaction.reset()


class _WechatMappingDomain:
    """微信伪 QQ 映射域（代理到 adapters.wechat.event 模块级状态）

    微信 SDK 不返回消息 ID 与稳定用户 ID，运行期维护双向映射缓存。
    热重载时由 clear_mappings 清理，伪 QQ 号可确定性重建。
    延迟导入避免 utils.state ↔ adapters 的循环依赖。
    """

    @property
    def user_to_fake_qq(self) -> dict[str, int]:
        from adapters.wechat.event import _user_to_fake_qq
        return _user_to_fake_qq

    @property
    def fake_qq_to_user(self) -> dict[int, str]:
        from adapters.wechat.event import _fake_qq_to_user
        return _fake_qq_to_user

    def reset(self) -> dict[str, int]:
        from adapters.wechat.event import clear_mappings
        count = clear_mappings()
        return {"user_to_fake_qq": count, "fake_qq_to_user": count}

    @property
    def count(self) -> int:
        return len(self.user_to_fake_qq)


class _MermaidCacheDomain:
    """Mermaid 渲染缓存域（代理到 utils.text.mermaid_renderer 模块级状态）"""

    @property
    def cache(self) -> dict[str, str]:
        from utils.text.mermaid_renderer import _cache
        return _cache

    @property
    def code_cache(self) -> dict[str, str]:
        from utils.text.mermaid_renderer import _code_cache
        return _code_cache

    def reset(self) -> dict[str, int]:
        from utils.text.mermaid_renderer import _cache, _code_cache
        counts = {"cache": len(_cache), "code_cache": len(_code_cache)}
        _cache.clear()
        _code_cache.clear()
        return counts

    @property
    def count(self) -> int:
        return len(self.cache) + len(self.code_cache)


class _MemeMapDomain:
    """表情映射表域（代理到 utils.text.meme_utils 模块级状态）

    三张映射表以 data/memes/*.json 为持久化源，热重载时从磁盘重载
    （保留 WebUI 运行时编辑），而非清空。
    """

    @property
    def emoji_map(self) -> dict[str, str]:
        from utils.text.meme_utils import _TAG_EMOJI_MAP
        return _TAG_EMOJI_MAP

    @property
    def face_id_map(self) -> dict[str, int]:
        from utils.text.meme_utils import _TAG_FACE_ID_MAP
        return _TAG_FACE_ID_MAP

    @property
    def mface_map(self) -> dict[str, dict[str, str]]:
        from utils.text.meme_utils import _TAG_MFACE_MAP
        return _TAG_MFACE_MAP

    def reset(self) -> dict[str, int]:
        from utils.text.meme_utils import reload_meme_maps
        counts = {
            "emoji": len(self.emoji_map),
            "face": len(self.face_id_map),
            "mface": len(self.mface_map),
        }
        reload_meme_maps()
        return counts

    @property
    def count(self) -> int:
        return len(self.emoji_map) + len(self.face_id_map) + len(self.mface_map)


class GlobalState:
    """全局可变状态容器（单例），通过域对象组合管理各类状态"""

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._init()
        return cls._instance

    def _init(self):
        self.cache_cleaners_domain = _CacheCleanerDomain()
        self.message_dedup_domain = _MessageDedupDomain()
        self.conversation_domain = _ConversationDomain()
        self.rate_limit_domain = _RateLimitDomain()
        self.circuit_breaker_domain = _CircuitBreakerDomain()
        self.cache_usage_domain = _CacheUsageDomain()
        self.compaction_domain = _CompactionDomain()
        self.wechat_mapping_domain = _WechatMappingDomain()
        self.mermaid_cache_domain = _MermaidCacheDomain()
        self.meme_map_domain = _MemeMapDomain()

    # ── 向后兼容属性委托 ──────────────────────────────────────────

    @property
    def cache_cleaners(self) -> list[Callable[[], None]]:
        return self.cache_cleaners_domain.cleaners

    @cache_cleaners.setter
    def cache_cleaners(self, value):
        self.cache_cleaners_domain.cleaners = value

    @property
    def processed_message_ids(self) -> TTLCache | None:
        return self.message_dedup_domain.processed_message_ids

    @processed_message_ids.setter
    def processed_message_ids(self, value):
        self.message_dedup_domain.processed_message_ids = value

    @property
    def active_handlers(self) -> int:
        return self.message_dedup_domain.active_handlers

    @active_handlers.setter
    def active_handlers(self, value):
        self.message_dedup_domain.active_handlers = value

    @property
    def handlers_lock(self) -> asyncio.Lock:
        return self.message_dedup_domain.handlers_lock

    @property
    def conversation_context(self) -> dict[str, dict[str, Any]]:
        return self.conversation_domain.context

    @conversation_context.setter
    def conversation_context(self, value):
        self.conversation_domain.context = value

    @property
    def context_lock(self) -> asyncio.Lock:
        return self.conversation_domain.lock

    @property
    def global_requests(self) -> deque:
        return self.rate_limit_domain.global_requests

    @global_requests.setter
    def global_requests(self, value):
        self.rate_limit_domain.global_requests = value

    @property
    def global_lock(self) -> asyncio.Lock:
        return self.rate_limit_domain.global_lock

    @property
    def user_limits(self) -> defaultdict:
        return self.rate_limit_domain.user_limits

    @user_limits.setter
    def user_limits(self, value):
        self.rate_limit_domain.user_limits = value

    @property
    def user_locks(self) -> defaultdict:
        return self.rate_limit_domain.user_locks

    @user_locks.setter
    def user_locks(self, value):
        self.rate_limit_domain.user_locks = value

    @property
    def circuit_breakers(self) -> dict:
        return self.circuit_breaker_domain.breakers

    @circuit_breakers.setter
    def circuit_breakers(self, value):
        self.circuit_breaker_domain.breakers = value

    @property
    def cb_lock(self) -> asyncio.Lock:
        return self.circuit_breaker_domain.lock

    # ── 统一接口 ──────────────────────────────────────────────────

    def register_cleaner(self, cleaner: Callable[[], None]) -> None:
        self.cache_cleaners_domain.register(cleaner)

    def clear_all_caches(self) -> None:
        self.cache_cleaners_domain.clear_all()

    def register_circuit_breaker(self, name: str, breaker: Any) -> None:
        self.circuit_breaker_domain.breakers[name] = breaker

    @property
    def cache_usage(self) -> _CacheUsageDomain:
        return self.cache_usage_domain

    async def reset(self) -> dict[str, Any]:
        """清空所有域的状态并回收 GC，返回重置前的统计（热重载调用）。"""
        sizes = self.stats()
        self.cache_cleaners_domain.reset()
        self.message_dedup_domain.reset()
        await self.conversation_domain.reset()
        self.rate_limit_domain.reset()
        self.circuit_breaker_domain.reset()
        self.cache_usage_domain.reset()
        self.compaction_domain.reset()
        self.wechat_mapping_domain.reset()
        self.mermaid_cache_domain.reset()
        self.meme_map_domain.reset()
        gc.collect()
        return sizes

    async def reset_conversations(self) -> int:
        return await self.conversation_domain.reset()

    def reset_rate_limits(self) -> dict[str, int]:
        return self.rate_limit_domain.reset()

    def reset_message_dedup(self) -> dict[str, int]:
        return self.message_dedup_domain.reset()

    def reset_circuit_breakers(self) -> int:
        return self.circuit_breaker_domain.reset()

    @staticmethod
    def collect_garbage() -> int:
        return gc.collect()

    def stats(self) -> dict[str, int | float]:
        """汇总各状态域的当前规模统计（供 WebUI/健康检查展示）。"""
        return {
            "cache_cleaners": len(self.cache_cleaners_domain.cleaners),
            "processed_message_ids": len(self.message_dedup_domain.processed_message_ids) if self.message_dedup_domain.processed_message_ids else 0,
            "active_handlers": self.message_dedup_domain.active_handlers,
            "conversation_context": len(self.conversation_domain.context),
            "global_requests": len(self.rate_limit_domain.global_requests),
            "user_limits": len(self.rate_limit_domain.user_limits),
            "circuit_breakers": len(self.circuit_breaker_domain.breakers),
            "cache_total_requests": self.cache_usage_domain.total_requests,
            "cache_read_tokens": self.cache_usage_domain.cache_read_tokens,
            "cache_miss_tokens": self.cache_usage_domain.cache_miss_tokens,
            "cache_hit_rate_pct": round(self.cache_usage_domain.hit_rate, 1),
            "compaction_count": len(self.compaction_domain.history),
            "compaction_backoff": self.compaction_domain.backoff_count,
            "wechat_fake_qq_mappings": self.wechat_mapping_domain.count,
            "mermaid_cache_entries": self.mermaid_cache_domain.count,
            "meme_map_entries": self.meme_map_domain.count,
        }
