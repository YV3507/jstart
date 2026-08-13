# core/services/agent_compaction.py
"""Agent 压缩、卸载与辅助逻辑

以 Mixin 方式为 AgentService 提供：
  - 上下文水位检测与自动压缩
  - 工具对回收
  - 工具结果卸载
  - 消息清理
  - 缓存预热
"""

import json
import time
from pathlib import Path
from typing import Any

from core.config_view import AgentServiceConfig
from core.services.read_gate import read_gate
from utils.infra.logger import logger
from utils.infra.savings import SavingsMeasurement, collector
from utils.state.compaction import (
    CompactionHistoryEntry,
    is_backing_off,
)
from utils.state.compaction import (
    record as _record_compaction,
)
from utils.state.compaction import (
    record_failure as _record_compaction_failure,
)
from utils.state.compaction import (
    reset_backoff as _reset_compaction_backoff,
)
from utils.state.conversation_store import get_context as _get_conversation_context

# 状态性工具（_adjust_effort）结果的内容前缀标记。
# tool_call_id 是 LLM 生成的随机 call id（不含工具名），
# 只能通过结果内容识别状态性工具结果，与 agent.py 中追加的内容保持一致。
_EFFORT_RESULT_MARKER = "effort 已调整为:"


def _is_stateful_tool_result(msg: dict[str, Any]) -> bool:
    """判断 tool 结果消息是否为状态性工具结果（不可回收/卸载/替换）。

    tool_call_id 是 LLM 生成的随机 call id（通常不含工具名），
    因此优先按结果内容前缀识别；同时兼容旧式 call id 前缀（adjust_effort_*），
    保证两套约定下都能正确豁免状态性工具结果。
    """
    if msg.get("content", "").startswith(_EFFORT_RESULT_MARKER):
        return True
    return msg.get("tool_call_id", "").startswith("adjust_effort")


class AgentCompactionMixin:
    """Agent 压缩与资源管理混入

    依赖宿主提供 self._get_cfg()、self.last_prompt_tokens。
    """

    # 类型标注：由宿主类在 __init__ 中赋值
    last_prompt_tokens: int = 0

    WATER_LEVEL_GREEN = "green"
    WATER_LEVEL_YELLOW = "yellow"
    WATER_LEVEL_RED = "red"

    # ── P0: 水位追踪（per-conversation）────────────────────────────

    def _get_prompt_tokens(self, conversation_id: str | None = None) -> int:
        """读取指定会话的水位追踪值。

        conversation_id 存在时优先读 per-conversation 值（AgentService 全局单例下
        多会话并发安全）；否则回退到实例属性（兼容旧测试与未启用追踪的场景）。
        """
        if conversation_id is not None:
            by_cid = getattr(self, "_prompt_tokens_by_cid", None)
            if by_cid:
                return by_cid.get(conversation_id, 0)
        return self.last_prompt_tokens

    def _set_prompt_tokens(self, conversation_id: str | None, value: int) -> None:
        """写入指定会话的水位追踪值。"""
        if conversation_id is not None:
            by_cid = getattr(self, "_prompt_tokens_by_cid", None)
            if by_cid is None:
                by_cid = {}
                self._prompt_tokens_by_cid = by_cid
            by_cid[conversation_id] = value
        else:
            self.last_prompt_tokens = value

    def _reset_prompt_tokens(self, conversation_id: str | None) -> None:
        """清零指定会话的水位追踪值。"""
        if conversation_id is not None:
            by_cid = getattr(self, "_prompt_tokens_by_cid", None)
            if by_cid:
                by_cid.pop(conversation_id, None)
        else:
            self.last_prompt_tokens = 0

    # ── P0: 消息序列稳定化 (syncSessionToMessages) ──────────────────

    def _sync_messages(
        self,
        messages: list[dict[str, Any]],
        conversation_id: str,
    ) -> list[dict[str, Any]]:
        """稳定消息序列：系统消息 + 压缩摘要 + 其余消息（去重压缩摘要）。"""
        if not messages:
            return messages
        system_msgs = [m for m in messages if m.get("role") == "system"]
        compressed_msgs = self._get_compressed_session(conversation_id)
        # 压缩摘要（name="compressed_summary", role=assistant）可能已由
        # 调用方（_build_agent_messages）注入到 messages 中，若再作为
        # other_msgs 追加会造成同一摘要重复出现、浪费 token。
        compressed_keys = {
            (m.get("role"), m.get("name"))
            for m in compressed_msgs
            if m.get("name")
        }
        other_msgs = [
            m for m in messages
            if m.get("role") != "system"
            and (m.get("role"), m.get("name")) not in compressed_keys
        ]
        ordered = list(system_msgs)
        ordered.extend(compressed_msgs)
        ordered.extend(other_msgs)
        return ordered

    def _get_compressed_session(self, conversation_id: str) -> list[dict[str, Any]]:
        """读取会话的压缩摘要消息列表（无摘要时返回空列表）。"""
        ctx = _get_conversation_context().get(conversation_id)
        if ctx is None:
            return []
        return ctx.get("compressed_session", [])

    # ── P0: 上下文水位检测 ──────────────────────────────────────────

    def _calc_water_level(
        self,
        cfg: AgentServiceConfig,
        conversation_id: str | None = None,
    ) -> tuple[str, float]:
        """按 token 占用率计算上下文水位（绿/黄/红），返回 (水位, 占用率)。"""
        usage = self._get_prompt_tokens(conversation_id)
        window = cfg.context_window_size
        if window <= 0:
            return self.WATER_LEVEL_GREEN, 0.0
        score = usage / window
        if score >= cfg.auto_compact_pct / 100.0:
            return self.WATER_LEVEL_RED, score
        if score >= cfg.water_level_yellow_ratio:
            return self.WATER_LEVEL_YELLOW, score
        return self.WATER_LEVEL_GREEN, score

    # ── P1: 工具对回收 ─────────────────────────────────────────────

    async def _recycle_tool_pairs_if_needed(
        self,
        messages: list[dict[str, Any]],
        conversation_id: str,
        excess_tokens: int,
    ) -> list[dict[str, Any]]:
        """回收可回收的工具调用对为摘要消息，返回更新后的消息序列。"""
        recyclable_pairs = self._find_recyclable_pairs(messages)
        if not recyclable_pairs:
            return messages
        logger.info(
            f"水位黄色，回收 {len(recyclable_pairs)} 个工具调用对 "
            f"(excess_tokens={excess_tokens})"
        )
        summary_text = self._build_tool_pair_summary(recyclable_pairs)
        summary_msg = {"role": "assistant", "content": f"【工具调用摘要】\n{summary_text}"}
        recyclable_indices = set()
        for pair in recyclable_pairs:
            recyclable_indices.update(pair["indices"])
        remaining = [
            m for i, m in enumerate(messages)
            if i not in recyclable_indices
        ]
        if recyclable_indices:
            insert_at = min(recyclable_indices)
            remaining.insert(insert_at, summary_msg)
        # 与既有压缩摘要（红色水位会话压缩）链式合并，而非整体覆盖，
        # 避免此前的会话级压缩摘要被工具对摘要冲掉导致长期上下文丢失
        existing = self._get_compressed_session(conversation_id)
        if existing:
            merged_content = (
                f"{existing[0].get('content', '')}\n\n[工具调用摘要]\n{summary_text}"
            )
        else:
            merged_content = f"【工具调用摘要】\n{summary_text}"
        self._save_compressed_session(conversation_id, {
            "role": "assistant", "name": "compressed_summary", "content": merged_content,
        })
        logger.debug(f"工具对回收完成: {len(recyclable_pairs)} 对 → 1 条摘要")
        return remaining

    def _find_recyclable_pairs(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """查找可回收的 assistant(tool_calls) + tool 结果对（豁免状态性/插件保护消息）。"""
        pairs = []
        i = 0
        while i < len(messages):
            msg = messages[i]
            if msg.get("role") == "assistant" and msg.get("tool_calls"):
                tool_indices = []
                j = i + 1
                while j < len(messages) and messages[j].get("role") == "tool":
                    tool_indices.append(j)
                    j += 1
                if tool_indices:
                    if j < len(messages):
                        tools = [messages[t] for t in tool_indices]
                        # 豁免条件：状态性工具结果（_adjust_effort）与插件保护消息
                        # 不可回收，否则会丢失 effort 状态信号、破坏插件注入上下文，
                        # 与 _micro_compact / _execute_compaction 的豁免语义保持一致。
                        exempt = (
                            msg.get("_plugin_meta")
                            or any(t.get("_plugin_meta") for t in tools)
                            or any(_is_stateful_tool_result(t) for t in tools)
                        )
                        if not exempt:
                            pairs.append({
                                "indices": [i, *tool_indices],
                                "assistant": msg,
                                "tools": tools,
                            })
                    i = j
                else:
                    i += 1
            else:
                i += 1
        return pairs

    def _build_tool_pair_summary(self, pairs: list[dict[str, Any]]) -> str:
        parts = []
        for idx, pair in enumerate(pairs):
            asst = pair["assistant"]
            func_name = "unknown"
            if asst.get("tool_calls"):
                for tc in asst["tool_calls"]:
                    if isinstance(tc, dict):
                        func_name = tc.get("function", {}).get("name", "unknown")
                    else:
                        func_name = tc.function.name
                    break
            results_preview_parts = []
            for t in pair["tools"]:
                content = t.get("content", "")
                preview = content[:200] if content else "(empty)"
                results_preview_parts.append(preview)
            results_preview = "; ".join(results_preview_parts)
            parts.append(f"[{idx+1}] {func_name}: {results_preview[:200]}")
        return "\n".join(parts)

    # ── P0: 自动压缩 (executeCompaction) ───────────────────────────

    async def _execute_compaction(
        self,
        llm_service,
        messages: list[dict[str, Any]],
        conversation_id: str,
        cfg: AgentServiceConfig,
    ) -> list[dict[str, Any]]:
        """执行会话级自动压缩：生成摘要并替换工作区消息（受 backoff 保护）。"""
        if is_backing_off(limit=cfg.compaction_backoff_limit):
            logger.warning(
                f"压缩 backoff 保护生效（连续失败 ≥ {cfg.compaction_backoff_limit} 次且在冷却期内），跳过本次压缩"
            )
            return messages
        existing_summary = self._get_compressed_session(conversation_id)
        non_system_msgs = [m for m in messages if m.get("role") != "system" and not m.get("_plugin_meta")]
        if not non_system_msgs:
            return messages
        tokens_before = (
            self._get_prompt_tokens(conversation_id)
            if self._get_prompt_tokens(conversation_id)
            else len(str(messages))
        )
        compress_prompt = self._build_compress_prompt(existing_summary, non_system_msgs)
        try:
            model = cfg.compression_summary_model or cfg.agent_tool_model or cfg.llm_model
            summary = await llm_service.call(
                model=model,
                messages=[{"role": "user", "content": compress_prompt}],
                temperature=cfg.compression_summary_temperature,
                max_tokens=2048,
            )
            if not summary:
                logger.warning("压缩摘要为空，跳过压缩")
                _record_compaction_failure("压缩摘要为空", limit=cfg.compaction_backoff_limit)
                return messages
        except Exception as e:
            logger.error(f"压缩摘要生成失败: {e}")
            _record_compaction_failure(f"摘要生成异常: {e}", limit=cfg.compaction_backoff_limit)
            return messages
        summary_text = summary.strip()
        if existing_summary:
            existing_content = existing_summary[0].get("content", "") if existing_summary else ""
            summary_text = f"{existing_content}\n\n[新摘要]\n{summary_text}"
        compressed_msg = {"role": "assistant", "name": "compressed_summary", "content": summary_text}
        self._save_compressed_session(conversation_id, compressed_msg)

        # 提取插件保护消息（带 _plugin_meta 标记），确保它们不被压缩移除
        system_msgs = [m for m in messages if m.get("role") == "system"]
        plugin_msgs = [m for m in messages if m.get("_plugin_meta")]
        workspace = [m for m in messages if m.get("role") != "system" and not m.get("_plugin_meta")]

        keep_count = cfg.compaction_keep_msgs
        if keep_count <= 0:
            # compaction_keep_msgs=0：压缩后不保留任何工作区消息
            # （-0 切片会误保留全部，导致压缩不生效）
            truncated_workspace = []
        else:
            truncated_workspace = workspace[-keep_count:] if len(workspace) > keep_count else workspace
        compressed = [compressed_msg]
        result = list(system_msgs) + plugin_msgs + compressed + truncated_workspace
        result = self._sanitize_messages(result)
        # 统计单位保持一致：last_prompt_tokens 可用时用 token 估算，
        # 否则 before/after 均用字符数，避免 token 与字符混算导致统计失真
        if self._get_prompt_tokens(conversation_id):
            from utils.infra.token_counter import estimate_messages_tokens
            tokens_after = estimate_messages_tokens(result)
        else:
            tokens_after = len(str(result))
        token_saved = max(0, tokens_before - tokens_after)
        entry = CompactionHistoryEntry(
            timestamp_ms=int(time.time() * 1000),
            kind="session_compress",
            tokens_before=tokens_before,
            tokens_after=tokens_after,
            token_saved=token_saved,
            item_count=len(non_system_msgs),
        )
        _record_compaction(entry)
        # 压缩成功：清零连续失败计数并恢复 NORMAL 状态。
        # record() 本身会递增计数，此处必须重置，否则连续压缩成功也会
        # 误触发 BACKING_OFF/EMERGENCY 状态机（backoff 只应统计失败）。
        _reset_compaction_backoff()
        logger.info(
            f"压缩完成: tokens {tokens_before} → {tokens_after} "
            f"(saved {token_saved}), msgs {len(non_system_msgs)} → {keep_count}"
        )
        return result

    def _build_compress_prompt(
        self,
        existing_summary: list[dict[str, Any]],
        messages: list[dict[str, Any]],
    ) -> str:
        parts = []
        if existing_summary:
            parts.append("【已有压缩摘要】\n" + existing_summary[0].get("content", ""))
        parts.append("【待压缩消息】")
        for msg in messages:
            role = msg.get("role", "unknown")
            content = msg.get("content", "")
            if not content and msg.get("tool_calls"):
                content = f"[调用工具: {', '.join(tc['function']['name'] for tc in msg['tool_calls'])}]"
            parts.append(f"{role}: {content[:500]}")
        parts.append(
            "\n请将以上对话内容压缩为一段保持关键信息的摘要，"
            "保留用户意图、工具调用结果和重要上下文。"
        )
        return "\n\n".join(parts)

    def _save_compressed_session(self, conversation_id: str, compressed_msg: dict[str, Any]) -> None:
        ctx = _get_conversation_context().get(conversation_id)
        if ctx is None:
            _get_conversation_context()[conversation_id] = {
                "messages": [],
                "last_time": time.time(),
                "compressed_session": [compressed_msg],
            }
        else:
            ctx["compressed_session"] = [compressed_msg]

    # ── P1: 工具结果卸载 ───────────────────────────────────────────

    async def _tool_result_for_llm(
        self,
        result: str,
        tool_call_id: str,
        conversation_id: str,
        cfg: AgentServiceConfig,
    ) -> str:
        """处理工具结果供 LLM 使用：Read Gate 去重 + 超长结果卸载。"""
        # Read Gate 去重：对工具结果做 hash 比对，避免重复内容占用 token
        # check() 返回的 deduped 在命中时是摘要、未命中时是原文，
        # 两个分支取值相同，无需 if/else 区分。
        deduped, cached = read_gate.check(conversation_id, result, tool_call_id)
        if cached:
            logger.debug(
                f"Read Gate 命中: {tool_call_id}, "
                f"原始 {len(result)} chars → 摘要 {len(deduped)} chars "
                f"(节省 {len(result) - len(deduped)} chars)"
            )
        content = deduped

        max_chars = cfg.default_max_result_chars
        if len(content) <= max_chars:
            return content
        return await self._offload_result(content, tool_call_id, conversation_id)

    async def _offload_result(
        self,
        content: str,
        tool_call_id: str,
        conversation_id: str,
    ) -> str:
        try:
            file_path = self._write_tool_result_file(content, tool_call_id, conversation_id)
            logger.debug(f"工具结果已卸载: {file_path} ({len(content)} chars)")
            return self._build_preview_message(content, str(file_path))
        except Exception as e:
            logger.error(f"卸载工具结果失败: {e}")
            return self._build_inline_preview(content)

    @staticmethod
    def _tool_result_store_dir(conversation_id: str) -> Path:
        """返回工具结果落盘目录（data/tool-results/{conversation_id}）。"""
        base_dir = Path("data/tool-results")
        if not base_dir.is_absolute():
            base_dir = Path.cwd() / base_dir
        return base_dir / conversation_id

    def _write_tool_result_file(self, content: str, tool_call_id: str, conversation_id: str) -> Path:
        """将工具结果落盘为 JSON 文件（同步 IO，供 async/sync 两处复用）。

        Returns:
            已写入的文件路径

        Raises:
            OSError / json.JSONEncodeError: 落盘失败时抛出，由调用方决定降级策略
        """
        store_dir = self._tool_result_store_dir(conversation_id)
        store_dir.mkdir(parents=True, exist_ok=True)
        file_path = store_dir / f"{tool_call_id}.json"
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(
                {"content": content, "tool_call_id": tool_call_id, "timestamp": time.time()},
                f,
                ensure_ascii=False,
            )
        return file_path

    def _build_preview_message(self, content: str, file_path: str) -> str:
        lines = content.split("\n")
        preview_lines = lines[:20]
        total_size = len(content)
        preview = "\n".join(preview_lines)
        return (
            f"【工具结果已卸载到本地文件】\n"
            f"路径: {file_path}\n"
            f"总大小: {total_size} 字符\n"
            f"预览:\n{preview}\n"
            f"... (共 {len(lines)} 行, 已省略)"
        )

    def _build_inline_preview(self, content: str, max_chars: int = 3000) -> str:
        if len(content) <= max_chars:
            return content
        return content[:max_chars] + f"\n... (已截断 {len(content) - max_chars} 字符)"

    # ── P1: 累积卸载阈值 ───────────────────────────────────────────

    def _check_cumulative_offload(
        self,
        tool_results: list[dict[str, Any]],
        total_result_chars: int,
        cfg: AgentServiceConfig,
    ) -> list[dict[str, Any]]:
        if total_result_chars <= cfg.cumulative_offload_threshold:
            return tool_results
        logger.info(
            f"累积卸载触发: {total_result_chars} chars > {cfg.cumulative_offload_threshold} threshold"
        )
        for tr in tool_results:
            content = tr.get("content", "")
            if len(content) > 500:
                tr["content"] = self._build_inline_preview(content, max_chars=500)
        return tool_results

    async def _enforce_batch_budget(
        self,
        tool_responses: list[dict[str, Any]],
        conversation_id: str,
        cfg: AgentServiceConfig,
    ) -> list[dict[str, Any]]:
        """贪心批次预算控制：从最大的结果开始卸载，直到总大小回到预算内。

        免于卸载：
        - 已经 offload 过的（content 中包含 "【工具结果已卸载到本地文件】" 标记）
        - 已经带有 "<compressed:" 标记的（Pipeline 压缩结果）
        - 小于 MIN_BLOCK（4096 chars）的小结果
        - 状态性工具结果（内容带 effort 标记或 tool_call_id 以 "adjust_effort" 开头）
        """
        BATCH_BUDGET_CHARS = cfg.cumulative_offload_threshold
        MIN_BLOCK = 4096
        OFFLOAD_MARKER = "【工具结果已卸载到本地文件】"

        # 计算当前总大小
        total_chars = sum(len(tr.get("content", "")) for tr in tool_responses)
        if total_chars <= BATCH_BUDGET_CHARS:
            return tool_responses

        logger.info(
            f"批次预算控制触发: {total_chars} chars > {BATCH_BUDGET_CHARS} 预算"
        )

        # 收集可卸载的候选结果
        candidates = []
        for tr in tool_responses:
            content = tr.get("content", "")
            tool_call_id = tr.get("tool_call_id", "")

            # 免于卸载检查
            if OFFLOAD_MARKER in content:
                continue  # 已经卸载过
            if "<compressed:" in content:
                continue  # 压缩结果
            if len(content) < MIN_BLOCK:
                continue  # 小结果
            if _is_stateful_tool_result(tr):
                continue  # 状态性工具

            candidates.append(tr)

        if not candidates:
            logger.info("批次预算控制: 无符合条件的可卸载候选")
            return tool_responses

        # 按内容大小降序排序（从最大的开始卸载）
        candidates.sort(key=lambda tr: len(tr.get("content", "")), reverse=True)

        # 贪心卸载
        current_total = total_chars
        offloaded_count = 0

        for tr in candidates:
            if current_total <= BATCH_BUDGET_CHARS:
                break
            content = tr.get("content", "")
            tool_call_id = tr.get("tool_call_id", "")
            content_len = len(content)

            placeholder = await self._offload_result(content, tool_call_id, conversation_id)
            saved = content_len - len(placeholder)
            tr["content"] = placeholder
            current_total = current_total - content_len + len(placeholder)
            offloaded_count += 1

            collector.record(SavingsMeasurement(
                component="batch_budget",
                original_chars=content_len,
                delivered_chars=len(placeholder),
                saved_chars=saved,
                strategy="greedy_offload",
            ))

            logger.info(
                f"卸载工具结果 {tool_call_id}: {content_len} chars → "
                f"{len(placeholder)} chars (节省 {saved} chars)"
            )

        logger.info(
            f"批次预算控制完成: 卸载 {offloaded_count} 个结果, "
            f"总大小 {total_chars} → {current_total} chars"
        )
        return tool_responses

    # ── 消息清理 ──────────────────────────────────────────────────

    @staticmethod
    def _sanitize_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not messages:
            return messages
        sanitized: list[dict[str, Any]] = []
        active_tool_call_ids: set = set()
        for msg in messages:
            # 插件标记消息直接保留，不参与任何清理逻辑
            if msg.get("_plugin_meta"):
                sanitized.append(msg)
                continue

            role = msg.get("role")
            if role == "assistant" and msg.get("tool_calls"):
                sanitized.append(msg)
                active_tool_call_ids = set()
                for tc in msg.get("tool_calls", []):
                    if isinstance(tc, dict):
                        tc_id = tc.get("id")
                    else:
                        tc_id = getattr(tc, "id", None)
                    if tc_id:
                        active_tool_call_ids.add(tc_id)
                continue
            if role == "tool":
                tool_call_id = msg.get("tool_call_id")
                if tool_call_id and tool_call_id in active_tool_call_ids:
                    sanitized.append(msg)
                else:
                    logger.warning(
                        f"检测到孤立 tool 消息 (tool_call_id={tool_call_id})，"
                        f"转为 assistant 消息"
                    )
                    content = msg.get("content", "")
                    sanitized.append({"role": "assistant", "content": f"[工具结果摘要] {content[:500]}"})
                continue
            if role == "assistant":
                active_tool_call_ids = set()
            sanitized.append(msg)
        return sanitized

    # ── MicroCompact: 利用缓存 TTL 清理过期工具结果 ───────────────

    CACHE_TTL_SECONDS = 300  # DeepSeek prefix cache TTL

    def _micro_compact(
        self,
        messages: list[dict[str, Any]],
        conversation_id: str,
        cfg: AgentServiceConfig,
    ) -> list[dict[str, Any]]:
        """
        MicroCompact — 清理已过 Provider 缓存 TTL 的旧工具结果。

        逻辑：
        1. 找到所有超过 CACHE_TTL_SECONDS 的 tool result 消息
        2. 替换为占位符 [tool_result expired, ref: /path/to/file]
        3. 保留最后一轮 assistant 消息中所有 tool_use ID 对应的 result
        4. 不碰状态性工具结果（_adjust_effort 等）
        """
        if not messages:
            return messages

        # 收集最后一轮 assistant 消息中的 tool_call IDs（这些结果模型还没消费）
        last_tool_call_ids: set = set()
        for msg in reversed(messages):
            if msg.get("role") == "assistant" and msg.get("tool_calls"):
                for tc in msg.get("tool_calls", []):
                    if isinstance(tc, dict):
                        tc_id = tc.get("id")
                    else:
                        tc_id = getattr(tc, "id", None)
                    if tc_id:
                        last_tool_call_ids.add(tc_id)
                break  # 只取最后一轮

        modified = list(messages)
        replaced_count = 0
        total_original_chars = 0
        # 循环内条件赋值，先初始化避免类型检查器判定未绑定
        placeholder = ""
        OFFLOAD_MARKER = "【工具结果已卸载到本地文件】"
        now = time.time()

        for i, msg in enumerate(modified):
            if msg.get("role") != "tool":
                continue

            tool_call_id = msg.get("tool_call_id", "")
            if not tool_call_id:
                continue

            # 不碰状态性工具结果
            if _is_stateful_tool_result(msg):
                continue

            # 如果是最后一轮 assistant 对应的 tool result，保留（模型还没消费）
            if tool_call_id in last_tool_call_ids:
                continue

            # 如果已经被替换过或已卸载，跳过
            content = msg.get("content", "")
            if content.startswith("[tool_result expired"):
                continue
            if OFFLOAD_MARKER in content:
                continue

            # 按创建时间判断是否已过 Provider 缓存 TTL：
            # 新鲜结果（如本回合刚产生的）不得替换，否则模型后续
            # 追问/总结早期内容时信息缺失，且变更前缀破坏 prefix cache。
            created_at = msg.get("_created_at")
            if created_at is None:
                # 无时间戳的消息（压缩摘要等历史恢复场景）：无法判定年龄，
                # 保守跳过，避免误删内容
                continue
            if now - created_at < self.CACHE_TTL_SECONDS:
                continue

            # 替换为占位符：先将真实内容落盘，占位符引用真实文件路径，
            # 避免使用虚假路径导致内容永久丢失、模型被误导。
            placeholder = self._expired_tool_placeholder(content, tool_call_id, conversation_id)

            # 替换为占位符
            original_len = len(content)
            modified[i] = {
                **msg,
                "content": placeholder,
            }
            replaced_count += 1
            total_original_chars += original_len

        if replaced_count > 0:
            delivered_chars = len(placeholder) * replaced_count
            logger.info(
                f"MicroCompact: 替换了 {replaced_count} 条过期工具结果, "
                f"节省 {total_original_chars - delivered_chars} chars"
            )
            collector.record(SavingsMeasurement(
                component="micro_compact",
                original_chars=total_original_chars,
                delivered_chars=delivered_chars,
                saved_chars=total_original_chars - delivered_chars,
                strategy="cache_ttl",
            ))

        return modified

    def _expired_tool_placeholder(
        self, content: str, tool_call_id: str, conversation_id: str
    ) -> str:
        """生成过期工具结果占位符。

        优先将内容落盘到真实文件并引用其路径；落盘失败时降级为
        诚实的"内容已丢弃"占位符（不伪造文件引用）。
        """
        try:
            file_path = self._write_tool_result_file(content, tool_call_id, conversation_id)
            return f"[tool_result expired, ref: {file_path}]"
        except Exception as e:
            logger.warning(f"MicroCompact 工具结果落盘失败，内容将丢弃: {e}")
            return "[tool_result expired, content discarded]"

    # ── 缓存预热 ──────────────────────────────────────────────────

    async def warm_cache(self, llm_service, messages: list, model: str) -> None:
        try:
            stream = await llm_service.client.chat.completions.create(
                model=model,
                messages=messages,
                max_tokens=2,
                temperature=0,
                stream=True,
            )
            async for _ in stream:
                pass
            logger.debug(f"warm_cache 完成 ({len(messages)} msgs)")
        except Exception as e:
            logger.debug(f"warm_cache 跳过: {e}")
