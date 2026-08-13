# utils/infra/token_counter.py
"""
本地 token 估算工具

职责：
  在调用 LLM API 之前，使用 tiktoken 本地估算消息列表的 token 数，
  用于 Agent 水位检测的精确计算，避免依赖 API 返回的延迟数据。

用法：
    from utils.infra.token_counter import estimate_messages_tokens

    messages = [{"role": "user", "content": "你好"}]
    tokens = estimate_messages_tokens(messages, model="gpt-4o")
"""

from typing import Any

from utils.infra.logger import logger

# 支持的模型与编码映射
_MODEL_ENCODING_MAP: dict[str, str] = {
    # OpenAI
    "gpt-4o": "o200k_base",
    "gpt-4o-mini": "o200k_base",
    "gpt-4-turbo": "cl100k_base",
    "gpt-4": "cl100k_base",
    "gpt-3.5-turbo": "cl100k_base",
    # DeepSeek（兼容 OpenAI 格式）
    "deepseek-chat": "cl100k_base",
    "deepseek-v4": "cl100k_base",
    "deepseek-v4-flash": "cl100k_base",
    "deepseek-reasoner": "cl100k_base",
    # 默认 fallback
}

_DEFAULT_ENCODING = "cl100k_base"

# 缓存已加载的编码器实例
_encoding_cache: dict[str, Any] = {}

# tiktoken 可用性标志：由 enable_token_counter() 启动时探测设置
_AVAILABLE = False


def _load_encoding(encoding_name: str):
    """加载并缓存 tiktoken 编码器"""
    if encoding_name in _encoding_cache:
        return _encoding_cache[encoding_name]
    try:
        import tiktoken  # type: ignore[reportMissingImports]
        enc = tiktoken.get_encoding(encoding_name)
        _encoding_cache[encoding_name] = enc
        return enc
    except Exception as e:
        logger.warning(f"加载 tiktoken 编码 '{encoding_name}' 失败: {e}")
        return None


def _get_encoding_for_model(model: str):
    """根据模型名获取编码器"""
    encoding_name = _MODEL_ENCODING_MAP.get(model, _DEFAULT_ENCODING)
    return _load_encoding(encoding_name)


def _count_tokens_in_content(content: Any, enc) -> int:
    """递归统计 content 字段中的 token 数（支持多模态内容数组）"""
    if isinstance(content, str):
        return len(enc.encode(content))
    if isinstance(content, list):
        total = 0
        for part in content:
            if isinstance(part, dict):
                part_type = part.get("type", "")
                if part_type == "text":
                    total += len(enc.encode(part.get("text", "")))
                elif part_type == "image_url":
                    # Base64 图片近似：每张约 250 token（按 512x512 估算）
                    total += 250
                else:
                    total += _count_tokens_in_content(str(part), enc)
            else:
                total += _count_tokens_in_content(str(part), enc)
        return total
    return len(enc.encode(str(content)))


def estimate_messages_tokens(
    messages: list[dict[str, Any]],
    model: str | None = None,
) -> int:
    """估算一组消息的 token 总数。

    与 OpenAI / DeepSeek 等兼容 API 的消息格式对齐：
    - 每条消息有 role（system/user/assistant/tool）和 content
    - 支持多模态 content（text + image_url 数组）
    - assistant 消息可能包含 tool_calls

    Args:
        messages: 消息列表，格式同 LLM API 的 messages 参数
        model: 模型名，用于选择对应的编码器。为 None 时使用默认编码。

    Returns:
        估算的 token 总数（整数），加载失败时返回 0
    """
    if not messages:
        return 0

    enc = _get_encoding_for_model(model or "")
    if enc is None:
        return 0

    total_tokens = 0
    # 每条消息的开销（格式标记）
    per_message_overhead = 3  # <|start|>role\ncontent<|end|>

    for msg in messages:
        total_tokens += per_message_overhead

        role = msg.get("role", "user")
        total_tokens += len(enc.encode(role))

        content = msg.get("content", "")
        if content is not None:
            total_tokens += _count_tokens_in_content(content, enc)

        # tool_calls 额外开销
        tool_calls = msg.get("tool_calls")
        if tool_calls:
            for tc in tool_calls if isinstance(tool_calls, list) else [tool_calls]:
                if isinstance(tc, dict):
                    func = tc.get("function", {})
                    total_tokens += len(enc.encode(func.get("name", "")))
                    total_tokens += len(enc.encode(str(func.get("arguments", ""))))
                else:
                    total_tokens += len(enc.encode(str(tc)))

    # 末尾结束标记
    total_tokens += 3  # <|start|>assistant<|end|>

    return total_tokens


def enable_token_counter():
    """尝试加载 tiktoken，返回是否可用"""
    global _AVAILABLE
    try:
        import tiktoken  # type: ignore[reportMissingImports]
        # 验证默认编码能正常加载
        enc = tiktoken.get_encoding(_DEFAULT_ENCODING)
        _encoding_cache[_DEFAULT_ENCODING] = enc
        _AVAILABLE = True
        logger.info("本地 token 计数器已启用 (tiktoken)")
        return True
    except ImportError:
        logger.warning("tiktoken 未安装，本地 token 估算不可用。pip install tiktoken")
        return False
    except Exception as e:
        logger.warning(f"tiktoken 初始化失败: {e}")
        return False
