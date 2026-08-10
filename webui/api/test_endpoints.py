# webui/api/test_endpoints.py
"""
独立的模型/服务测试端点，包括：
- LLM 连通性测试（支持任意模型）
- 嵌入模型测试
- 重排序模型测试
- 通用 HTTP 代理测试（前端自主构造请求，支持多种编码）
- 百度 Access Token 获取
"""

import asyncio
import ipaddress
import socket
import time
from typing import Any
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException
from openai import AsyncOpenAI, OpenAIError

from base.config_view_base import get_config_view
from core.config_view import WebUIConfig
from utils.network.http_client import DEFAULT_TIMEOUT, build_async_client
from utils.throttle import check_global_rate_limit

from .auth import verify_admin


def _get_cfg() -> WebUIConfig:
    return get_config_view(WebUIConfig)

test_router = APIRouter()

# ========== 通用代理测试配置 ==========
ALLOWED_PROXY_HOSTS = {
    "api.deepseek.com",
    "dashscope.aliyuncs.com",
    "aip.baidubce.com",
    "cloud-iqs.aliyuncs.com",
}

# 代理测试响应体最大字符数，超过则截断，防止白名单主机超大响应拖垮内存/响应体积
_MAX_PROXY_RESPONSE_CHARS = 1024 * 1024

def _is_restricted_ip(addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """内网/回环/链路本地（含云元数据 169.254.169.254）/保留/组播地址均不可访问。"""
    return (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_reserved
        or addr.is_multicast
    )


async def _assert_host_public(hostname: str) -> str | None:
    """校验主机名解析出的所有地址均为公网地址，防止 DNS rebinding 绕过白名单。

    返回 None 表示允许；否则返回错误描述。白名单主机被 DNS 劫持/污染到内网段时
    （或未来管理员加入的内网域名），可访问云元数据/内网服务，此处做兜底校验。
    """
    try:
        # Python 3.13 已移除 asyncio.getaddrinfo，改用 to_thread 包装 socket.getaddrinfo
        # （保持非阻塞，不占用事件循环）
        infos = await asyncio.to_thread(socket.getaddrinfo, hostname, None)
    except (socket.gaierror, OSError):
        return f"无法解析主机名: {hostname}"
    if not infos:
        return f"无法解析主机名: {hostname}"
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        if _is_restricted_ip(ip):
            return f"目标 {hostname} 解析到内网/保留地址（{info[4][0]}），已拒绝访问"
    return None

def _get_sensitive_placeholders() -> dict:
    """获取敏感配置占位符（惰性加载，避免模块级导入时 ConfigView 字段不匹配）。"""
    cfg = _get_cfg()
    return {
        "LLM_API_KEY": cfg.llm_api_key,
        "DASHSCOPE_API_KEY": getattr(cfg, "dashscope_api_key", ""),
        "BAIDU_OCR_API_KEY": getattr(cfg, "baidu_ocr_api_key", ""),
        "BAIDU_AUDIT_API_KEY": getattr(cfg, "baidu_audit_api_key", ""),
        "RERANK_API_KEY": getattr(cfg, "rerank_api_key", ""),
        "ALIYUN_IQS_API_KEY": getattr(cfg, "aliyun_iqs_api_key", ""),
    }

# ========== 百度 Token 缓存 ==========
_baidu_token_cache = {
    "token": None,
    "expire_time": 0,
}


@test_router.post("/test-llm")
async def test_llm(
    payload: dict[str, Any] = Body(
        default={"model": None, "prompt": "Hello, respond with 'OK'.", "max_tokens": 10}
    ),
    _=Depends(verify_admin)
):
    """
    测试 LLM 连通性，支持指定任意模型（默认为 config.llm_model）
    """
    if not await check_global_rate_limit():
        raise HTTPException(status_code=429, detail="全局 API 限流已触发，请稍后再试")

    cfg = _get_cfg()
    test_model = payload.get("model") or cfg.llm_model
    test_prompt = payload.get("prompt", "Hello, respond with 'OK'.")
    test_max_tokens = int(payload.get("max_tokens", 10))

    try:
        client = AsyncOpenAI(
            api_key=cfg.llm_api_key,
            base_url=cfg.llm_api_base,
            timeout=cfg.llm_timeout
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"无法初始化 LLM 客户端: {e}") from None

    start = time.time()
    try:
        completion = await asyncio.wait_for(
            client.chat.completions.create(
                model=test_model,
                messages=[{"role": "user", "content": test_prompt}],
                max_tokens=test_max_tokens,
                temperature=0.0,
            ),
            timeout=cfg.llm_timeout
        )
    except asyncio.TimeoutError:
        elapsed = (time.time() - start) * 1000
        raise HTTPException(status_code=504, detail=f"请求超时（{cfg.llm_timeout}秒），耗时 {elapsed:.0f} ms") from None
    except OpenAIError as e:
        elapsed = (time.time() - start) * 1000
        raise HTTPException(status_code=502, detail=f"LLM 请求失败: {e}（耗时 {elapsed:.0f} ms）") from None
    except Exception as e:
        elapsed = (time.time() - start) * 1000
        raise HTTPException(status_code=500, detail=f"未知错误: {e}（耗时 {elapsed:.0f} ms）") from None
    finally:
        # 显式关闭客户端，避免每次测试泄漏底层 httpx 连接池
        await client.close()

    elapsed_ms = int((time.time() - start) * 1000)
    choice = completion.choices[0]
    response_text = choice.message.content.strip() if choice.message.content else ""
    usage = completion.usage

    return {
        "model": test_model,
        "response": response_text,
        "latency_ms": elapsed_ms,
        "tokens": {
            "prompt_tokens": usage.prompt_tokens if usage else 0,
            "completion_tokens": usage.completion_tokens if usage else 0,
            "total_tokens": usage.total_tokens if usage else 0,
        }
    }


@test_router.post("/test-embedding")
async def test_embedding(
    payload: dict[str, Any] = Body(
        default={"model": None, "text": "Hello, this is a test."}
    ),
    _=Depends(verify_admin)
):
    """
    测试嵌入模型连通性（用于 DashScope 等兼容 API）
    """
    cfg = _get_cfg()
    test_model = payload.get("model") or cfg.dashscope_embedding_model
    test_text = payload.get("text", "Hello, this is a test.")

    start = time.time()
    try:
        async with build_async_client(timeout=DEFAULT_TIMEOUT) as client:
            resp = await client.post(
                f"{cfg.dashscope_embedding_base_url}/embeddings",
                json={
                    "model": test_model,
                    "input": test_text,
                    "dimensions": cfg.dashscope_embedding_dimensions
                },
                headers={
                    "Authorization": f"Bearer {cfg.dashscope_api_key}",
                    "Content-Type": "application/json"
                }
            )
            elapsed_ms = int((time.time() - start) * 1000)
            if resp.status_code != 200:
                raise HTTPException(status_code=502, detail=f"嵌入请求失败: {resp.text}（耗时 {elapsed_ms} ms）")
            data = resp.json()
            emb = data["data"][0]["embedding"]
            return {
                "model": test_model,
                "dimensions": len(emb),
                "latency_ms": elapsed_ms,
                "sample": emb[:5]
            }
    except httpx.TimeoutException:
        elapsed = (time.time() - start) * 1000
        raise HTTPException(status_code=504, detail=f"请求超时，耗时 {elapsed:.0f} ms") from None
    except Exception as e:
        elapsed = (time.time() - start) * 1000
        raise HTTPException(status_code=500, detail=f"嵌入测试异常: {e}，耗时 {elapsed:.0f} ms") from None


@test_router.post("/test-rerank")
async def test_rerank(
    payload: dict[str, Any] = Body(
        default={
            "model": None,
            "query": "测试查询",
            "documents": ["文档一", "文档二", "文档三"]
        }
    ),
    _=Depends(verify_admin)
):
    """
    测试重排序模型连通性
    """
    cfg = _get_cfg()
    test_model = payload.get("model") or cfg.rerank_model
    query = payload.get("query", "测试查询")
    documents = payload.get("documents", ["文档一", "文档二", "文档三"])

    if not cfg.rerank_api_key:
        raise HTTPException(status_code=400, detail="未配置重排序 API Key")

    start = time.time()
    try:
        async with build_async_client(timeout=DEFAULT_TIMEOUT) as client:
            resp = await client.post(
                cfg.rerank_api_url,
                json={
                    "model": test_model,
                    "input": {"query": query, "documents": documents},
                    "parameters": {"top_n": len(documents)}
                },
                headers={
                    "Authorization": f"Bearer {cfg.rerank_api_key}",
                    "Content-Type": "application/json"
                }
            )
            elapsed_ms = int((time.time() - start) * 1000)
            if resp.status_code != 200:
                raise HTTPException(status_code=502, detail=f"重排序请求失败: {resp.text}（耗时 {elapsed_ms} ms）")
            data = resp.json()
            return {
                "model": test_model,
                "latency_ms": elapsed_ms,
                "results": data["output"]["results"]
            }
    except httpx.TimeoutException:
        elapsed = (time.time() - start) * 1000
        raise HTTPException(status_code=504, detail=f"请求超时，耗时 {elapsed:.0f} ms") from None
    except Exception as e:
        elapsed = (time.time() - start) * 1000
        raise HTTPException(status_code=500, detail=f"重排序测试异常: {e}，耗时 {elapsed:.0f} ms") from None


@test_router.post("/proxy-test")
async def proxy_test(
    payload: dict[str, Any] = Body(...),
    _=Depends(verify_admin)
):
    """
    通用 API 代理测试，支持多种请求体编码方式。

    请求体参数：
    - method: "GET" 或 "POST"
    - url: 目标 URL（需在允许的域名白名单内）
    - headers: 自定义请求头（可选）
    - body: 请求体，类型取决于 encoding
    - encoding: 请求体编码方式，可选值："json"(默认), "form", "raw"
    - timeout: 超时秒数（默认10，最大30）
    """
    if not await check_global_rate_limit():
        raise HTTPException(status_code=429, detail="全局 API 限流已触发，请稍后再试")

    method = payload.get("method", "POST").upper()
    url = payload.get("url")
    headers = payload.get("headers", {})
    body = payload.get("body", {})
    encoding = payload.get("encoding", "json").lower()  # 默认为 json

    # timeout 必须为有效数字且在 1~30s 内（负数/非数字/布尔会导致 httpx 构造异常 → 500）
    raw_timeout = payload.get("timeout", 10)
    if isinstance(raw_timeout, bool) or not isinstance(raw_timeout, (int, float)):
        raise HTTPException(status_code=400, detail="timeout 必须为数字（秒）")
    timeout = max(1.0, min(float(raw_timeout), 30))

    if not url:
        raise HTTPException(status_code=400, detail="缺少 URL")
    if method not in ("GET", "POST"):
        raise HTTPException(status_code=400, detail="仅支持 GET/POST 方法")
    if encoding not in ("json", "form", "raw"):
        raise HTTPException(status_code=400, detail="encoding 必须为 json、form 或 raw")

    # 安全校验：域名白名单
    parsed = urlparse(url)
    hostname = parsed.hostname
    if not hostname:
        raise HTTPException(status_code=400, detail="URL 缺少有效的主机名")
    if hostname not in ALLOWED_PROXY_HOSTS:
        raise HTTPException(status_code=400, detail=f"不允许的目标主机: {hostname}")
    # 兜底内网防护：域名虽在白名单，仍校验其解析结果全部为公网地址
    # （防白名单主机被 DNS rebinding 劫持到内网/云元数据地址）
    block_reason = await _assert_host_public(hostname)
    if block_reason:
        raise HTTPException(status_code=400, detail=f"禁止请求内网地址: {block_reason}")

    # 替换占位符（递归处理请求头和请求体）
    def replace_placeholders(obj: Any) -> Any:
        if isinstance(obj, dict):
            return {k: replace_placeholders(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [replace_placeholders(item) for item in obj]
        if isinstance(obj, str):
            for key, value in _get_sensitive_placeholders().items():
                obj = obj.replace(f"{{{key}}}", value)
            return obj
        return obj

    headers = replace_placeholders(headers)
    body = replace_placeholders(body)

    start = time.time()
    resp = None
    try:
        async with build_async_client(timeout=timeout, follow_redirects=False) as client:
            if method == "GET":
                resp = await client.get(url, headers=headers, params=body)
            elif encoding == "json":
                # 默认 JSON 编码
                resp = await client.post(url, headers=headers, json=body)
            elif encoding == "form":
                # 表单编码（application/x-www-form-urlencoded）
                if not isinstance(body, dict):
                    raise HTTPException(status_code=400, detail="form 编码要求 body 为字典类型")
                resp = await client.post(url, headers=headers, data=body)
            elif encoding == "raw":
                # 原始字符串透传，需前端在 headers 中提供 Content-Type
                if isinstance(body, (dict, list)):
                    raise HTTPException(status_code=400, detail="raw 编码要求 body 为字符串")
                resp = await client.request(method, url, headers=headers, content=body)

            if resp is None:
                raise HTTPException(status_code=400, detail="无效的请求方法或编码")
            elapsed = int((time.time() - start) * 1000)
            # 响应体截断：白名单主机仍可能返回超大响应，避免整包进内存回显
            body_text = resp.text
            if len(body_text) > _MAX_PROXY_RESPONSE_CHARS:
                body_text = body_text[:_MAX_PROXY_RESPONSE_CHARS] + "\n...[响应体过大，已截断]"
            return {
                "status_code": resp.status_code,
                "headers": dict(resp.headers),
                "body": body_text,
                "latency_ms": elapsed
            }
    except httpx.TimeoutException:
        elapsed = int((time.time() - start) * 1000)
        raise HTTPException(status_code=504, detail=f"请求超时 ({timeout}s)，耗时 {elapsed}ms") from None
    except Exception as e:
        elapsed = int((time.time() - start) * 1000)
        raise HTTPException(status_code=500, detail=f"代理请求异常: {e}，耗时 {elapsed}ms") from None


@test_router.post("/baidu-token")
async def get_baidu_token(_=Depends(verify_admin)):
    """
    获取百度 API 的 access_token，使用系统配置的百度 OCR API Key/Secret Key。
    返回的 token 有效期内会被缓存，避免重复请求。
    """
    cfg = _get_cfg()
    if not cfg.baidu_ocr_api_key or not cfg.baidu_ocr_secret_key:
        raise HTTPException(status_code=400, detail="未配置 baidu_ocr_api_key 或 baidu_ocr_secret_key")

    cached = _baidu_token_cache
    if cached["token"] and time.time() < cached["expire_time"]:
        return {
            "access_token": cached["token"],
            "expires_in": max(0, int(cached["expire_time"] - time.time())),
            "scope": cached.get("scope", ""),
            "source": "cache"
        }

    token_url = "https://aip.baidubce.com/oauth/2.0/token"
    params = {
        "grant_type": "client_credentials",
        "client_id": cfg.baidu_ocr_api_key,
        "client_secret": cfg.baidu_ocr_secret_key,
    }

    try:
        async with build_async_client(timeout=DEFAULT_TIMEOUT) as client:
            resp = await client.get(token_url, params=params)
            if resp.status_code != 200:
                raise HTTPException(status_code=502, detail=f"百度鉴权接口返回错误: {resp.text}")
            data = resp.json()
            if "access_token" not in data:
                raise HTTPException(status_code=502, detail=f"获取百度 token 失败: {data}")

            token = data["access_token"]
            expires_in = data.get("expires_in", 2592000)
            scope = data.get("scope", "")

            _baidu_token_cache["token"] = token
            _baidu_token_cache["expire_time"] = time.time() + expires_in - 300
            _baidu_token_cache["scope"] = scope

            return {
                "access_token": token,
                "expires_in": expires_in,
                "scope": scope,
                "source": "fresh"
            }
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="请求百度鉴权接口超时") from None
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取百度 token 异常: {e}") from None
