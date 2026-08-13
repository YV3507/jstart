#!/usr/bin/env python3
# tests/core/test_memory_service.py
"""
测试记忆服务初始化
"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Windows 上 Path("/tmp/...") 解析为 D:\tmp（可能无写权限），
# 统一改用系统临时目录承载测试文件写入。
_TMP_DIR = Path(tempfile.gettempdir())

from core.config_view import MemoryServiceConfig

_MOCK_MEMORY_CFG = MemoryServiceConfig(
    enable_long_term_memory=True,
    dashscope_api_key="test_dashscope_key",
    dashscope_embedding_model="text-embedding-v3",
    dashscope_embedding_base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
    chromadb_host="localhost",
    chromadb_port=8000,
    embedding_cache_size=100,
    embedding_cache_ttl=300,
    memory_search_recent_exclude_seconds=0,
)


class TestMemoryServiceInit(unittest.IsolatedAsyncioTestCase):

    @patch("memory.chroma_backend.chromadb.HttpClient")
    @patch("memory.chroma_backend.OpenAI")
    async def test_init_creates_chromadb_client(self, mock_openai, mock_chromadb):
        mock_client = MagicMock()
        mock_client.heartbeat.return_value = 1234567890
        mock_client.get_or_create_collection.return_value = MagicMock()
        mock_chromadb.return_value = mock_client

        from memory.chroma_backend import ChromaMemoryBackend
        service = ChromaMemoryBackend(db_path=str(_TMP_DIR / "test_memory"), cfg=_MOCK_MEMORY_CFG)
        await service._ensure_initialized()

        mock_chromadb.assert_called_once_with(
            host="localhost",
            port=8000,
        )

    @patch("memory.chroma_backend.chromadb.HttpClient")
    @patch("memory.chroma_backend.OpenAI")
    async def test_init_creates_collection(self, mock_openai, mock_chromadb):
        mock_client = MagicMock()
        mock_collection = MagicMock()
        mock_client.heartbeat.return_value = 1234567890
        mock_client.get_or_create_collection.return_value = mock_collection
        mock_chromadb.return_value = mock_client

        from memory.chroma_backend import ChromaMemoryBackend
        service = ChromaMemoryBackend(db_path=str(_TMP_DIR / "test_memory"), cfg=_MOCK_MEMORY_CFG)
        await service._ensure_initialized()

        mock_client.get_or_create_collection.assert_called_once_with(
            name="long_term_memory",
            metadata={"hnsw:space": "cosine"}
        )


class TestEmbeddingCache(unittest.TestCase):

    @patch("memory.chroma_backend.chromadb.HttpClient")
    @patch("memory.chroma_backend.OpenAI")
    def test_embedding_cache_created(self, mock_openai, mock_chromadb):
        from memory.chroma_backend import _get_embedding_cache

        mock_client = MagicMock()
        mock_client.heartbeat.return_value = 1234567890
        mock_chromadb.return_value = mock_client

        cache = _get_embedding_cache()
        self.assertIsNotNone(cache)
        self.assertGreater(cache.maxsize, 0)
        self.assertIsInstance(cache, type(cache))

    @patch("memory.chroma_backend.chromadb.HttpClient")
    @patch("memory.chroma_backend.OpenAI")
    def test_embedding_cache_clear_via_registry(self, mock_openai, mock_chromadb):
        from memory.chroma_backend import _clear_embedding_cache, _get_embedding_cache

        mock_client = MagicMock()
        mock_client.heartbeat.return_value = 1234567890
        mock_chromadb.return_value = mock_client

        cache = _get_embedding_cache()
        cache.clear()
        cache["test_key"] = "test_value"
        self.assertEqual(len(cache), 1)

        _clear_embedding_cache()
        self.assertEqual(len(cache), 0)


class TestMemoryServiceSearch(unittest.IsolatedAsyncioTestCase):

    @patch("memory.chroma_backend.chromadb.HttpClient")
    @patch("memory.chroma_backend.OpenAI")
    async def test_search_returns_results(self, mock_openai, mock_chromadb):
        mock_client = MagicMock()
        mock_collection = MagicMock()
        mock_client.heartbeat.return_value = 1234567890
        mock_client.get_or_create_collection.return_value = mock_collection
        mock_chromadb.return_value = mock_client

        from memory.chroma_backend import ChromaMemoryBackend
        service = ChromaMemoryBackend(db_path=str(_TMP_DIR / "test_memory"), cfg=_MOCK_MEMORY_CFG)
        service._client = mock_client
        service._collection = mock_collection
        service._initialized = True

        service._get_embedding = AsyncMock(return_value=[0.1, 0.2, 0.3])

        mock_collection.query.return_value = {
            "ids": [["id1", "id2"]],
            "documents": [["测试结果1", "测试结果2"]],
            "metadatas": [[{
                "timestamp": 1000000, "importance": 0.5,
                "access_count": 2, "role": "assistant",
                "conversation_id": "conv_001"
            }, {
                "timestamp": 1000001, "importance": 0.3,
                "access_count": 1, "role": "user",
                "conversation_id": "conv_001"
            }]],
            "distances": [[0.2, 0.4]]
        }
        mock_collection.get.return_value = {
            "ids": ["id1", "id2"],
            "metadatas": [{"access_count": 2}, {"access_count": 1}]
        }

        results = await service.search("conv_001", "测试查询", top_k=5)
        self.assertEqual(len(results), 2)
        self.assertIn("测试结果1", results)

    @patch("memory.chroma_backend.chromadb.HttpClient")
    @patch("memory.chroma_backend.OpenAI")
    async def test_search_empty_query_returns_empty(self, mock_openai, mock_chromadb):
        mock_client = MagicMock()
        mock_collection = MagicMock()
        mock_client.heartbeat.return_value = 1234567890
        mock_client.get_or_create_collection.return_value = mock_collection
        mock_chromadb.return_value = mock_client

        from memory.chroma_backend import ChromaMemoryBackend
        service = ChromaMemoryBackend(db_path=str(_TMP_DIR / "test_memory"), cfg=_MOCK_MEMORY_CFG)
        service._client = mock_client
        service._collection = mock_collection
        service._initialized = True

        results = await service.search("conv_001", "", top_k=5)
        self.assertEqual(results, [])

    @patch("memory.chroma_backend.chromadb.HttpClient")
    @patch("memory.chroma_backend.OpenAI")
    async def test_search_with_circuit_breaker_open(self, mock_openai, mock_chromadb):
        mock_client = MagicMock()
        mock_collection = MagicMock()
        mock_client.heartbeat.return_value = 1234567890
        mock_client.get_or_create_collection.return_value = mock_collection
        mock_chromadb.return_value = mock_client

        from memory.chroma_backend import ChromaMemoryBackend
        service = ChromaMemoryBackend(db_path=str(_TMP_DIR / "test_memory"), cfg=_MOCK_MEMORY_CFG)
        service._client = mock_client
        service._collection = mock_collection
        service._initialized = True

        service._chromadb_cb._record_failure()
        service._chromadb_cb._record_failure()
        service._chromadb_cb._record_failure()
        self.assertTrue(service._chromadb_cb.is_open)

        results = await service.search("conv_001", "test", top_k=5)
        self.assertEqual(results, [])


class TestMemoryServiceAdd(unittest.IsolatedAsyncioTestCase):

    @patch("memory.chroma_backend.chromadb.HttpClient")
    @patch("memory.chroma_backend.OpenAI")
    async def test_add_stores_memory(self, mock_openai, mock_chromadb):
        mock_client = MagicMock()
        mock_collection = MagicMock()
        mock_client.heartbeat.return_value = 1234567890
        mock_client.get_or_create_collection.return_value = mock_collection
        mock_chromadb.return_value = mock_client

        from memory.chroma_backend import ChromaMemoryBackend
        service = ChromaMemoryBackend(db_path=str(_TMP_DIR / "test_memory"), cfg=_MOCK_MEMORY_CFG)
        service._client = mock_client
        service._collection = mock_collection
        service._initialized = True

        service._get_embedding = AsyncMock(return_value=[0.1, 0.2, 0.3])

        await service.add("conv_001", "user", "测试消息", {"key": "val"})
        mock_collection.add.assert_called_once()

    @patch("memory.chroma_backend.chromadb.HttpClient")
    @patch("memory.chroma_backend.OpenAI")
    async def test_add_empty_content_skips(self, mock_openai, mock_chromadb):
        mock_client = MagicMock()
        mock_collection = MagicMock()
        mock_client.heartbeat.return_value = 1234567890
        mock_client.get_or_create_collection.return_value = mock_collection
        mock_chromadb.return_value = mock_client

        from memory.chroma_backend import ChromaMemoryBackend
        service = ChromaMemoryBackend(db_path=str(_TMP_DIR / "test_memory"), cfg=_MOCK_MEMORY_CFG)
        service._client = mock_client
        service._collection = mock_collection
        service._initialized = True

        await service.add("conv_001", "user", "")
        mock_collection.add.assert_not_called()

        await service.add("conv_001", "user", "   ")
        mock_collection.add.assert_not_called()

    @patch("memory.chroma_backend.chromadb.HttpClient")
    @patch("memory.chroma_backend.OpenAI")
    async def test_add_with_circuit_breaker_open(self, mock_openai, mock_chromadb):
        mock_client = MagicMock()
        mock_collection = MagicMock()
        mock_client.heartbeat.return_value = 1234567890
        mock_client.get_or_create_collection.return_value = mock_collection
        mock_chromadb.return_value = mock_client

        from memory.chroma_backend import ChromaMemoryBackend
        service = ChromaMemoryBackend(db_path=str(_TMP_DIR / "test_memory"), cfg=_MOCK_MEMORY_CFG)
        service._client = mock_client
        service._collection = mock_collection
        service._initialized = True
        service._embedding_client = MagicMock()

        service._chromadb_cb._record_failure()
        service._chromadb_cb._record_failure()
        service._chromadb_cb._record_failure()
        self.assertTrue(service._chromadb_cb.is_open)

        mock_emb = MagicMock()
        mock_emb.data = [MagicMock(embedding=[0.1, 0.2, 0.3])]
        service._embedding_client.embeddings.create.return_value = mock_emb

        await service.add("conv_001", "user", "测试")
        mock_collection.add.assert_not_called()


class TestMemoryServiceClose(unittest.IsolatedAsyncioTestCase):

    @patch("memory.chroma_backend.chromadb.HttpClient")
    @patch("memory.chroma_backend.OpenAI")
    async def test_close_cleans_up(self, mock_openai, mock_chromadb):
        mock_client = MagicMock()
        mock_collection = MagicMock()
        mock_client.heartbeat.return_value = 1234567890
        mock_client.get_or_create_collection.return_value = mock_collection
        mock_chromadb.return_value = mock_client

        from memory.chroma_backend import ChromaMemoryBackend
        service = ChromaMemoryBackend(db_path=str(_TMP_DIR / "test_memory"), cfg=_MOCK_MEMORY_CFG)
        service._client = mock_client
        service._collection = mock_collection
        service._initialized = True

        await service.close()
        self.assertIsNone(service._collection)
        self.assertIsNone(service._client)

    @patch("memory.chroma_backend.chromadb.HttpClient")
    @patch("memory.chroma_backend.OpenAI")
    async def test_health_check_returns_bool(self, mock_openai, mock_chromadb):
        mock_client = MagicMock()
        mock_collection = MagicMock()
        mock_client.heartbeat.return_value = 1234567890
        mock_client.get_or_create_collection.return_value = mock_collection
        mock_chromadb.return_value = mock_client

        from memory.chroma_backend import ChromaMemoryBackend
        service = ChromaMemoryBackend(db_path=str(_TMP_DIR / "test_memory"), cfg=_MOCK_MEMORY_CFG)
        service._client = mock_client
        service._collection = mock_collection
        service._initialized = True

        healthy = await service.health_check()
        self.assertTrue(healthy)


if __name__ == "__main__":
    unittest.main()
