# utils/network/rerank.py
"""
DashScope Rerank（重排序）服务客户端。

职责：
  对 FTS5 检索到的候选记忆文档做语义重排序，使用 DashScope Rerank API
  根据查询与文档的语义相关性重新排列，提升排序准确性。

API 规格（DashScope Rerank）：
  - 请求：POST {rerank_api_url}
    Authorization: Bearer {rerank_api_key}
    Content-Type: application/json
    Body: {
      "model": str,                          # 模型名（如 "gte-rerank"）
      "input": { "query": str, "documents": [str] },
      "parameters": { "top_n": int }
    }
  - 响应：
    { "output": { "results": [ { "index": int, "relevance_score": float } ] } }

熔断策略：
  阈值 3 次，因为 Rerank 是可选增强——熔断后自动降级到 FTS5 原始排序，
  用户体验几乎不受影响，无需等待重试耗尽。冷却 60s 后半开探测。

降级行为：
  - API Key 未配置 → 直接截断返回
  - 熔断中 → 降级使用原始排序
  - 请求异常 → 降级使用原始排序
"""


from base.config_view_base import get_config_view
from core.config_view import NetworkConfig
from utils.infra.circuit_breaker import get_or_create_cb
from utils.infra.errors import CircuitBreakerOpenError
from utils.infra.logger import logger
from utils.network.http_client import DEFAULT_TIMEOUT, build_async_client
from utils.throttle import common_retry_with_5xx

# ── 熔断器参数 ────────────────────────────────────────────────────
# DashScope Rerank API 的熔断保护。阈值 3 次较为激进，因为 Rerank
# 是可选增强——熔断后自动降级到 FTS5 原始排序，用户体验几乎不受影响，
# 无需等待重试耗尽。冷却 60s 后半开探测。
_CB_RERANK_THRESHOLD = 3
_CB_RERANK_WINDOW = 60.0
_CB_RERANK_COOLDOWN = 60.0


def _get_cfg() -> NetworkConfig:
    return get_config_view(NetworkConfig)

async def rerank_documents(
    query: str,
    documents: list[str],
    top_k: int | None = None
) -> list[str]:
    """
    对 FTS5 检索结果进行语义重排序。

    处理流程：
      1. 检查配置开关（rag_enable_rerank）→ 未开启时直接截断返回
      2. 检查 API Key → 未配置时降级使用原始顺序
      3. 文档数 <= top_k → 无需排序，直接返回
      4. 调用 DashScope Rerank API（受熔断器保护）
      5. 熔断/异常 → 降级使用原始顺序

    Args:
        query: 用户查询文本
        documents: 候选文档列表
        top_k: 返回的最大文档数，None 时从配置读取 rerank_top_k

    Returns:
        重排序后的文档列表（按相关性降序），失败时返回原始顺序的前 top_k 条
    """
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
async def _rerank_request(query: str, documents: list[str], top_k: int) -> list[str]:
    """
    执行 DashScope Rerank API 请求的实际 HTTP 调用。

    被 rerank_documents 调用，通过 @common_retry_with_5xx 装饰器自动重试
    5xx 服务端错误。

    API 请求格式：
      POST {rerank_api_url}
      Headers: Authorization: Bearer {rerank_api_key}
      Body: {
        "model": "{rerank_model}",
        "input": { "query": str, "documents": [str, ...] },
        "parameters": { "top_n": int }
      }

    响应格式：
      {
        "output": {
          "results": [
            { "index": 0, "relevance_score": 0.95 },
            { "index": 1, "relevance_score": 0.82 },
            ...
          ]
        }
      }

    Args:
        query: 用户查询文本
        documents: 候选文档列表（原始顺序）
        top_k: 返回的最大结果数

    Returns:
        重排序后的文档列表（按 relevance_score 降序），API 格式异常时返回原始前 top_k 条

    Raises:
        httpx.HTTPStatusError: API 返回非 2xx 状态码时抛出（5xx 由 common_retry_with_5xx 处理重试）
    """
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

    async with build_async_client(timeout=DEFAULT_TIMEOUT) as client:
        resp = await client.post(cfg.rerank_api_url, json=payload, headers=headers)
        if resp.status_code != 200:
            logger.error(f"重排序API返回错误: {resp.status_code} - {resp.text}")
            # raise_for_status 抛 httpx.HTTPStatusError：
            # 5xx 由 common_retry_with_5xx 自动重试，4xx 等终态错误直接抛出
            resp.raise_for_status()

        result = resp.json()
        if "output" in result and "results" in result["output"]:
            sorted_indices = sorted(
                result["output"]["results"],
                key=lambda x: x["relevance_score"],
                reverse=True
            )
            reranked_docs = [documents[item["index"]] for item in sorted_indices]
            return reranked_docs[:top_k]
        logger.warning("重排序API返回格式未知，降级使用原始顺序")
        return documents[:top_k]
