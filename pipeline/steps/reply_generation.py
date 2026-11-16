# pipeline/steps/reply_generation.py
"""
回复生成步骤 — 消息管线的第 9 步。

职责：
  根据路由结果选择回复模式，构造 LLM 调用所需的完整消息列表，
  执行 LLM 调用并处理返回结果。

两种模式：
  - 普通对话模式：直接调用 LLM，无工具调用能力
  - Agent 模式：启用工具调用循环（search_memory / web_search / oni_wiki 等）

集成的关键机制：
  - 消息序列稳定化：确保 [system][memory][compressed_summary][workspace] 固定顺序
  - 缓存穿透防护：会话切换时清除本地缓存，避免跨会话数据污染
  - 系统提示词缓存失效：热重载后提示词变更即时生效
  - Mermaid 渲染：识别 ```mermaid 代码块并转换为 PNG 图片
  - Adaptive RAG：根据复杂度动态调整记忆检索深度
  - Agent 历史延迟提交：Agent 运行期间维护本地历史副本，
    待 send_reply 成功后由 commit_agent_history() 以 per-conversation 锁追加

架构位置：
  pipeline/steps/reply_generation.py — 被 pipeline/message_context.py 的 generate_reply() 调用
"""

import base64
import hashlib
import json
from typing import TYPE_CHECKING, Any

from openai import OpenAIError

from base.service_registry import Services
from pipeline.manager import (
    get_agent_history,
    get_compressed_session,
    get_context_messages,
)
from utils.infra.errors import RateLimitExceeded
from utils.infra.logger import logger
from utils.text.mermaid_renderer import mermaid_tags_to_code, process_mermaid_blocks
from utils.text.text_utils import markdown_to_text

from .memory_steps import retrieve_memories

if TYPE_CHECKING:
    from pipeline.message_context import MessageContext


async def generate_reply(
    ctx: "MessageContext",
    use_agent: bool,
    complexity: int,
    effort: str = "low",
    send_func=None,
) -> tuple[str, list[dict[str, Any]] | None]:
    """
    生成 LLM 回复。

    两种模式：
    - Agent 模式（use_agent=True）：启用工具调用循环，返回 (回复, 待提交的 Agent 历史)
    - 普通对话模式（use_agent=False）：直接调用 LLM，返回 (回复, None)

    Args:
        use_agent: 是否启用 Agent 工具调用模式
        complexity: 复杂度等级，用于选择模型
        effort: effort 级别（"low" | "medium" | "high"），用于资源预算分配
        send_func: 发送回调，传给 Agent 用于在思考过程中回复

    Returns:
        (LLM 生成的回复文本, 待提交的 Agent 历史列表或 None)
        Agent 历史将通过 commit_agent_history() 在 send_reply 成功后提交。
    """
    context_messages = await get_context_messages(ctx.conversation_id)
    long_term_memories = await retrieve_memories(ctx, effort)

    memory_messages = await _build_memory_messages(ctx, long_term_memories)

    from utils.prompts import get_prompt_registry, setup_default_sections
    registry = get_prompt_registry()
    if registry.section_count == 0:
        setup_default_sections(ctx._cfg.system_prompt.strip())
    enhanced_system_prompt = registry.assemble()

    user_msg = _build_user_message(ctx)

    if use_agent:
        reply, pending_history = await _agent_reply(
            ctx, enhanced_system_prompt, memory_messages, context_messages, user_msg, effort, send_func
        )
    else:
        reply = await _direct_reply(
            ctx, enhanced_system_prompt, memory_messages, context_messages, user_msg, effort
        )
        pending_history = None

    # Markdown → 纯文本（保留 [表情:XX] 标识符和 mermaid 代码块）
    reply = markdown_to_text(reply)

    # Mermaid 图表渲染： ```mermaid 块 → PNG 图片 → [mermaid:UUID] 占位符
    reply = await process_mermaid_blocks(
        reply,
        enabled=ctx._cfg.enable_mermaid_render,
        cache_dir=ctx._cfg.mermaid_cache_dir,
        render_service=ctx._cfg.mermaid_render_service,
        timeout=ctx._cfg.mermaid_render_timeout,
    )

    # 记忆系统存的是 [mermaid:UUID] 无意义，存储原始代码文本版本
    # reply_for_memory 由 store_memories 步骤优先使用
    ctx.data.reply_for_memory = mermaid_tags_to_code(reply)

    return reply, pending_history


async def _build_memory_messages(ctx: "MessageContext", long_term_memories: list[str]) -> list:
    """构建记忆相关的辅助消息，作为 system prompt 后的上下文注入。

    构建两类辅助消息：
      1. 【历史背景参考】— 长期记忆检索结果，每条截断至 300 字符
      2. 【长期记忆人格参考】— 用户人格设定（如 core_facts.md），需后端 supports_personality

    截断策略：保留头部 200 字符 + 尾部 100 字符，中间以 …… 替代。

    Args:
        ctx: 消息处理上下文
        long_term_memories: 从长期记忆检索到的相关文本列表

    Returns:
        辅助消息列表，每条为 {"role": "assistant", "name": "...", "content": "..."} 格式
    """
    memory_messages = []
    if long_term_memories:
        truncated_memories = []
        MAX_MEM_LEN = 300
        HEAD_KEEP = 200
        TAIL_KEEP = 100
        for mem in long_term_memories:
            if len(mem) > MAX_MEM_LEN:
                head = mem[:HEAD_KEEP]
                tail = mem[-TAIL_KEEP:] if TAIL_KEEP > 0 else ""
                mem = f"{head}……[中间部分省略]……{tail}"
            truncated_memories.append(mem)
        memory_block = "\n\n---\n\n".join(truncated_memories)
        memory_messages.append({
            "role": "assistant",
            "name": "historical_context",
            "content": f"【历史背景参考】\n{memory_block}",
        })

    if ctx.memory_service and ctx.memory_service.supports_personality:
        try:
            personality_text = await ctx.memory_service.get_personality_text(user_id=str(ctx.user_id))
            if personality_text:
                memory_messages.append({
                    "role": "assistant",
                    "name": "persona_context",
                    "content": f"【长期记忆人格参考】\n{personality_text}",
                })
        except Exception as e:
            logger.error(f"读取人格文件失败: {e}")

    return memory_messages


def _build_user_message(ctx: "MessageContext") -> dict:
    """
    构造用户消息字典。

    根据是否启用多模态视觉（enable_vision）决定消息格式：
      - 多模态模式：content 为 text + image_url 数组，图片以 base64 内嵌
      - 纯文本模式：content 为 final_text 字符串

    Args:
        ctx: 消息处理上下文

    Returns:
        用户消息字典，格式为 {"role": "user", "name": str, "content": str | list}
    """
    if ctx._cfg.enable_vision and ctx.images_data:
        content_parts = []
        if ctx.final_text:
            content_parts.append({"type": "text", "text": ctx.final_text})
        for img_bytes in ctx.images_data:
            img_base64 = base64.b64encode(img_bytes).decode("utf-8")
            content_parts.append({
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/jpeg;base64,{img_base64}"
                }
            })
        return {"role": "user", "name": ctx.user_name, "content": content_parts}
    return {"role": "user", "name": ctx.user_name, "content": ctx.final_text}


async def _build_agent_messages(
    system_prompt: str,
    memory_messages: list,
    context_messages: list,
    user_msg: dict,
    conversation_id: str,
) -> list:
    """
    按标准顺序构建 Agent 消息列表，确保每次调用前缀一致。

    顺序规则：[system][memory][compressed_summary][workspace_history][user_msg]

    Args:
        system_prompt: 系统提示词
        memory_messages: 长期记忆辅助消息
        context_messages: 短期上下文消息
        user_msg: 用户当前消息
        conversation_id: 会话 ID

    Returns:
        按标准顺序排列的消息列表
    """
    # 1. system prompt 始终在首位
    agent_messages = [{"role": "system", "content": system_prompt}]

    # 2. 记忆消息
    agent_messages.extend(memory_messages)

    # 3. 压缩摘要（P0: 从会话上下文读取）
    compressed = await get_compressed_session(conversation_id)
    if compressed:
        agent_messages.extend(compressed)

    # 4. Agent 历史（不含 system）
    agent_history = await get_agent_history(conversation_id)
    if agent_history:
        # 以 context 的时间正序为基准合并 history，保证消息时间正序。
        # 不能凭"集合差"推断新旧：普通模式轮次的消息进 context 但不进 history，
        # 简单把差集整体放 history 之前或之后都会产生时间倒序（此前缺陷）。
        {_msg_key(h, normalize=True) for h in agent_history}
        history_by_key = {_msg_key(h, normalize=True): h for h in agent_history}
        consumed: set = set()
        merged: list = []
        for m in context_messages:
            if m.get("role") == "system":
                continue
            key = _msg_key(m, normalize=True)
            if key in history_by_key and key not in consumed:
                # 命中 history：用原始版本（保证 Provider 前缀缓存一致性）
                merged.append(history_by_key[key])
                consumed.add(key)
            else:
                merged.append(m)
        # history 中不在 context 的消息（context 截断窗口更小时的最旧部分）补在最前
        extra = [h for h in agent_history if _msg_key(h, normalize=True) not in consumed]
        agent_messages.extend(extra)
        agent_messages.extend(merged)
    else:
        # 无历史时，从上下文消息中取
        for msg in context_messages:
            if msg.get("role") != "system":
                agent_messages.append(msg)

    # 5. 用户当前消息始终在末尾
    agent_messages.append(user_msg)

    return agent_messages


def _msg_key(msg: dict, *, normalize: bool = False) -> str:
    """生成消息的唯一键，用于在 Agent 历史中去重。

    以 role + name + content 的 SHA-256 摘要作为唯一标识：
    相比 content 前 100 字符截断，全量哈希可避免两条真实消息
    因共享长前缀而被误判为重复、导致其中一条被错误丢弃。

    Args:
        msg: 消息字典，包含 role / content / name 等字段
        normalize: 为 True 时对 assistant 消息内容先做 Markdown 规范化。
            短期上下文中 assistant 消息存的是 markdown_to_text(reply)，
            而 agent_history 中存的是原始 reply，两者 content 不同导致
            同一消息无法匹配、被重复注入；规范化后哈希可消除该差异。

    Returns:
        去重标识字符串
    """
    role = msg.get("role", "")
    content = msg.get("content", "")
    name = msg.get("name", "")
    if isinstance(content, list):
        # 多模态消息（text + image_url 数组）：序列化为稳定字符串再哈希
        content = json.dumps(content, ensure_ascii=False)
    elif not isinstance(content, str):
        content = str(content)
    if normalize and role == "assistant":
        content = markdown_to_text(content)
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    return f"{role}|{name}|{digest}"


async def _agent_reply(ctx, system_prompt, memory_messages, context_messages, user_msg, effort, send_func) -> tuple[str, list[dict[str, Any]] | None]:
    """Agent 模式回复生成。

    Agent 运行时在本地维护历史副本，不直接写入全局 agent_history。
    待 sender_reply 成功后，由调用方通过 commit_agent_history() 提交。

    Returns:
        (reply_text, pending_history) 元组
        pending_history = [user_msg, {"role": "assistant", "content": result}]
        或 None（Agent 执行失败时）
    """
    # 通过 ServiceRegistry 获取当前 Agent 实例（蓝绿热重载后为最新实例）。
    # 不使用模块级 agent_service 单例——它会绕过注册表，导致热重载后仍引用旧实例。
    agent_service = Services.agent()
    if agent_service is None:
        logger.error("Agent 服务未注册，无法执行 Agent 模式回复")
        return "Agent 处理失败，请稍后再试", None

    # agent-only：回复只能经工具发出，最终 content 不会自动发送
    from core.reply_sink import get_reply_sink

    if get_reply_sink() is not None and system_prompt:
        system_prompt = (
            system_prompt
            + "\n\n【发言规则】你只能在调用 send_reply 工具时真正向用户发送消息；"
              "直接输出文本不会被发送，用户看不到你的最终回答。"
              "如果你有话要说，必须调用 send_reply 工具（可用 quote_msg_id 引用对方消息），"
              "不要用普通文本代替工具调用；只有确实决定不回应时才省略工具调用（沉默是合法结果）。"
        )

    # P0: 消息序列稳定化 — 按 [system][memory][compressed][history][user] 顺序构建
    agent_messages = await _build_agent_messages(
        system_prompt, memory_messages, context_messages, user_msg, ctx.conversation_id
    )

    try:
        # agent_service.run() 内部会进一步调用 _sync_messages 确保缓存前缀一致
        result = await agent_service.run(
            initial_messages=agent_messages,
            initial_effort=effort,
            conversation_id=ctx.conversation_id,
            send_func=send_func,
            max_iterations=ctx._cfg.agent_max_iterations,
            timeout=ctx._cfg.agent_timeout,
        )

        # ⚠ P0: 不再立即写入全局 agent_history（避免并发覆盖）
        # 改为返回本地 pending_history，由 handle_message 在 send_reply 成功后
        # 通过 commit_agent_history() 以 append 方式安全提交。
        pending_history = [
            user_msg,
            {"role": "assistant", "content": result},
        ]
        return result, pending_history
    except Exception as e:
        logger.error(f"Agent 执行失败: {e}")
        return "Agent 处理失败，请稍后再试", None


async def _direct_reply(ctx, system_prompt, memory_messages, context_messages, user_msg, effort) -> str:
    """
    普通对话模式回复生成 — 无 Agent 工具调用。

    消息序列：[system] → [memory] → [compressed_session] → [context_messages] → [user_msg]

    根据 effort 选择模型：
      - effort="high": 使用 deepseek_reasoner_model（推理模型，适用于复杂问题）
      - effort="low"/"medium": 使用 llm_model（默认对话模型）

    Args:
        ctx: 消息处理上下文
        system_prompt: 系统提示词
        memory_messages: 长期记忆辅助消息列表
        context_messages: 短期上下文消息列表
        user_msg: 用户当前消息字典
        effort: effort 级别（用于模型选择）

    Returns:
        LLM 生成的回复文本字符串
    """
    current_messages = [{"role": "system", "content": system_prompt}]
    current_messages.extend(memory_messages)

    # P0: 插入压缩摘要（如有）
    compressed = await get_compressed_session(ctx.conversation_id)
    if compressed:
        current_messages.extend(compressed)

    for msg in context_messages:
        if msg["role"] != "system":
            if msg["role"] == "user" and "name" in msg:
                current_messages.append(
                    {"role": "user", "name": msg["name"], "content": msg["content"]}
                )
            else:
                current_messages.append(
                    {"role": msg["role"], "content": msg["content"]}
                )
    current_messages.append(user_msg)

    model_to_use = (
        ctx._cfg.deepseek_reasoner_model if effort == "high" else ctx._cfg.llm_model
    )
    try:
        if not ctx.llm_service:
            return "AI服务不可用，请稍后再试"
        reply = await ctx.llm_service.call(
            model=model_to_use,
            messages=current_messages,
            temperature=0.7,
            timeout=ctx._cfg.llm_timeout,
        )
        return reply or "（模型返回了空内容）"
    except RateLimitExceeded:
        raise
    except OpenAIError as e:
        logger.error(f"LLM 调用失败: {e}")
        return "AI服务暂时不可用，请稍后再试"
