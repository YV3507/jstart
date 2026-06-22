"""
Mermaid 图表渲染模块

职责：
  将 LLM 回复中的 ```mermaid ... ``` 代码块渲染为 PNG 图片，
  通过 mermaid.ink API 实现，支持本地缓存和故障回退。

使用（在 reply_generation.py 中调用）：
    from utils.text.mermaid_renderer import process_mermaid_blocks
    reply = await process_mermaid_blocks(reply, enable_mermaid_render, ...)

流程：
  1. 从文本中提取 ```mermaid\n...\n``` 块
  2. 禁用时 → 移除所有 mermaid 块（静默降级）
  3. 启用时 → 调用 mermaid.ink API 渲染为 PNG → 缓存到本地 → 
     替换为 [mermaid:UUID] 占位符
  4. 渲染失败 → 保留 mermaid 代码作为纯文本（回退）
"""

import hashlib
import re
import asyncio
import os
from pathlib import Path
from typing import Optional

import httpx

from utils.infra.logger import logger

# ── 正则 ─────────────────────────────────────────────────────────
_MERMAID_BLOCK_RE = re.compile(
    r'```mermaid\s*\n([\s\S]*?)\n```',
    re.MULTILINE,
)
"""匹配 ```mermaid\n...\n``` 代码块。"""

_MERMAID_TAG_RE = re.compile(r'\[mermaid:([a-f0-9]{16})\]')
"""匹配 [mermaid:UUID] 占位符标签。"""

# ── 缓存 ─────────────────────────────────────────────────────────
# UUID → 磁盘上的绝对路径
_cache: dict[str, str] = {}
# UUID → 原始 mermaid 代码（用于记忆系统回填文本）
_code_cache: dict[str, str] = {}


def get_mermaid_image_path(uuid: str) -> Optional[str]:
    """根据 UUID 获取缓存的 Mermaid 图片路径。"""
    return _cache.get(uuid)


def _resolve_cache_dir() -> Path:
    """解析 mermaid 缓存目录绝对路径（与 process_mermaid_blocks 相同的逻辑）。"""
    cache_path = Path("data/mermaid_cache")
    if not cache_path.is_absolute():
        cache_path = Path(__file__).parent.parent.parent / cache_path
    return cache_path


def _restore_cache_entry(uuid: str, abs_path: str) -> None:
    """将 uuid→路径映射恢复到内存 _cache（用于磁盘恢复场景）。"""
    _cache[uuid] = abs_path


def mermaid_tags_to_code(text: str) -> str:
    """
    将文本中的 [mermaid:UUID] 标签替换为原始 mermaid 代码文本。

    用于记忆系统：确保存储的是可读的 mermaid 代码而非无意义的占位标签。
    遇到 _code_cache 中不存在的 UUID 时直接移除标签。
    """
    def _replace(m: re.Match) -> str:
        uuid = m.group(1)
        code = _code_cache.get(uuid)
        if code:
            return f"[Mermaid 图表]\n{code}\n[/Mermaid]"
        # 未知 UUID：替换为空格避免粘连文本
        return " "
    result = _MERMAID_TAG_RE.sub(_replace, text)
    return result.strip()


def _mermaid_code_to_uuid(code: str) -> str:
    """对 mermaid 代码取 SHA256 前缀作为缓存键。"""
    return hashlib.sha256(code.encode("utf-8")).hexdigest()[:16]


def _build_mermaid_ink_url(code: str, base_url: str) -> str:
    """
    构建 mermaid.ink API 的请求 URL。

    其 /img/ 端点接受 base64 编码的 mermaid 定义（URL-safe base64，无 padding）。
    """
    import base64
    encoded = base64.urlsafe_b64encode(code.encode("utf-8")).decode("ascii").rstrip("=")
    return f"{base_url.rstrip('/')}/{encoded}"


async def process_mermaid_blocks(
    text: str,
    *,
    enabled: bool = False,
    cache_dir: str = "data/mermaid_cache",
    render_service: str = "https://mermaid.ink/img",
    timeout: int = 15,
) -> str:
    """
    处理文本中的 ```mermaid 块。

    Args:
        text: 可能包含 ```mermaid 块的文本（已通过 markdown_to_text 处理）
        enabled: 是否启用渲染。False 时直接移除所有 mermaid 块。
        cache_dir: 缓存图片的目录（相对项目根或绝对路径）。
        render_service: mermaid.ink 类 API 的基础 URL。
        timeout: HTTP 请求超时秒数。

    Returns:
        处理后的文本：
        - 启用 + 成功：mermaid 块被替换为 [mermaid:UUID] 占位符
        - 禁用：mermaid 块保留为纯文本 [Mermaid 图表]\ncode\n[/Mermaid]
        - 启用 + 失败：mermaid 块保留为纯文本（同禁用行为）
    """
    # 查找所有 mermaid 块
    blocks = list(_MERMAID_BLOCK_RE.finditer(text))
    if not blocks:
        return text

    # 计算缓存目录
    cache_path = Path(cache_dir)
    if not cache_path.is_absolute():
        # 相对于项目根
        cache_path = Path(__file__).parent.parent.parent / cache_path
    cache_path.mkdir(parents=True, exist_ok=True)

    if not enabled:
        # 禁用：保留 mermaid 代码为纯文本（与渲染失败的回退行为一致）
        logger.debug(f"Mermaid 渲染已禁用，将 {len(blocks)} 个 mermaid 块保留为纯文本")
        def _disabled_repl(m: re.Match) -> str:
            code = m.group(1).strip()
            return f"[Mermaid 图表]\n{code}\n[/Mermaid]"
        return _MERMAID_BLOCK_RE.sub(_disabled_repl, text).strip()

    # 启用：逐块渲染
    logger.debug(f"Mermaid 渲染已启用，处理 {len(blocks)} 个块")

    # 反向遍历（避免替换时偏移问题）
    result_parts = []
    last_end = 0

    for m in blocks:
        # 块之前的文本
        if m.start() > last_end:
            result_parts.append(text[last_end:m.start()])

        mermaid_code = m.group(1).strip()
        uuid = _mermaid_code_to_uuid(mermaid_code)
        cached_file = cache_path / f"{uuid}.png"

        # 检查缓存
        if cached_file.exists():
            logger.debug(f"Mermaid 缓存命中: {uuid}")
            _cache[uuid] = str(cached_file.absolute())
            _code_cache[uuid] = mermaid_code
            result_parts.append(f"[mermaid:{uuid}]")
            last_end = m.end()
            continue

        # 渲染
        try:
            img_data = await _render_mermaid(mermaid_code, render_service, timeout)
            cached_file.write_bytes(img_data)
            _cache[uuid] = str(cached_file.absolute())
            _code_cache[uuid] = mermaid_code
            logger.success(f"Mermaid 渲染成功: {uuid} ({len(img_data)} bytes)")
            result_parts.append(f"[mermaid:{uuid}]")
        except Exception as e:
            logger.warning(f"Mermaid 渲染失败 (uuid={uuid}): {e}")
            # 回退：保留 mermaid 代码作为纯文本
            fallback = f"[Mermaid 图表]\n{mermaid_code}\n[/Mermaid]"
            result_parts.append(fallback)

        last_end = m.end()

    # 最后一段
    if last_end < len(text):
        result_parts.append(text[last_end:])

    return "".join(result_parts)


async def _render_mermaid(code: str, service_url: str, timeout: int) -> bytes:
    """
    调用 mermaid.ink API 渲染 mermaid 代码为 PNG。

    Returns:
        图片的原始字节数据。

    Raises:
        httpx.HTTPStatusError: API 返回非 2xx 状态码
        httpx.TimeoutException: 请求超时
        Exception: 其他网络/IO 错误
    """
    url = _build_mermaid_ink_url(code, service_url)
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        return resp.content
