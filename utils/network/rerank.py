# utils/network/rerank.py
import httpx
from typing import List, Optional
from utils.infra.logger import logger
from core.config_view import NetworkConfig
from utils.throttle import common_retry_with_5xx
from utils.infra.circuit_breaker import get_or_create_cb
from utils.infra.errors import CircuitBreakerOpenError

# ── 熔断器参数 ────────────────────────────────────────────────────
# DashScope Rerank API 的熔断保护。阈值 3 次较为激进，因为 Rerank
# 是可选增强——熔断后自动降级到 FTS5 原始排序，用户体验几乎不受影响，
# 无需等待重试耗尽。冷却 60s 后半开探测。
_CB_RERANK_THRESHOLD = 3
_CB_RERANK_WINDOW = 60.0
_CB_RERANK_COOLDOWN = 60.0


def _get_cfg() -> NetworkConfig:
    return NetworkConfig.from_global()

async def rerank_documents(
    query: str,
    documents: List[str],
    top_k: Optional[int] = None
) -> List[str]:
    cfg = _get_cfg()
    if not cfg.rag_enable_rerank:
        if top_k is None:
            top_k = cfg.rerank_top_k
        return documents[:top_k]

    if not cfg.rerank_api_key:
        logger.warning("重排序 API 密钥未配置，降级使用原始顺序")
        if top_k is None:
            top_k = cfg.rerank_top_k
        return documents[:top_k]

    if not documents:
        return []

    if top_k is None:
        top_k = cfg.rerank_top_k
    assert top_k is not None  # 窄化类型，消除 basedpyright int | None 错误

    if len(documents) <= top_k:
        return documents

    try:
        cb = await get_or_create_cb("rerank", threshold=_CB_RERANK_THRESHOLD, window=_CB_RERANK_WINDOW, cooldown=_CB_RERANK_COOLDOWN)
        return await cb.async_call(lambda: _rerank_request(query, documents, top_k))
    except CircuitBreakerOpenError:
        logger.warning("Rerank 熔断打开，降级使用原始顺序")
        return documents[:top_k]
    except Exception as e:
        logger.error(f"重排序调用失败: {e}，降级使用原始顺序")
        return documents[:top_k]

@common_retry_with_5xx
async def _rerank_request(query: str, documents: List[str], top_k: int) -> List[str]:
    cfg = _get_cfg()
    headers = {
        "Authorization": f"Bearer {cfg.rerank_api_key}",
        "Content-Type": "application/json"
    }
    payload = {
        "model": cfg.rerank_model,
        "input": {
            "query": query,
            "documents": documents
        },
        "parameters": {
            "top_n": top_k
        }
    }

    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(cfg.rerank_api_url, json=payload, headers=headers)
        if resp.status_code != 200:
            logger.error(f"重排序API返回错误: {resp.status_code} - {resp.text}")
            # 抛出异常以便重试
            raise Exception(f"重排序API错误: {resp.status_code}")

        result = resp.json()
        if "output" in result and "results" in result["output"]:
            sorted_indices = sorted(
                result["output"]["results"],
                key=lambda x: x["relevance_score"],
                reverse=True
            )
            reranked_docs = [documents[item["index"]] for item in sorted_indices]
            return reranked_docs[:top_k]
        else:
            logger.warning("重排序API返回格式未知，降级使用原始顺序")
            return documents[:top_k]