"""
消息语义聚集管理器（Message Aggregation Layer）。

职责：
  在管线入口前插入消息缓冲层，将短时间内同用户的连续消息聚合成完整语义单元。
  每个用户会话（user_id:conversation_id）维护一个独立缓冲区，通过超时或数量阈值触发聚集。

设计原理：
  - push() 追加消息片段并检查条件，返回 (aggregated_text or None, is_host)
  - is_host 为 True 时，调用方（handler）应调用 wait_for_aggregation() 等待超时
  - is_host 为 False 时，调用方应直接退出（另一个 handler 已在等待）
  - 只有 host handler 会主动 sleep 等待超时，超时后 flush 返回聚合文本
  - 达到 max_segments 时，任何 handler 均可立即 flush，并通过 asyncio.Event
    唤醒 host handler，避免重复回复

配置项（通过参数传入）：
  - timeout：浮点数秒，默认 3.0 秒（从最后一条消息开始计时）
  - max_segments：整数，默认 10（超过立即 flush）
  - separator：字符串，默认 "\n"（片段之间的连接符）
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Dict, List, Optional, Tuple

from utils.infra.logger import logger


class _AggregationBuffer:
    """单个用户会话的消息聚集缓冲区。

    Attributes:
        user_id: 用户标识
        conversation_id: 会话标识
        text_segments: 消息片段列表
        host_task_id: 当前正在等待聚集的 handler 的 task id
        completed: 当聚集提前完成时（max_segments），用于唤醒 host handler
        result: 聚集完成后的聚合文本
    """

    __slots__ = (
        "user_id", "conversation_id", "text_segments",
        "host_task_id", "completed", "result",
    )

    def __init__(self, user_id: str, conversation_id: str):
        self.user_id = user_id
        self.conversation_id = conversation_id
        self.text_segments: List[str] = []
        self.host_task_id: Optional[int] = None
        self.completed = asyncio.Event()
        self.result: str = ""

    def __repr__(self) -> str:
        return (
            f"_AggregationBuffer(user_id={self.user_id}, "
            f"conversation_id={self.conversation_id}, "
            f"segments={len(self.text_segments)}, host_task_id={self.host_task_id})"
        )


class MessageAggregator:
    """消息语义聚集管理器。

    管理 per-user 的消息缓冲队列，key = f"{user_id}:{conversation_id}"。
    每个条目包含：user_id, conversation_id, text_segments, timer。

    线程安全：所有操作在单线程 asyncio 事件循环中执行，无需额外锁。
    """

    def __init__(
        self,
        timeout: float = 3.0,
        max_segments: int = 10,
        separator: str = "\n",
    ):
        if timeout <= 0:
            raise ValueError("timeout 必须大于 0")
        if max_segments <= 0:
            raise ValueError("max_segments 必须大于 0")

        self._timeout = timeout
        self._max_segments = max_segments
        self._separator = separator
        self._buffers: Dict[str, _AggregationBuffer] = {}

    # ── 属性 ───────────────────────────────────────────────────────

    @property
    def timeout(self) -> float:
        """聚集超时（秒）。"""
        return self._timeout

    @timeout.setter
    def timeout(self, value: float) -> None:
        if value <= 0:
            raise ValueError("timeout 必须大于 0")
        self._timeout = value

    @property
    def max_segments(self) -> int:
        """最大片段数。"""
        return self._max_segments

    @max_segments.setter
    def max_segments(self, value: int) -> None:
        if value <= 0:
            raise ValueError("max_segments 必须大于 0")
        self._max_segments = value

    @property
    def separator(self) -> str:
        """片段连接符。"""
        return self._separator

    @separator.setter
    def separator(self, value: str) -> None:
        self._separator = value

    @property
    def buffer_count(self) -> int:
        """当前活跃缓冲区数量。"""
        return len(self._buffers)

    # ── 核心方法 ───────────────────────────────────────────────────

    def _make_key(self, user_id: str, conversation_id: str) -> str:
        return f"{user_id}:{conversation_id}"

    def _join_segments(self, segments: Sequence[str | None]) -> str:
        """用 separator 连接片段列表，过滤空片段和 None。"""
        non_empty = [s for s in segments if s]
        return self._separator.join(non_empty)

    def _do_flush(self, key: str, buf: _AggregationBuffer) -> str:
        """执行 flush 并清理缓冲区，返回聚合文本。

        同时通过 completed Event 唤醒等待中的 host handler。
        """
        result = self._join_segments(buf.text_segments)
        del self._buffers[key]
        buf.result = result
        buf.completed.set()

        logger.debug(
            f"消息聚集完成: key={key}, "
            f"segments={len(buf.text_segments)}, "
            f"text={result!r}"
        )
        return result

    async def push(
        self, user_id: str, conversation_id: str, text: str,
    ) -> Tuple[Optional[str], bool]:
        """追加消息片段，触发条件满足时返回聚合文本。

        行为逻辑：
          1. 如果该会话已有活跃缓冲区且由其他 handler 托管（host_task_id 非空），
             追加文本但不充当 host，返回 (None, False)
          2. 如果追加后达到 max_segments，立即 flush 并返回聚合文本，返回 (text, False)
          3. 否则，当前 handler 成为 host，启动聚集等待，返回 (None, True)
          4. 调用方在收到 (None, True) 后应调用 wait_for_aggregation() 等待超时

        Args:
            user_id: 用户标识
            conversation_id: 会话标识
            text: 消息文本片段

        Returns:
            (aggregated_text or None, is_host) ——
            aggegated_text 非空时表示立即完成（max_segments）；
            is_host 为 True 时调用方须调用 wait_for_aggregation()。
        """
        key = self._make_key(user_id, conversation_id)
        buf = self._buffers.get(key)
        current_task_id = id(asyncio.current_task())

        if buf is not None:
            buf.text_segments.append(text)

            # 达到最大片段数 → 立即 flush
            if len(buf.text_segments) >= self._max_segments:
                return (self._do_flush(key, buf), False)

            # 已有 host Handler 在等待 → 不充当 host
            if buf.host_task_id is not None:
                return (None, False)

            # 成为 host
            buf.host_task_id = current_task_id
            return (None, True)

        # 无缓冲区 → 创建新缓冲区并成为 host
        new_buf = _AggregationBuffer(user_id, conversation_id)
        new_buf.text_segments.append(text)
        new_buf.host_task_id = current_task_id
        self._buffers[key] = new_buf
        return (None, True)

    async def wait_for_aggregation(
        self, user_id: str, conversation_id: str,
    ) -> Optional[str]:
        """等待消息聚集完成（由 host handler 调用）。

        行为逻辑：
          - 等待 self._timeout 秒，或等待 completed Event 被 set（max_segments 提前触发）
          - 超时后直接 flush 缓冲区并返回聚合文本
          - 如果缓冲区已被其他 handler flush，返回 None

        Args:
            user_id: 用户标识
            conversation_id: 会话标识

        Returns:
            聚合后的完整文本，或 None（缓冲区已被其他 handler 处理）。
        """
        key = self._make_key(user_id, conversation_id)
        buf = self._buffers.get(key)
        if buf is None:
            return None

        # 等待超时或被其他 handler 提前唤醒（max_segments）
        try:
            await asyncio.wait_for(
                buf.completed.wait(), timeout=self._timeout,
            )
        except asyncio.TimeoutError:
            pass

        # 超时后尝试 flush
        buf = self._buffers.pop(key, None)
        if buf is None:
            # 已被其他 handler flush（max_segments 路径）
            return None

        result = self._join_segments(buf.text_segments)
        logger.debug(
            f"消息聚集超时: key={key}, "
            f"segments={len(buf.text_segments)}, "
            f"text={result!r}"
        )
        return result

    async def flush(self, user_id: str, conversation_id: str) -> str:
        """强制完成指定会话的聚集，返回聚合结果。

        无论缓冲区是否有待处理片段，都执行 flush。
        如果不存在缓冲区，返回空字符串。

        Args:
            user_id: 用户标识
            conversation_id: 会话标识

        Returns:
            聚合后的完整文本。如果不存在缓冲区，返回空字符串。
        """
        key = self._make_key(user_id, conversation_id)
        buf = self._buffers.pop(key, None)
        if buf is None:
            return ""

        return self._join_segments(buf.text_segments)

    def cancel(self, user_id: str, conversation_id: str) -> None:
        """取消指定会话的待处理聚集任务。

        删除缓冲区并通知等待中的 host handler。
        用于 handler 回滚时的清理。

        Args:
            user_id: 用户标识
            conversation_id: 会话标识
        """
        key = self._make_key(user_id, conversation_id)
        buf = self._buffers.pop(key, None)
        if buf is None:
            return
        buf.completed.set()
        logger.debug(f"消息聚集已取消: key={key}, segments={len(buf.text_segments)}")
