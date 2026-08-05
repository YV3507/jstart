# utils/network/aliyun_iqs.py
"""
阿里云信息查询服务（IQS）通用搜索客户端。
提供统一的异步搜索接口，支持详细的请求/响应日志，便于调试。
"""

from typing import Any

import httpx

from base.config_view_base import get_config_view
from core.config_view import NetworkConfig
from utils.infra.circuit_breaker import get_or_create_cb
from utils.infra.errors import CircuitBreakerOpenError
from utils.infra.logger import logger
from utils.network.http_client import build_async_client

# ── 熔断器参数 ────────────────────────────────────────────────────
# 阿里云 IQS 搜索 API 的熔断保护。阈值 3 次，冷却 30s 较短（相比其他
# 服务的 60s），因为搜索是 Agent 工具的辅助功能——快速恢复探测意味着
# 工具调用链的短暂中断后能更快自愈。窗口 30s 与冷却对齐。
_CB_IQS_THRESHOLD = 3
_CB_IQS_WINDOW = 30.0
_CB_IQS_COOLDOWN = 30.0


def _get_cfg() -> NetworkConfig:
    return get_config_view(NetworkConfig)


async def search_aliyun_iqs(query: str) -> list[dict[str, str]] | None:
    """
    调用阿里云 IQS 统一搜索 API。

    Args:
        query: 搜索关键词

    Returns:
        成功时返回包含 title, url, snippet, main_text (可选), rerank_score (可选) 的列表，失败或异常返回 None
    """
    cfg = _get_cfg()
    if not cfg.aliyun_iqs_api_key:
        logger.error("阿里云 IQS API Key 未配置")
        return None

    # 从配置读取 endpoint（必须是不带路径的 host，例如 https://cloud-iqs.aliyuncs.com）
    host = cfg.aliyun_iqs_endpoint.rstrip("/")
    # 注意：官方正确路径是 /search/unified
    path = "/search/unified"
    url = f"{host}{path}"

    # 构建请求体（根据官方示例，支持 contents 对象）
    payload = {
        "query": query,
        "engineType": cfg.aliyun_iqs_engine_type,  # "Generic" 或 "LiteAdvanced"
        "contents": {
            "mainText": True,      # 返回正文
            "markdownText": False,
            "summary": False,
            "rerankScore": True    # 返回重排序分数
        }
    }

    headers = {
        "Authorization": f"Bearer {cfg.aliyun_iqs_api_key}",
        "Content-Type": "application/json"
    }

    # 打印详细的请求信息（调试用）；Authorization 头必须掩码，避免密钥泄漏到日志
    safe_headers = {
        k: ("***" if k.lower() == "authorization" else v)
        for k, v in headers.items()
    }
    logger.debug(f"阿里云 IQS 请求 URL: {url}")
    logger.debug(f"阿里云 IQS 请求头: {safe_headers}")
    logger.debug(f"阿里云 IQS 请求体: {payload}")

    try:
        cb = await get_or_create_cb("aliyun_iqs", threshold=_CB_IQS_THRESHOLD, window=_CB_IQS_WINDOW, cooldown=_CB_IQS_COOLDOWN)

        async def _do_search():
            # 使用默认 transport；此前 local_address="0.0.0.0" 会把源地址
            # 绑定到通配地址，在 Windows 等平台 connect 前 bind 失败导致 IQS 整体不可用
            async with build_async_client(timeout=cfg.web_search_request_timeout) as client:
                response = await client.post(url, json=payload, headers=headers)
            if response.status_code != 200:
                # 非 200 在熔断器内部抛出，使熔断器正确记录失败；
                # 否则 5xx/4xx 只 return None 会被记为成功，熔断形同虚设
                raise httpx.HTTPStatusError(
                    f"阿里云 IQS API 错误: {response.status_code}",
                    request=response.request,
                    response=response,
                )
            return response

        try:
            response = await cb.async_call(_do_search)
        except CircuitBreakerOpenError:
            logger.warning("阿里云 IQS 熔断打开，跳过搜索")
            return None
        except httpx.HTTPStatusError as e:
            status = e.response.status_code
            if status == 429:
                logger.warning("阿里云 IQS 请求频率超限（QPS 5），请稍后再试")
            elif status == 403:
                logger.error("阿里云 IQS 鉴权失败或余额不足，请检查 API Key 和服务状态")
            else:
                logger.error(f"阿里云 IQS API 错误: {status} - {e.response.text[:200]}")
            return None

        # 打印响应状态和内容（调试用，内容可能较长，仅打印前500字符）
        logger.debug(f"阿里云 IQS 响应状态: {response.status_code}")
        logger.debug(f"阿里云 IQS 响应内容: {response.text[:500]}...")

        try:
            data = response.json()
        except ValueError as e:
            logger.error(f"阿里云 IQS 响应解析失败: {e}")
            return None
        return _parse_response(data)
    except httpx.TimeoutException:
        logger.error("阿里云 IQS 请求超时")
        return None
    except Exception as e:
        logger.error(f"阿里云 IQS 搜索失败: {e}")
        return None


def _parse_response(data: dict[str, Any]) -> list[dict[str, str]]:
    """解析阿里云 IQS 返回的 JSON 数据，提取 title, url, snippet, main_text 等"""
    results = []
    page_items = data.get("pageItems", [])
    for item in page_items[:_get_cfg().web_search_max_results]:
        result = {
            "title": item.get("title", ""),
            "url": item.get("link", item.get("url", "")),
            "snippet": item.get("snippet", ""),
        }
        # 可选字段，供后续扩展使用
        if "mainText" in item:
            result["main_text"] = item.get("mainText", "")
        if "rerankScore" in item:
            result["rerank_score"] = item.get("rerankScore")
        if "hostAuthorityScore" in item:
            result["authority_score"] = item.get("hostAuthorityScore")
        results.append(result)
    return results
