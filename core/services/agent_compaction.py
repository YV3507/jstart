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
from typing import List, Dict, Any, Tuple

from core.config_view import AgentServiceConfig
from utils.infra.logger import logger
from utils.state.conversation_store import get_context as _get_conversation_context
from utils.state.compaction import record as _record_compaction, get_backoff_count, reset_backoff as _reset_compaction_backoff, CompactionHistoryEntry


class AgentCompactionMixin:
    """Agent 压缩与资源管理混入

    依赖宿主提供 self._get_cfg()、self.last_prompt_tokens。
    """

    # 类型标注：由宿主类在 __init__ 中赋值
    last_prompt_tokens: int = 0

    WATER_LEVEL_GREEN = "green"
    WATER_LEVEL_YELLOW = "yellow"
    WATER_LEVEL_RED = "red"

    # ── P0: 消息序列稳定化 (syncSessionToMessages) ──────────────────

    def _sync_messages(
        self,
        messages: List[Dict[str, Any]],
        conversation_id: str,
    ) -> List[Dict[str, Any]]:
        if not messages:
            return messages
        system_msgs = [m for m in messages if m.get("role") == "system"]
        compressed_msgs = self._get_compressed_session(conversation_id)
        other_msgs = [m for m in messages if m.get("role") != "system"]
        ordered = list(system_msgs)
        ordered.extend(compressed_msgs)
        ordered.extend(other_msgs)
        return ordered

    def _get_compressed_session(self, conversation_id: str) -> List[Dict[str, Any]]:
        ctx = _get_conversation_context().get(conversation_id)
        if ctx is None:
            return []
        return ctx.get("compressed_session", [])

    # ── P0: 上下文水位检测 ──────────────────────────────────────────

    def _calc_water_level(self, cfg: AgentServiceConfig) -> Tuple[str, float]:
        usage = self.last_prompt_tokens
        window = cfg.context_window_size
        if window <= 0:
            return self.WATER_LEVEL_GREEN, 0.0
        score = usage / window
        if score >= cfg.auto_compact_pct / 100.0:
            return self.WATER_LEVEL_RED, score
        elif score >= cfg.water_level_yellow_ratio:
            return self.WATER_LEVEL_YELLOW, score
        else:
            return self.WATER_LEVEL_GREEN, score

    # ── P1: 工具对回收 ─────────────────────────────────────────────

    async def _recycle_tool_pairs_if_needed(
        self,
        messages: List[Dict[str, Any]],
        conversation_id: str,
        excess_tokens: int,
    ) -> List[Dict[str, Any]]:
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
        self._save_compressed_session(conversation_id, summary_msg)
        logger.debug(f"工具对回收完成: {len(recyclable_pairs)} 对 → 1 条摘要")
        return remaining

    def _find_recyclable_pairs(self, messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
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
                        pairs.append({
                            "indices": [i] + tool_indices,
                            "assistant": msg,
                            "tools": [messages[t] for t in tool_indices],
                        })
                    i = j
                else:
                    i += 1
            else:
                i += 1
        return pairs

    def _build_tool_pair_summary(self, pairs: List[Dict[str, Any]]) -> str:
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
            results_preview = ""
            for t in pair["tools"]:
                content = t.get("content", "")
                results_preview = content[:200] if content else "(empty)"
            parts.append(f"[{idx+1}] {func_name}: {results_preview[:200]}")
        return "\n".join(parts)

    # ── P0: 自动压缩 (executeCompaction) ───────────────────────────

    async def _execute_compaction(
        self,
        llm_service,
        messages: List[Dict[str, Any]],
        conversation_id: str,
        cfg: AgentServiceConfig,
    ) -> List[Dict[str, Any]]:
        if get_backoff_count() >= cfg.compaction_backoff_limit:
            logger.warning(
                f"压缩 backoff 已达上限 ({cfg.compaction_backoff_limit})，跳过本次压缩"
            )
            return messages
        existing_summary = self._get_compressed_session(conversation_id)
        non_system_msgs = [m for m in messages if m.get("role") != "system" and not m.get("_plugin_meta")]
        if not non_system_msgs:
            return messages
        tokens_before = self.last_prompt_tokens or len(str(messages))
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
                return messages
        except Exception as e:
            logger.error(f"压缩摘要生成失败: {e}")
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
        truncated_workspace = workspace[-keep_count:] if len(workspace) > keep_count else workspace
        compressed = [compressed_msg]
        result = list(system_msgs) + plugin_msgs + compressed + truncated_workspace
        result = self._sanitize_messages(result)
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
        logger.info(
            f"压缩完成: tokens {tokens_before} → {tokens_after} "
            f"(saved {token_saved}), msgs {len(non_system_msgs)} → {keep_count}"
        )
        return result

    def _build_compress_prompt(
        self,
        existing_summary: List[Dict[str, Any]],
        messages: List[Dict[str, Any]],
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

    def _save_compressed_session(self, conversation_id: str, compressed_msg: Dict[str, Any]) -> None:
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
        content = result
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
            base_dir = Path("data/tool-results")
            if not base_dir.is_absolute():
                base_dir = Path.cwd() / base_dir
            store_dir = base_dir / conversation_id
            store_dir.mkdir(parents=True, exist_ok=True)
            file_path = store_dir / f"{tool_call_id}.json"
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump({"content": content, "tool_call_id": tool_call_id, "timestamp": time.time()}, f, ensure_ascii=False)
            logger.debug(f"工具结果已卸载: {file_path} ({len(content)} chars)")
            return self._build_preview_message(content, str(file_path))
        except Exception as e:
            logger.error(f"卸载工具结果失败: {e}")
            return self._build_inline_preview(content)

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
        tool_results: List[Dict[str, Any]],
        total_result_chars: int,
        cfg: AgentServiceConfig,
    ) -> List[Dict[str, Any]]:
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

    # ── 消息清理 ──────────────────────────────────────────────────

    @staticmethod
    def _sanitize_messages(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not messages:
            return messages
        sanitized: List[Dict[str, Any]] = []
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
