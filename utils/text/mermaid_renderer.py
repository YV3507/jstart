# utils/text/mermaid_renderer.py
"""
Mermaid 图表渲染模块

职责：
  将 LLM 回复中的 ```mermaid ... ``` 代码块或
  [Mermaid 图表] ... [/Mermaid|/M图表] 标签块标记为 [mermaid:UUID] 占位符，
  后台异步渲染为 PNG 图片（通过 mermaid.ink API），支持本地缓存和故障回退。

流程：
  1. 从文本中提取 mermaid 块（两种格式）
  2. 禁用时 → 移除所有 mermaid 块（静默降级）
  3. 启用时 → 立即标记为 [mermaid:UUID] 占位符（不阻塞主流程）
     - 缓存命中：立即可用，send_reply 直接发送图片
     - 缓存未命中：后台渲染任务异步执行，当前消息回退为代码文本，
       后续消息直接使用缓存图片
  4. 渲染失败 → 从缓存中移除条目，再次遇到时重新尝试渲染
"""

import asyncio
import contextlib
import hashlib
import re
from pathlib import Path

from utils.infra.cache_registry import register_cache_cleaner
from utils.infra.logger import logger
from utils.network.http_client import build_async_client
from utils.state import bg_tasks

# ── 正则 ─────────────────────────────────────────────────────────
_MERMAID_BLOCK_RE = re.compile(
    r"(?:```mermaid\s*\n|^\s*\[Mermaid 图表\]\s*\n)"
    r"([\s\S]*?)"
    r"(?:\n```|\n\s*\[/M(?:ermaid|图表)\])",
    re.MULTILINE,
)
"""匹配两种格式的 mermaid 代码块：
  1. Markdown 围栏： ```mermaid\n...\n```
  2. 自定义标签：   [Mermaid 图表]\n...\n[/Mermaid]（或 [/M图表]）
"""

_MERMAID_TAG_RE = re.compile(r"\[mermaid:([a-f0-9]{16})\]")
"""匹配 [mermaid:UUID] 占位符标签。"""

# ── 缓存 ─────────────────────────────────────────────────────────
# UUID → 磁盘上的绝对路径（用于 send_reply 时快速定位图片文件）
# 缓存生命周期：
#   - 运行时：内存 _cache 字典，随进程存在
#   - 热重载：reload_services 通过 register_cache_cleaner 注册的 _clear_cache 清理。
#     注意热重载**不会**重新导入本模块（模块级变量不重置），因此必须显式注册清理器。
#   - 磁盘缓存：data/mermaid_cache/*.png，按 SHA256 前缀持久化，
#     相同代码重复使用。不清理（图片小，命中后无更新）
# 失效策略：无显式失效。mermaid 代码的 SHA256 前缀是确定性的，
#           相同代码永远映射到相同 UUID。如需刷新缓存，手动删除 data/mermaid_cache/ 即可
_cache: dict[str, str] = {}
# UUID → 原始 mermaid 代码（用于记忆系统回填文本）
_code_cache: dict[str, str] = {}
# UUID → 进行中的渲染任务（发送侧可在画像前短暂等待渲染完成）
_pending: dict[str, asyncio.Task] = {}


def _clear_cache() -> None:
    """清空运行时缓存（热重载时调用）。磁盘缓存与 _code_cache 一致，无需清理。"""
    for task in _pending.values():
        task.cancel()
    _pending.clear()
    _cache.clear()
    _code_cache.clear()


register_cache_cleaner(_clear_cache)


def get_mermaid_image_path(uuid: str) -> str | None:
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
    处理文本中的 mermaid 块（```mermaid 围栏 或 [Mermaid 图表] 标签 两种格式）。

    Args:
        text: 可能包含 mermaid 块的文本（已通过 markdown_to_text 处理）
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

    # 启用：立即标记 + 后台渲染
    logger.debug(f"Mermaid 渲染已启用，标记 {len(blocks)} 个块（后台渲染）")

    result_parts = []
    last_end = 0

    for m in blocks:
        # 块之前的文本
        if m.start() > last_end:
            result_parts.append(text[last_end:m.start()])

        mermaid_code = m.group(1).strip()
        uuid = _mermaid_code_to_uuid(mermaid_code)
        cached_file = cache_path / f"{uuid}.png"

        # 注册代码缓存（即时，无 IO）
        _code_cache[uuid] = mermaid_code

        if cached_file.exists():
            # 缓存命中：立即可用
            _cache[uuid] = str(cached_file.absolute())
            logger.debug(f"Mermaid 缓存命中: {uuid}")
        else:
            # 缓存未命中：后台异步渲染。注意这里**不**提前登记 _cache，
            # 否则发送侧会在图片尚未落盘时误判“文件不可读”。
            task = asyncio.create_task(
                _render_and_cache(uuid, mermaid_code, cached_file, render_service, timeout)
            )
            _pending[uuid] = task
            task.add_done_callback(lambda _t, _u=uuid: _pending.pop(_u, None))
            # 持有强引用防 GC 回收；渲染失败已由 _render_and_cache 内部处理
            bg_tasks.track(task)

        result_parts.append(f"[mermaid:{uuid}]")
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
    async with build_async_client(timeout=timeout) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        return resp.content


_RENDER_ATTEMPTS = 2
"""渲染尝试次数：mermaid.ink 偶发 ReadTimeout/5xx，重试一次通常可命中已热缓存。"""

_MAX_ATTEMPT_TIMEOUT = 8.0
"""单次尝试的读超时上限（秒）。首次超时后重试通常只需几十毫秒（服务端已热），
压低单次超时才能让重试落在发送侧的等待窗口内。"""


async def _render_and_cache(
    uuid: str, code: str,
    cached_file: Path, service_url: str, timeout: int,
) -> None:
    """后台任务：渲染 mermaid 为 PNG 并缓存到磁盘。

    单次失败（含超时）会重试一次；两次都失败才移除缓存条目并告警。
    """
    last_error: Exception | None = None
    attempt_timeout = min(float(timeout), _MAX_ATTEMPT_TIMEOUT)
    for attempt in range(1, _RENDER_ATTEMPTS + 1):
        try:
            img_data = await _render_mermaid(code, service_url, attempt_timeout)
            cached_file.write_bytes(img_data)
            logger.success(
                f"Mermaid 渲染成功: {uuid} ({len(img_data)} bytes, attempt={attempt})"
            )
            return
        except Exception as e:
            last_error = e
            if attempt < _RENDER_ATTEMPTS:
                logger.debug(
                    f"Mermaid 渲染失败（第 {attempt} 次），稍后重试 "
                    f"(uuid={uuid}): {type(e).__name__}: {e}"
                )
                await asyncio.sleep(1.0)
    if last_error is None:  # pragma: no cover - 循环内每条路径都有返回值或异常
        _cache.pop(uuid, None)
        return
    detail = str(last_error).strip() or "(无异常信息)"
    logger.warning(
        f"Mermaid 渲染失败 (uuid={uuid}): "
        f"{type(last_error).__name__}: {detail}"
    )
    # 移除缓存条目，send_reply 检查 get_mermaid_image_path() 返回 None 时回退
    _cache.pop(uuid, None)
    _code_cache.pop(uuid, None)


async def wait_mermaid_image(uuid: str, timeout: float = 8.0) -> str | None:
    """等待某个 Mermaid 图片渲染完成，返回可用的绝对路径（失败/超时返回 None）。

    发送侧在 ``get_mermaid_image_path()`` 未命中时调用：缓存未命中说明
    后台渲染还在进行或已失败，短暂等待可避免把“尚未落盘”误判为
    “文件不可读”并降级出占位文本。
    """
    path = _cache.get(uuid)
    if path and Path(path).exists():
        return path
    task = _pending.get(uuid)
    if task is not None:
        with contextlib.suppress(Exception, asyncio.CancelledError):
            await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
    path = _cache.get(uuid)
    if path and Path(path).exists():
        return path
    return None
