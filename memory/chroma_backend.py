# memory/chroma_backend.py
"""
ChromaDB 向量检索后端

基于 ChromaDB HTTP Client 的向量检索记忆实现，需要独立的 Docker 服务支持。
这是非默认后端，用户需自行部署 ChromaDB 容器并配置 chromadb_host/port。

与文件后端（FileMemoryBackend）共享 MemoryBackend ABC 接口，
通过 core/services/memory.py 的 MemoryService 门面统一切换。
"""

import os
import time
import math
import asyncio
from typing import List, Dict, Any, Optional

import httpx
import chromadb
from cachetools import TTLCache
from openai import OpenAI

from core.config_view import ChromaMemoryConfig
from memory.base import MemoryBackend
from utils.infra.cache_registry import register_cache_cleaner
from utils.infra.logger import logger
from utils.throttle import common_retry_with_5xx
from utils.infra.circuit_breaker import CircuitBreaker, register_cb
from utils.infra.errors import CircuitBreakerOpenError

_embedding_cache = None


def _get_embedding_cache(cfg = None) -> TTLCache:
    global _embedding_cache
    if _embedding_cache is None:
        _cfg = cfg or ChromaMemoryConfig.from_global()
        _embedding_cache = TTLCache(maxsize=_cfg.embedding_cache_size, ttl=_cfg.embedding_cache_ttl)
    return _embedding_cache


def _clear_embedding_cache():
    cache = _get_embedding_cache()
    old_count = len(cache)
    cache.clear()
    logger.debug(f"已清理嵌入向量缓存，清除了 {old_count} 条记录")


register_cache_cleaner(_clear_embedding_cache)


class ChromaMemoryBackend(MemoryBackend):
    _config_cls = ChromaMemoryConfig
    _summary_task = None

    def __init__(self, db_path: str = "", cfg = None):
        super().__init__(cfg)
        self._client = None
        self._collection = None
        self._embedding_client = None
        self._db_path = db_path
        self._initialized = False
        self._init_lock = asyncio.Lock()
        self._init_task = None
        _cfg = self._get_cfg()
        self._embedding_cache = _get_embedding_cache(_cfg)
        self._chromadb_cb = CircuitBreaker("chromadb", threshold=3, window=120.0, cooldown=60.0)
        self._dashscope_cb = CircuitBreaker("dashscope", threshold=5, window=120.0, cooldown=60.0)
        self._collection_lock = asyncio.Lock()
        register_cb("chromadb", self._chromadb_cb)
        register_cb("dashscope", self._dashscope_cb)
        # 不再在 __init__ 中同步调用 _init()，改为惰性初始化

    async def _ensure_initialized(self):
        if self._initialized:
            return
        async with self._init_lock:
            if self._initialized:
                return
            await self._async_init()
            self._initialized = True

    async def _async_init(self):
        """
        异步初始化 ChromaDB 后端。

        连接策略：
          - 指数退避重试：最多 5 次尝试，间隔 2s（固定间隔而非指数退避，
            因为 chromadb.HttpClient 建立连接本身耗时，缩短总等待时间）
          - 惰性初始化：不在 __init__ 中调用，推迟到第一次操作时触发
            （由 _ensure_initialized() 双检锁调用）
          - 熔断保护：连接成功后初始化两个熔断器（chromadb / dashscope）
            — 见 __init__ 中的 self._chromadb_cb / self._dashscope_cb

        嵌入缓存策略：
          - 使用 TTLCache（见 _get_embedding_cache()）
          - key = 原始文本（精确匹配），value = 嵌入向量
          - 缓存大小和 TTL 由 ChromaMemoryConfig.embedding_cache_size / ttl 控制
          - 热重载时通过 register_cache_cleaner 注册的 _clear_embedding_cache 清理
        """
        cfg = self._get_cfg()
        if self._db_path:
            os.makedirs(self._db_path, exist_ok=True)
        max_retries = 5
        for attempt in range(1, max_retries + 1):
            try:
                self._client = await asyncio.to_thread(
                    chromadb.HttpClient,
                    host=cfg.chromadb_host,
                    port=cfg.chromadb_port,
                )
                heartbeat = await asyncio.to_thread(self._client.heartbeat)
                logger.info(f"ChromaDB 服务心跳正常 (attempt {attempt}): {heartbeat}")
                break
            except Exception as e:
                logger.warning(f"ChromaDB 连接失败 (attempt {attempt}/{max_retries}): {e}")
                if attempt == max_retries:
                    raise RuntimeError(f"无法连接到 ChromaDB 服务: {e}")
                await asyncio.sleep(2)
        self._collection = await asyncio.to_thread(
            self._client.get_or_create_collection,  # type: ignore[union-attr]
            name="long_term_memory",
            metadata={"hnsw:space": "cosine"}
        )
        self._embedding_client = await asyncio.to_thread(
            OpenAI,
            api_key=cfg.dashscope_api_key,
            base_url=cfg.dashscope_embedding_base_url,
            timeout=30
        )
        logger.info(f"ChromaDB 后端初始化完成，向量模型：{cfg.dashscope_embedding_model}")
        if cfg.enable_long_term_memory and cfg.memory_summary_enable and ChromaMemoryBackend._summary_task is None:
            loop = asyncio.get_event_loop()
            if hasattr(self, '_memory_summary_loop'):
                ChromaMemoryBackend._summary_task = loop.create_task(self._memory_summary_loop())  # type: ignore[arg-type]
                logger.info("ChromaDB 记忆摘要任务已启动")

    async def close(self):
        if not self._initialized:
            return
        if ChromaMemoryBackend._summary_task and not ChromaMemoryBackend._summary_task.done():
            ChromaMemoryBackend._summary_task.cancel()
            try:
                await ChromaMemoryBackend._summary_task
            except asyncio.CancelledError:
                pass
            ChromaMemoryBackend._summary_task = None
            logger.info("ChromaDB 记忆摘要任务已停止")
        if hasattr(self, '_client') and self._client:
            try:
                if hasattr(self._client, 'close'):
                    self._client.close()  # type: ignore[union-attr]
            except Exception:
                pass
            self._client = None
        self._collection = None
        logger.info("ChromaMemoryBackend 已关闭")

    async def _chromadb_guard(self, operation_name: str, coro_factory):
        try:
            async with self._collection_lock:
                return await self._chromadb_cb.async_call(coro_factory)
        except CircuitBreakerOpenError:
            logger.warning(f"[chromadb] 熔断器打开，{operation_name} 被拒绝")
            raise

    async def health_check(self) -> bool:
        try:
            await self._ensure_initialized()
            if self._client is None:
                return False
            self._client.heartbeat()
            return True
        except Exception:
            return False

    @common_retry_with_5xx
    async def _get_embedding(self, text: str) -> List[float]:
        cached = self._embedding_cache.get(text)
        if cached is not None:
            return cached

        async def _call():
            cfg = self._get_cfg()
            url = f"{cfg.dashscope_embedding_base_url}/embeddings"
            headers = {
                "Authorization": f"Bearer {cfg.dashscope_api_key}",
                "Content-Type": "application/json"
            }
            payload = {
                "model": cfg.dashscope_embedding_model,
                "input": text,
                "dimensions": cfg.dashscope_embedding_dimensions
            }
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.post(url, json=payload, headers=headers)
                if resp.status_code != 200:
                    logger.error(f"嵌入 API 错误: {resp.status_code} - {resp.text[:200]}")
                    raise Exception(f"嵌入失败: HTTP {resp.status_code}")
                result = resp.json()
                return result["data"][0]["embedding"]

        try:
            embedding = await self._dashscope_cb.async_call(_call)
        except CircuitBreakerOpenError:
            logger.warning(f"[dashscope] 熔断器打开，嵌入请求被拒绝，text={text[:40]}...")
            raise

        self._embedding_cache[text] = embedding
        return embedding

    async def add(self, conversation_id: str, role: str, content: str, metadata: Optional[Dict[str, Any]] = None):
        await self._ensure_initialized()
        assert self._collection is not None
        if not content or not content.strip():
            return
        try:
            embedding = await self._get_embedding(content)
            doc_id = f"{conversation_id}_{int(time.time()*1000)}_{role}"
            meta = {
                "conversation_id": conversation_id,
                "role": role,
                "type": role if role in ('user', 'assistant') else 'summary',
                "timestamp": time.time(),
                "importance": 0,
                "access_count": 0,
                "last_access": time.time(),
                "content_preview": content[:40] + "..." if len(content) > 40 else content
            }
            if metadata:
                for key in ['user_id', 'user_name']:
                    if key in metadata:
                        meta[key] = metadata[key]

            async def _add_to_collection():
                assert self._collection is not None
                self._collection.add(
                    embeddings=[embedding],
                    documents=[content],
                    metadatas=[meta],
                    ids=[doc_id]
                )
                return doc_id

            await self._chromadb_guard("添加记忆", _add_to_collection)
            logger.debug(f"已添加记忆：{doc_id}")
        except CircuitBreakerOpenError:
            logger.debug(f"[chromadb] 熔断器打开，跳过记忆添加，conversation={conversation_id}")
        except Exception as e:
            logger.error(f"添加记忆失败: {e}")

    async def search(self, conversation_id: str, query: str, top_k: int = 5, source_type: Optional[str] = None, sort_mode: str = "balanced") -> List[str]:
        await self._ensure_initialized()
        assert self._collection is not None
        if not query or not query.strip():
            return []
        try:
            cfg = self._get_cfg()
            query_emb = await self._get_embedding(query)
            now = time.time()
            where_filters = [
                {"conversation_id": conversation_id},
                {"type": {"$ne": "summary"}},
                {"timestamp": {"$lt": now - cfg.memory_search_recent_exclude_seconds}}
            ]
            if source_type:
                where_filters.append({"type": source_type})

            async def _query_collection():
                assert self._collection is not None
                return self._collection.query(
                    query_embeddings=[query_emb],
                    n_results=top_k * 2,
                    where={"$and": where_filters}
                )

            results = await self._chromadb_guard("检索记忆", _query_collection)
            documents = results['documents'][0]
            metadatas = results['metadatas'][0]
            distances = results['distances'][0]

            combined = []
            for doc, meta, dist in zip(documents, metadatas, distances):
                sim_score = 1 - dist

                if sort_mode == "relevance":
                    combined.append((sim_score, doc))
                    continue

                age_days = (now - meta.get('timestamp', now)) / 86400
                time_score = math.exp(-0.1 * age_days)
                importance = meta.get('importance', 0)
                access_count = meta.get('access_count', 0)
                role_bonus = cfg.memory_rank_role_bonus if meta.get('role') == 'assistant' else 0.0

                time_weight = cfg.memory_rank_weight_time
                importance_weight = cfg.memory_rank_weight_importance
                if sort_mode == "time":
                    time_weight *= 2
                elif sort_mode == "importance":
                    importance_weight *= 2

                final_score = (
                    cfg.memory_rank_weight_sim * sim_score +
                    time_weight * time_score +
                    importance_weight * importance +
                    cfg.memory_rank_weight_access * math.log1p(access_count) +
                    role_bonus
                )
                combined.append((final_score, doc))

            combined.sort(key=lambda x: x[0], reverse=True)
            result = [doc for _, doc in combined[:top_k]]
            logger.debug(f"[Memory] ChromaDB 搜索 | sort_mode={sort_mode} | query={query[:30]} | 结果={len(result)}")
            return result

        except CircuitBreakerOpenError:
            logger.debug("[chromadb] 熔断器打开，跳过搜索")
            return []
        except Exception as e:
            logger.error(f"ChromaDB 检索失败: {e}")
            return []

    async def search_adaptive(self, conversation_id: str, query: str, effort: str = "low") -> List[str]:
        cfg = self._get_cfg()
        if not cfg.enable_long_term_memory:
            return []
        if effort == "low":
            top_k = cfg.effort_low_memory_top_k
            return await self.search(conversation_id, query, top_k)
        elif effort == "medium":
            top_k = cfg.effort_medium_memory_top_k
            return await self.search(conversation_id, query, top_k)
        else:
            top_k = cfg.effort_high_memory_top_k
            if cfg.rag_enable_multi_recall:
                all_docs = set()
                sort_modes = ["time", "importance", "relevance"]
                for sort_mode in sort_modes:
                    docs = await self.search(conversation_id, query, top_k, sort_mode=sort_mode)
                    all_docs.update(docs)
                return list(all_docs)
            return await self.search(conversation_id, query, top_k)

    async def get_stats(self) -> dict:
        await self._ensure_initialized()
        assert self._collection is not None
        try:
            count = self._collection.count()
            return {
                "backend": "chromadb",
                "total_indexed": count,
            }
        except Exception:
            return {
                "backend": "chromadb",
                "total_indexed": 0,
            }

    async def get_conversation_ids(self):
        await self._ensure_initialized()
        assert self._collection is not None
        try:
            all_data = self._collection.get(include=["metadatas"]) or {}
            conv_map = {}
            for meta in all_data.get("metadatas", []):  # type: ignore[union-attr]
                cid = meta.get("conversation_id", "")
                ts = float(meta.get("timestamp", 0) or 0)  # type: ignore[arg-type]
                if cid not in conv_map:
                    conv_map[cid] = {"conversation_id": cid, "count": 0, "latest_ts": 0}
                conv_map[cid]["count"] += 1
                if ts > conv_map[cid]["latest_ts"]:
                    conv_map[cid]["latest_ts"] = ts
            return sorted(conv_map.values(), key=lambda x: x["latest_ts"], reverse=True)
        except Exception as e:
            logger.error(f"ChromaDB 获取会话列表失败: {e}")
            return []

    async def list_memories(self, conversation_id: Optional[str] = None, page: int = 1, page_size: int = 20, keyword: Optional[str] = None, role: Optional[str] = None, sort_order: str = "desc") -> dict:
        await self._ensure_initialized()
        assert self._collection is not None
        try:
            where_clause = {}
            if conversation_id:
                where_clause["conversation_id"] = conversation_id
            if role:
                where_clause["role"] = role
            all_data = self._collection.get(
                where=where_clause if where_clause else None,
                include=["documents", "metadatas"],
            ) or {}
            ids = all_data.get("ids", [])
            docs = all_data.get("documents") or []
            metas = all_data.get("metadatas") or []

            combined = []
            for i in range(len(ids)):
                content = docs[i] if i < len(docs) else ""
                meta = metas[i] if i < len(metas) else {}
                if keyword and keyword.lower() not in content.lower():
                    continue
                combined.append({
                    "id": ids[i],
                    "content": content,
                    "metadata": {
                        "conversation_id": meta.get("conversation_id", ""),
                        "role": meta.get("role", ""),
                        "type": meta.get("type", ""),
                        "timestamp": meta.get("timestamp", 0.0),
                        "content_preview": content[:40] + "..." if len(content) > 40 else content,
                    },
                })

            combined.sort(key=lambda x: x["metadata"]["timestamp"], reverse=(sort_order == "desc"))
            total = len(combined)
            start = (page - 1) * page_size
            end = start + page_size
            items = combined[start:end]
            return {"items": items, "total": total, "page": page, "page_size": page_size}
        except Exception as e:
            logger.error(f"ChromaDB 列出记忆失败: {e}")
            return {"items": [], "total": 0, "page": page, "page_size": page_size}

    async def delete_memory(self, memory_id: str) -> bool:
        await self._ensure_initialized()
        assert self._collection is not None
        try:
            self._collection.delete(ids=[memory_id])
            return True
        except Exception as e:
            logger.error(f"ChromaDB 删除记忆失败 {memory_id}: {e}")
            return False

    async def update_memory(self, memory_id: str, new_content: str) -> bool:
        await self._ensure_initialized()
        assert self._collection is not None
        try:
            self._collection.update(ids=[memory_id], documents=[new_content])
            return True
        except Exception as e:
            logger.error(f"ChromaDB 更新记忆失败 {memory_id}: {e}")
            return False

    async def count(self) -> int:
        await self._ensure_initialized()
        assert self._collection is not None
        try:
            return self._collection.count()
        except Exception:
            return 0

    async def get_personality_text(self, user_id: str = "") -> str:
        return ""

    def export_all(self) -> List[Dict[str, Any]]:
        return []
