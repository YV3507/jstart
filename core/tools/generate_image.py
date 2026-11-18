# core/tools/generate_image.py
"""图像生成工具 — GenerateImageTool。

职责：
  通过 Agnes AI 的 OpenAI 兼容图像接口（``POST /v1/images/generations``）
  按文本描述生成图片，保存到 ``data/generated_images/``，并返回
  ``[图片:<id>]`` 标签。模型需把该标签放进 send_reply 正文，由回复管线
  解析为图片段发给用户（独立标签命名空间，不经过表情包回退链）。

设计：
  - 文生图（text-to-image）；图生图留待后续版本
  - 请求 Base64 输出，避免依赖第三方图片 URL 的长期可访问性
  - 校验图片魔数 / 大小，防止把错误响应当图片发出
  - 冷却时间按会话限制，避免群里被连续刷图
"""

from __future__ import annotations

import base64
import time
from typing import Any

from base.config_view_base import get_config_view
from base.tool_base import BaseTool
from core.config_view import ToolConfig
from utils.infra.logger import logger
from utils.media.generated_images import save_generated_image
from utils.network.http_client import build_async_client

_ALLOWED_SIZES = {"1K", "2K", "3K", "4K"}
_ALLOWED_RATIOS = {"1:1", "3:4", "4:3", "16:9", "9:16", "2:3", "3:2", "21:9"}

# 图片最大字节数（20MB），异常响应体不落盘
_MAX_IMAGE_BYTES = 20 * 1024 * 1024

# 会话级冷却：conversation_id -> 上次生成时间（monotonic）
_last_generate_at: dict[str, float] = {}


class GenerateImageError(RuntimeError):
    """图像生成失败（带用户可读原因）。"""


def _get_cfg() -> ToolConfig:
    return get_config_view(ToolConfig)


def _detect_image_suffix(data: bytes) -> str | None:
    """按文件魔数判断图片格式，返回后缀；非图片返回 None。"""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None


async def _request_image(
    cfg: ToolConfig, *, api_key: str, prompt: str, size: str, ratio: str,
) -> bytes:
    """调用 Agnes 图像接口并返回图片字节。

    Raises:
        GenerateImageError: 鉴权失败、限流、参数错误或响应不含可用图片时。
    """
    base_url = (getattr(cfg, "agnes_base_url", "") or "https://apihub.agnes-ai.com/v1").strip()
    if not base_url.endswith("/v1"):
        base_url = base_url.rstrip("/") + "/v1"
    url = base_url + "/images/generations"
    payload: dict[str, Any] = {
        "model": (getattr(cfg, "agnes_image_model", "") or "agnes-image-2.5-flash").strip(),
        "prompt": prompt,
        "size": size,
        "ratio": ratio,
        "return_base64": True,
    }
    timeout = float(getattr(cfg, "agnes_image_timeout", 180) or 180)
    try:
        async with build_async_client(timeout=timeout) as client:
            resp = await client.post(
                url,
                headers={"Authorization": f"Bearer {api_key}"},
                json=payload,
            )
    except Exception as e:  # 网络异常 / 超时
        raise GenerateImageError(f"图像生成请求失败：{type(e).__name__}") from e

    status = int(getattr(resp, "status_code", 0) or 0)
    if status == 401:
        raise GenerateImageError("图像生成鉴权失败（401），请检查 AGNES_API_KEY 是否有效。")
    if status == 402:
        raise GenerateImageError("图像生成账户额度不足（402）。")
    if status == 429:
        raise GenerateImageError("图像生成请求过于频繁（429），请稍后再试。")
    if status >= 400:
        text = str(getattr(resp, "text", "") or "")[:200]
        raise GenerateImageError(f"图像生成服务返回 {status}：{text}")
    if status != 200:
        raise GenerateImageError(f"图像生成服务返回异常状态 {status}。")

    try:
        data = resp.json()
    except Exception as e:
        raise GenerateImageError("图像生成服务返回了无法解析的响应。") from e

    items = data.get("data") if isinstance(data, dict) else None
    if not items:
        raise GenerateImageError("图像生成服务未返回图片数据。")
    item = items[0] if isinstance(items, list) else None
    b64 = item.get("b64_json") if isinstance(item, dict) else None
    if not b64:
        raise GenerateImageError("图像生成服务未返回 Base64 图片。")
    try:
        raw = base64.b64decode(b64, validate=True)
    except Exception as e:
        raise GenerateImageError("图像 Base64 数据无效。") from e
    if len(raw) > _MAX_IMAGE_BYTES:
        raise GenerateImageError("生成的图片超过大小上限。")
    if _detect_image_suffix(raw) is None:
        raise GenerateImageError("图像生成服务返回的数据不是有效图片。")
    return raw


class GenerateImageTool(BaseTool):
    """AI 绘图工具（Agnes Image 2.5 Flash）。

    当用户要求画图、生成图片、绘制插画/海报/头像等视觉内容时调用。
    返回的文本中包含 ``[图片:<id>]`` 标签——必须把该标签放进
    send_reply 的回复正文里，图片才会真正发送给用户。
    """

    name = "generate_image"
    description = (
        "根据文字描述生成图片（AI 绘图）。当用户要求画图、生成图片、做一个插画/海报/头像/视觉素材时调用。"
        "返回结果中的 [图片:<id>] 标签必须原样放进 send_reply 的 text 里，图片才会发送给用户。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "prompt": {
                "type": "string",
                "description": "图片描述（尽量具体：主体、动作、场景、风格、光线、构图）",
            },
            "size": {
                "type": "string",
                "enum": ["1K", "2K", "3K", "4K"],
                "description": "分辨率档位，默认 1K；用户未指定时不要传",
            },
            "ratio": {
                "type": "string",
                "enum": ["1:1", "3:4", "4:3", "16:9", "9:16", "2:3", "3:2", "21:9"],
                "description": "画面比例，默认 1:1；用户未指定时不要传",
            },
        },
        "required": ["prompt"],
    }
    requires_conversation_id = True
    # 图像生成可能需要 1-3 分钟，工具超时需放宽
    timeout_seconds = 240.0

    async def execute(  # type: ignore[override]
        self,
        prompt: str = "",
        size: str = "",
        ratio: str = "",
        **kwargs: Any,
    ) -> str:
        cfg = _get_cfg()
        if not bool(getattr(cfg, "enable_agnes_image", False)):
            return "图像生成功能未启用，请先在后台开启「图像生成」。"
        api_key = str(getattr(cfg, "agnes_api_key", "") or "").strip()
        if not api_key:
            return "图像生成缺少 API Key（AGNES_API_KEY），请先在后台配置。"

        prompt = (prompt or "").strip()
        if not prompt:
            return "缺少图片描述（prompt），请补充要画的内容。"

        size = (size or str(getattr(cfg, "agnes_image_size", "") or "1K")).strip().upper()
        if size not in _ALLOWED_SIZES:
            size = "1K"
        ratio = (ratio or str(getattr(cfg, "agnes_image_ratio", "") or "1:1")).strip()
        if ratio not in _ALLOWED_RATIOS:
            ratio = "1:1"

        conversation_id = str(kwargs.get("conversation_id") or "")
        cooldown = float(getattr(cfg, "agnes_image_cooldown_seconds", 30) or 0)
        if cooldown > 0 and conversation_id:
            now = time.monotonic()
            last = _last_generate_at.get(conversation_id, 0.0)
            remaining = cooldown - (now - last)
            if last and remaining > 0:
                return f"图像生成太频繁啦，请 {int(remaining) + 1} 秒后再试。"
            _last_generate_at[conversation_id] = now

        try:
            raw = await _request_image(
                cfg, api_key=api_key, prompt=prompt, size=size, ratio=ratio,
            )
        except GenerateImageError as e:
            logger.warning(f"generate_image 失败: {e}")
            return f"图片生成失败：{e}"
        except Exception as e:  # 兜底：工具不应向 Agent 抛异常
            logger.error(f"generate_image 未预期异常: {type(e).__name__}: {e}")
            return "图片生成失败，请稍后再试。"

        suffix = _detect_image_suffix(raw) or ".png"
        try:
            gen_id = save_generated_image(raw, suffix)
        except Exception as e:
            logger.error(f"generate_image 保存图片失败: {e}")
            return "图片生成成功但保存失败，请稍后再试。"

        logger.info(
            f"generate_image 成功: id={gen_id}, size={len(raw)} bytes, "
            f"档位={size}, 比例={ratio}, prompt={prompt[:40]}"
        )
        return (
            f"图片已生成（{size} / {ratio}，{len(raw) // 1024}KB）。"
            f"请把标签 [图片:{gen_id}] 原样放进 send_reply 的 text 中发送给用户，"
            f"标签前后可搭配一句自然的文字说明。"
        )
