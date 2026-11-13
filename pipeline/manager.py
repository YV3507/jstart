# pipeline/manager.py
"""
短期上下文管理模块：
- 全局会话上下文字典
- 获取/更新上下文
- 消息摘要生成

配置依赖：
  通过 ContextManagerConfig 注入，生产环境自动从全局配置构建。
  可在测试中直接构造 mock 配置实例。
"""

import asyncio
import time
from collections import OrderedDict
from typing import Any

from base.identity import normalize_group_id, normalize_user_id
from base.service_registry import Services
from core.config_view import ContextManagerConfig
from utils.infra.cache_registry import register_cache_cleaner
from utils.infra.logger import logger
from utils.state import bg_tasks
from utils.state.conversation_store import get_context
from utils.state.conversation_store import get_lock as _get_global_lock

# ==================== 全局上下文存储（指向统一状态容器） ====================
conversation_context = get_context()
context_lock = _get_global_lock()

_summary_semaphore: asyncio.Semaphore | None = None


class _LruLockPool:
    """LRU 淘汰的异步锁池，用于 per-conversation 锁管理。

    惰性创建 asyncio.Lock，超过上限时淘汰最久未使用的锁。
    不同 key 互不竞争，适合会话级别的锁隔离。

    Args:
        max_size: 锁池最大容量，超过时淘汰最久未使用的锁
    """

    def __init__(self, max_size: int = 2000):
        self._max_size = max_size
        # 无参 OrderedDict() 构造在运行时合法；
        # basedpyright 对 collections.OrderedDict 存根误报"需要 1 个位置参数"，
        # 用类型忽略注释压制（dict 无 move_to_end/popitem(last=False) 语义，不可替代）。
        self._locks: OrderedDict[str, asyncio.Lock] = OrderedDict()  # type: ignore[call-arg]

    def get(self, key: str) -> asyncio.Lock:
        """获取或惰性创建指定 key 的锁。"""
        lock = self._locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            if len(self._locks) >= self._max_size:
                self._evict_idle()
            self._locks[key] = lock
        else:
            self._locks.move_to_end(key)
        return lock

    def _evict_idle(self) -> None:
        """淘汰最久未使用且未被持有的锁；若全部被持有则不淘汰（池可临时扩容）。"""
        for _ in range(len(self._locks)):
            key, lock = self._locks.popitem(last=False)
            if not lock.locked():
                # 找到空闲锁，完成淘汰
                return
            # 正被持有的锁不能淘汰（否则同一会话的两个协程会同时进入临界区），
            # 放回队尾后继续检查更早的锁
            self._locks[key] = lock

    def clear(self) -> None:
        """清空锁池（热重载/缓存清理时调用，释放陈旧锁对象）。"""
        self._locks.clear()


def _get_summary_semaphore() -> asyncio.Semaphore:
    """惰性获取摘要并发信号量，避免模块导入时触发全局配置加载。"""
    global _summary_semaphore
    if _summary_semaphore is None:
        _summary_semaphore = asyncio.Semaphore(
            ContextManagerConfig.from_global().short_term_memory_summary_concurrency
        )
    return _summary_semaphore


def _prune_conversations():
    max_conv = ContextManagerConfig.from_global().context_max_conversations
    if len(conversation_context) <= max_conv:
        return
    sorted_convos = sorted(
        conversation_context.items(),
        key=lambda item: item[1]["last_time"],
    )
    to_remove_count = len(conversation_context) - max_conv
    for conv_id, _ in sorted_convos[:to_remove_count]:
        del conversation_context[conv_id]
    logger.debug(f"短期上下文已达上限 {max_conv}，已清理 {to_remove_count} 个不活跃会话")


def _clear_conversation_context():
    """清理短期上下文缓存

    cache cleaner 为同步契约（clear_all_caches 同步调用），无法直接 await 全局锁。
    dict.clear() 在 CPython 单线程事件循环中是原子操作（无 yield 点），
    且所有读写路径均通过锁 + 二次确认防御（见 update_context / get_context_messages），
    因此直接 clear 是安全的。

    注意：不清理两个 per-conversation 锁池——正在等待/持有旧锁对象的协程
    （如后台摘要任务）与新协程会拿到不同锁对象，同一会话可并发进入临界区。
    锁池自身为 LRU 上限 2000，内存有界，无需在此清理。
    """
    old_count = len(conversation_context)
    conversation_context.clear()
    logger.debug(f"已清理短期上下文缓存，清除了 {old_count} 个会话")


register_cache_cleaner(_clear_conversation_context)


def get_conversation_id(user_id: int | str, group_id: int | str | None = None) -> str:
    """根据用户 ID 和可选的群组 ID 生成唯一会话 ID。

    Args:
        user_id: 用户 ID（纯数字或命名空间格式，命名空间格式原样使用）
        group_id: 群组 ID（私聊时为 None）

    Returns:
        会话唯一标识，格式为 'private_{user_id}' 或 'group_{group_id}'
    """
    if group_id:
        return f"group_{normalize_group_id(group_id)}"
    return f"private_{normalize_user_id(user_id)}"


async def get_context_messages(
    conversation_id: str,
    cfg: ContextManagerConfig | None = None,
) -> list[dict[str, Any]]:
    """获取短期上下文消息列表（已按最大轮数截断）"""
    if cfg is None:
        cfg = ContextManagerConfig.from_global()
    current_time = time.time()

    # Phase 1: 全局锁快速检查存在性与过期（不读消息内容，不持锁等待 IO）
    async with context_lock:
        if conversation_id in conversation_context:
            context = conversation_context[conversation_id]
            if current_time - context["last_time"] > cfg.context_expire_time:
                del conversation_context[conversation_id]
                return []
        else:
            return []

    # Phase 2: Per-conversation 锁读取消息列表（不同会话不竞争）
    lock = _context_lock_pool.get(conversation_id)
    async with lock:
        # 二次确认：Phase 1 与 Phase 2 之间可能被 clear_conversation_context 删除
        if conversation_id not in conversation_context:
            return []
        context = conversation_context[conversation_id]
        max_msgs = 2 * cfg.context_max_turns
        if max_msgs <= 0:
            # context_max_turns=0：不返回任何历史（-0 切片会误返回全部消息）
            return []
        return context["messages"][-max_msgs:]


def _truncate_content(content: str, max_len: int = 200) -> str:
    """截断内容"""
    if len(content) <= max_len:
        return content
    return content[:max_len] + "..."


async def _summarize_content(
    content: str,
    cfg: ContextManagerConfig,
) -> str:
    """调用 LLM 生成内容摘要"""
    try:
        llm_service = Services.llm()
        if llm_service is None:
            logger.warning("LLM 服务未注册，无法生成摘要，使用截断")
            return _truncate_content(content)
        prompt = cfg.short_term_memory_summary_prompt.format(content=content)
        messages = [{"role": "user", "content": prompt}]
        summary = await llm_service.call(
            model=cfg.short_term_memory_summary_model,
            messages=messages,
            temperature=cfg.short_term_memory_summary_temperature,
        )
        return summary.strip() if summary else _truncate_content(content)
    except Exception as e:
        logger.error(f"摘要生成失败: {e}，使用截断")
        return _truncate_content(content)


async def update_context(
    conversation_id: str,
    role: str,
    content: str,
    user_name: str | None = None,
    cfg: ContextManagerConfig | None = None,
) -> None:
    """
    更新短期上下文，若消息过长则后台生成摘要替换原文。

    并发设计：Phase 1 全局锁快速确保 entry 存在后立即释放，
    Phase 2 per-conversation 锁执行实际读写，不同会话互不阻塞。

    Args:
        conversation_id: 会话唯一标识
        role: "user" 或 "assistant"
        content: 消息内容
        user_name: 用户名（仅 role="user" 时有效）
        cfg: 配置视图，不传则使用全局配置
    """
    if cfg is None:
        cfg = ContextManagerConfig.from_global()
    current_time = time.time()

    # ── Phase 1: 全局锁 — 确保 entry 存在，不持锁等待 IO ──
    async with context_lock:
        if conversation_id not in conversation_context:
            conversation_context[conversation_id] = {
                "messages": [],
                "last_time": current_time,
                "scan_count": 0,
            }
            _prune_conversations()

    # ── Phase 2: Per-conversation 锁 — 实际读写 ──
    lock = _context_lock_pool.get(conversation_id)
    async with lock:
        # 二次确认：Phase 1 与 Phase 2 之间可能被 clear_conversation_context 删除
        if conversation_id not in conversation_context:
            return

        msg = {"role": role, "content": content, "is_summarized": False, "_id": f"{conversation_id}_{current_time}"}
        if role == "user" and user_name:
            msg["name"] = user_name

        if (
            cfg.short_term_memory_summary_threshold > 0
            and len(content) > cfg.short_term_memory_summary_threshold
        ):
            conversation_context[conversation_id]["messages"].append(msg)
            conversation_context[conversation_id]["last_time"] = current_time
            msg_id = msg["_id"]

            async def summarize_and_replace(msg_id=msg_id):
                """后台摘要任务：超出阈值的长消息由 LLM 生成摘要后替换原文。"""
                try:
                    async with _get_summary_semaphore():
                        summary = await _summarize_content(content, cfg)
                    # 使用 per-conversation 锁而非全局锁，避免与其他会话竞争
                    bg_lock = _context_lock_pool.get(conversation_id)
                    async with bg_lock:
                        if conversation_id not in conversation_context:
                            logger.debug(
                                f"后台摘要任务跳过：会话 {conversation_id} 已被淘汰"
                            )
                            return
                        msgs = conversation_context[conversation_id]["messages"]
                        for msg in msgs:
                            if msg.get("_id") == msg_id:
                                msg["content"] = summary
                                msg["is_summarized"] = True
                                break
                except Exception as e:
                    logger.error(f"后台摘要任务异常: {e}")

            bg_tasks.track(asyncio.create_task(summarize_and_replace()))
        else:
            conversation_context[conversation_id]["messages"].append(msg)
            conversation_context[conversation_id]["last_time"] = current_time

        max_msgs = 2 * cfg.context_max_turns
        msgs = conversation_context[conversation_id]["messages"]
        if max_msgs <= 0:
            # context_max_turns=0：不保留任何历史（-0 切片会误保留全部消息）
            evicted = msgs
            conversation_context[conversation_id]["messages"] = []
        elif len(msgs) > max_msgs:
            evicted = msgs[:-max_msgs]
            conversation_context[conversation_id]["messages"] = msgs[-max_msgs:]
        else:
            evicted = []

        if evicted:
            # 消息被截断后重置安全扫描计数，避免 scan_count 超过实际消息数
            # 导致 security.is_context_safe 的间隔判断永远不成立（永久跳过扫描）
            conversation_context[conversation_id]["scan_count"] = 0

            if Services.memory() is not None:
                important_evicted = [m for m in evicted if _is_hot_migratable(m)]
                if important_evicted:
                    bg_tasks.track(
                        asyncio.create_task(
                            _migrate_to_long_term(conversation_id, important_evicted)
                        )
                    )


def _is_hot_migratable(msg: dict, cfg: ContextManagerConfig | None = None) -> bool:
    """判断消息是否值得热迁移到长期记忆。

    评分制筛选策略，综合多维度评估消息的信息密度：
    - 已摘要的消息跳过（原文已被压缩替代，信息丢失）
    - 内容长度 < 30 字符跳过（信息量不足，多为语气词/短回复）
    - 根据内容长度、个人信息、偏好表达、事实陈述等维度加权计分
    - 最终分数 >= 阈值（2.0）时判定为可迁移

    Args:
        msg: 消息字典
        cfg: 配置视图，不传则使用全局配置

    Returns:
        True 表示值得写入长期记忆
    """
    if cfg is None:
        cfg = ContextManagerConfig.from_global()
    if msg.get("is_summarized", False):
        return False
    content = msg.get("content", "")
    if not content or len(content) < 30:
        return False

    score = 0.0

    # ── 长度分：消息越长，信息密度越高 ──
    if len(content) > 300:
        score += 2.0
    elif len(content) > 150:
        score += 1.5
    elif len(content) > 100:
        score += 1.0
    elif len(content) > 50:
        score += 0.5

    # ── 个人信息（高价值）：身份、联系方式、位置等 ──
    if any(kw in content for kw in cfg.hot_migration_personal_kw):
        score += 2.0

    # ── 偏好与观点（中高价值）：喜欢/不喜欢/看法 ──
    if any(kw in content for kw in cfg.hot_migration_opinion_kw):
        score += 1.5

    # ── 事实与经历（中价值）：做过什么、去过哪里 ──
    if any(kw in content for kw in cfg.hot_migration_fact_kw):
        score += 1.5

    # ── 知识性内容（低加分）：包含具体数字、专有名词等的长消息 ──
    if len(content) > 200 and any(c.isdigit() for c in content[:100]):
        score += 1.0

    # ── 助手的实质性回复（非纯寒暄的长回复） ──
    if msg.get("role") == "assistant" and len(content) > 200:
        has_greeting = any(s in content[:20].lower() for s in cfg.hot_migration_greeting_signals)
        if not has_greeting or len(content) > 300:
            score += 1.0

    return score >= cfg.hot_migration_score_threshold


async def _migrate_to_long_term(conversation_id: str, messages: list):
    try:
        memory_service = Services.require_memory()
        for msg in messages:
            await memory_service.add(
                conversation_id=conversation_id,
                role=msg["role"],
                content=msg["content"],
                metadata={"source": "hot_migration"},
            )
        logger.debug(f"热迁移: {len(messages)} 条短期记忆已写入长期记忆")
    except Exception as e:
        logger.warning(f"热迁移失败: {e}，会话 {conversation_id} 的 {len(messages)} 条消息将丢失")


async def clear_conversation_context(conversation_id: str) -> bool:
    """清空指定会话的短期上下文"""
    # 始终先全局锁 → 后 per-conversation 锁（与 update_context / get_context_messages 一致，防死锁）
    async with context_lock:
        if conversation_id in conversation_context:
            lock = _context_lock_pool.get(conversation_id)
            async with lock:
                # 二次确认：获取 per-conversation 锁期间可能已被其他路径删除
                if conversation_id in conversation_context:
                    del conversation_context[conversation_id]
                    return True
        return False


def clear_compressed_session(conversation_id: str) -> bool:
    """
    清除指定会话的压缩摘要和 Agent 历史。

    在会话切换、进出特定模式（如 Plan Mode）、安全扫描触发 reset 时调用，
    防止跨会话缓存穿透。

    Args:
        conversation_id: 会话 ID

    Returns:
        是否成功清除
    """
    ctx = conversation_context.get(conversation_id)
    cleared = False
    if ctx:
        if "compressed_session" in ctx:
            del ctx["compressed_session"]
            cleared = True
        if "agent_history" in ctx:
            del ctx["agent_history"]
            cleared = True
    if cleared:
        logger.debug(f"已清除会话 {conversation_id} 的压缩摘要和 Agent 历史")
    return cleared


def _get_agent_history_max_msgs() -> int:
    return ContextManagerConfig.from_global().agent_history_max_msgs


async def get_compressed_session(conversation_id: str) -> list:
    """
    获取会话的压缩摘要消息列表。

    在 context_lock 保护下读取，与 update_context 的写路径使用相同锁层级，
    防止读取过程中被 clear_conversation_context 并发删除。

    Args:
        conversation_id: 会话 ID

    Returns:
        压缩摘要消息列表（可能为空）
    """
    async with context_lock:
        ctx = conversation_context.get(conversation_id)
        if ctx is None:
            return []
        # 浅复制：返回的快照不受并发修改影响
        return list(ctx.get("compressed_session", []))


async def get_agent_history(conversation_id: str) -> list[dict[str, Any]]:
    """
    获取会话的 Agent 消息历史（不含 system prompt）。

    在 _history_lock_pool.get()（per-conversation 锁）保护下读取，
    与 commit_agent_history() 的写路径使用同一锁，实现双向锁保护。

    使用 per-conversation 锁而非全局 context_lock 的原因：
      - 不同会话的读操作互不阻塞，提高并发度
      - 与写路径 (commit_agent_history) 锁对称，消除读-写竞态窗口
      - 配合 .get() 防御，即使并发删除 entry 也不会崩溃

    用于在下一次 Agent 调用时重建消息前缀，确保 Provider 前缀缓存命中。

    Args:
        conversation_id: 会话 ID

    Returns:
        Agent 历史消息列表
    """
    async with _history_lock_pool.get(conversation_id):
        ctx = conversation_context.get(conversation_id)
        if ctx is None:
            return []
        # 浅复制：返回的快照不受并发 append 影响
        return list(ctx.get("agent_history", []))


async def set_agent_history(conversation_id: str, messages: list[dict[str, Any]]) -> None:
    """
    保存会话的 Agent 消息历史。

    ⚠ 危险操作 — 全量替换而非追加

    本函数执行**全量替换**操作，直接将传入的 messages 设为 agent_history。
    这与 commit_agent_history() 的**追加**语义完全不同：

    ┌─────────────────────────────────────────────────────────────────┐
    │ 对比               set_agent_history        commit_agent_history│
    ├─────────────────────────────────────────────────────────────────┤
    │ 语义              全量替换                   追加到末尾           │
    │ 并发安全           ❌ 不安全的覆盖             ✅ per-conv 锁+追加  │
    │ 使用场景           初始化/重置                 正常对话提交         │
    └─────────────────────────────────────────────────────────────────┘

    并发风险：
      如果同一会话的两条消息几乎同时到达，各自都调用了 set_agent_history：
        - 消息 A 完成 → set [A_user, A_assistant]     → agent_history = [A...]
        - 消息 B 完成 → set [B_user, B_assistant]     → agent_history = [B...]  ⚠ A 被覆盖丢失
      而使用 commit_agent_history 则为：
        - 消息 A 完成 → commit [A_user, A_assistant]  → agent_history = [...旧, A_user, A_assistant]
        - 消息 B 完成 → commit [B_user, B_assistant]  → agent_history = [...旧, A_user, A_assistant, B_user, B_assistant]
        - 无覆盖

    使用约束：
      - 只在 Agent 模式初始化/重置场景调用（如切换 Plan Mode、清空后重建历史）
      - 常规对话提交请使用 commit_agent_history()
      - 调用者需自行确保调用时没有并发写入（如在切换/初始化流程中串行执行）

    Args:
        conversation_id: 会话 ID
        messages: Agent 循环最终的消息列表（可能包含 system prompt）
    """
    max_msgs = _get_agent_history_max_msgs()
    history = [m for m in messages if m.get("role") != "system"]
    if len(history) > max_msgs:
        history = history[-max_msgs:]
    async with context_lock:
        if conversation_id in conversation_context:
            conversation_context[conversation_id]["agent_history"] = history


# ── Per-Conversation Lock Pools ────────────────────────────────────
#
# 使用 _LruLockPool 管理两类 per-conversation 锁：
#   _context_lock_pool : 保护 update_context / get_context_messages / clear_conversation_context
#   _history_lock_pool  : 保护 commit_agent_history / get_agent_history
#
# 两者独立，避免 agent_history 操作与上下文操作竞争同一把锁。
#
# 锁获取顺序（所有路径一致，防死锁）：
#   始终先全局锁 (context_lock) → 后 per-conversation 锁
#   clear_conversation_context 在全局锁内部嵌套获取 per-conversation 锁。
#   update_context / get_context_messages 在全局锁释放后再获取 per-conversation 锁。

_context_lock_pool = _LruLockPool(max_size=2000)
_history_lock_pool = _LruLockPool(max_size=2000)


async def commit_agent_history(conversation_id: str, pending_messages: list[dict[str, Any]]) -> bool:
    """
    延迟提交 Agent 本轮对话历史。

    设计目标：解决同一会话并发消息的 agent_history 写覆盖问题。
    Agent 在运行时持有本地副本（pending_messages = [user_msg, assistant_msg]），
    在发送回复成功后再调用此函数将本轮对话附加到全局历史。

    流程：
      1. 获取 per-conversation 锁（仅本会话竞争）
      2. 读取当前全局 agent_history
      3. 将 pending_messages 附加到末尾（⚠ 追加而非替换）
      4. 截断到 agent_history_max_msgs
      5. 写回全局

    为什么是追加而非替换：
      - 消息 A、B 同时到达同一会话
      - A 先完成 → commit [A_user, A_assistant]
      - B 后完成 → commit [B_user, B_assistant] 追加到 A 之后
      - 最终历史 = [...旧历史, A_user, A_assistant, B_user, B_assistant]
      - 无覆盖，无丢失

    上下文条目不存在时的处理：
      短期上下文条目由 update_context() 惰性创建，而本轮 update_context 仅在
      send_reply 之后的后台 store_memories 任务中执行。因此 commit 执行时条目
      可能尚未创建或已被删除，常见场景：
        - 会话空闲超过 context_expire_time，get_context_messages 读取时已删除
        - 热重载 clear_all_caches() 清空全部短期上下文
        - LRU 清理（context_max_conversations 上限）淘汰不活跃会话
      commit 会惰性重建最小条目（与 update_context 的 Phase 1 schema 一致）并
      写入本轮历史，避免 Agent 历史静默丢失。

    Args:
        conversation_id: 会话 ID
        pending_messages: 本轮待提交的消息列表，格式为
                         [{"role": "user", "content": ..., "name": ...},
                          {"role": "assistant", "content": ...}]

    Returns:
        True 表示提交成功（上下文条目缺失时惰性重建，不再丢弃）
    """
    if not pending_messages:
        return True

    max_msgs = _get_agent_history_max_msgs()
    async with _history_lock_pool.get(conversation_id):
        # 使用 .get() 而非下标：clear_conversation_context 可能在 in 检查后删除 entry
        ctx = conversation_context.get(conversation_id)
        if ctx is None:
            # 条目不存在（见 docstring：空闲过期 / 热重载清缓存 / LRU 清理 /
            # 会话首条消息时后台 update_context 尚未执行）。
            # 惰性重建最小条目并写入本轮历史，与 update_context 的 Phase 1 创建行为一致。
            ctx = {
                "messages": [],
                "last_time": time.time(),
                "scan_count": 0,
                "agent_history": list(pending_messages),
            }
            conversation_context[conversation_id] = ctx
            return True
        current = ctx.get("agent_history", [])
        updated = current + list(pending_messages)
        if len(updated) > max_msgs:
            updated = updated[-max_msgs:]
        ctx["agent_history"] = updated
        return True


def _get_context_lock(conv_id: str) -> asyncio.Lock:
    """返回指定会话的上下文锁（用于测试）"""
    return _context_lock_pool.get(conv_id)


def _get_history_lock(conv_id: str) -> asyncio.Lock:
    """返回指定会话的 Agent 历史锁（用于测试和 security 模块）"""
    return _history_lock_pool.get(conv_id)


__all__ = [
    "_get_context_lock",
    "_get_history_lock",
    "clear_compressed_session",
    "clear_conversation_context",
    "commit_agent_history",
    "context_lock",
    "conversation_context",
    "get_agent_history",
    "get_compressed_session",
    "get_context_messages",
    "get_conversation_id",
    "set_agent_history",
    "update_context",
]
