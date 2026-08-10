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
import time
from typing import TYPE_CHECKING

from utils.infra.logger import logger

if TYPE_CHECKING:
    from collections.abc import Sequence


class _AggregationBuffer:
    """单个用户会话的消息聚集缓冲区。

    Attributes:
        user_id: 用户标识
        conversation_id: 会话标识
        text_segments: 消息片段列表
        host_task_id: 当前正在等待聚集的 handler 的 task id
        completed: 当聚集提前完成时（max_segments），用于唤醒 host handler
        updated: 有新消息 push 时置位，host 据此重新计算剩余等待时间
        last_push_time: 最后一条消息的到达时间（monotonic）
        result: 聚集完成后的聚合文本
    """

    __slots__ = (
        "completed",
        "conversation_id",
        "host_task_id",
        "last_push_time",
        "result",
        "text_segments",
        "updated",
        "user_id",
    )

    def __init__(self, user_id: str, conversation_id: str):
        self.user_id = user_id
        self.conversation_id = conversation_id
        self.text_segments: list[str] = []
        self.host_task_id: int | None = None
        self.completed = asyncio.Event()
        self.updated = asyncio.Event()  # 有新消息 push 时置位，用于重置 host 的等待计时
        self.last_push_time: float = time.monotonic()  # 最后一条消息的到达时间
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
        self._buffers: dict[str, _AggregationBuffer] = {}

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
    ) -> tuple[str | None, bool]:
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
            # 刷新"最后一条消息"时间，并唤醒等待中的 host 重新计时
            buf.last_push_time = time.monotonic()
            if buf.host_task_id is not None:
                buf.updated.set()

            # 达到最大片段数 → 立即 flush
            if len(buf.text_segments) >= self._max_segments:
                return (self._do_flush(key, buf), False)

            # 已有 host Handler 在等待 → 不充当 host
            if buf.host_task_id is not None:
                return (None, False)

            # 成为 host
            buf.host_task_id = current_task_id
            return (None, True)

        # 无缓冲区 → 创建新缓冲区
        new_buf = _AggregationBuffer(user_id, conversation_id)
        new_buf.text_segments.append(text)
        self._buffers[key] = new_buf
        # 达到最大片段数 → 立即 flush（与已有缓冲区路径保持一致，
        # 否则 max_segments=1 时首条消息永远不会立即 flush，只能等超时）
        if len(new_buf.text_segments) >= self._max_segments:
            return (self._do_flush(key, new_buf), False)
        # 未满 → 成为 host
        new_buf.host_task_id = current_task_id
        return (None, True)

    async def wait_for_aggregation(
        self, user_id: str, conversation_id: str,
    ) -> str | None:
        """等待消息聚集完成（由 host handler 调用）。

        行为逻辑：
          - 从"最后一条消息"开始计时，等待 self._timeout 秒；
            窗口期内新消息 push 会刷新 deadline 并唤醒本等待重新计时
          - 或等待 completed Event 被 set（max_segments 提前触发）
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

        # 归属校验：仅当前缓冲的 host handler（任务）可等待并 flush 该缓冲。
        # 过期 host 的 push 缓冲可能已被他人 flush 并重建为新一轮缓冲，
        # 若此时按 key 直接接管，会误抢新一轮缓冲导致其消息静默丢失。
        # （与 cancel() 的归属校验语义一致）
        current_task_id = id(asyncio.current_task())
        if buf.host_task_id is not None and buf.host_task_id != current_task_id:
            logger.debug(
                f"消息聚集等待被忽略: key={key}, 缓冲归其他 host 所有"
                f"(host={buf.host_task_id}, current={current_task_id})"
            )
            return None

        # 从最后一条消息开始计时：每次有新消息 push 都会延长 deadline
        deadline = buf.last_push_time + self._timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            updated_task = asyncio.create_task(buf.updated.wait())
            completed_task = asyncio.create_task(buf.completed.wait())
            try:
                done, _ = await asyncio.wait(
                    {updated_task, completed_task},
                    timeout=remaining,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if completed_task in done:
                    # 已被其他 handler flush（max_segments 路径）
                    break
                # updated 被置位：有新消息，重新基于新 deadline 计时
                buf.updated.clear()
                deadline = buf.last_push_time + self._timeout
            except asyncio.TimeoutError:
                break
            finally:
                updated_task.cancel()
                completed_task.cancel()
                # await 取消完成：避免 Task was destroyed but pending 警告
                #（CancelledError 被 return_exceptions 吞掉）
                await asyncio.gather(updated_task, completed_task, return_exceptions=True)

        # 超时后尝试 flush：仅当缓冲区仍是本 host 等待的那一个对象时才 pop。
        # 等待期间缓冲区可能已被其他路径 flush（max_segments）后由新消息
        # 重建为新一轮缓冲；此时按 key pop 会误删新一轮缓冲，
        # 导致新一轮消息被 join 后丢失、其 host 等到空（无回复）。
        if self._buffers.get(key) is not buf:
            return None
        del self._buffers[key]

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

        result = self._join_segments(buf.text_segments)
        # 与 _do_flush 保持一致：写入结果并通过 completed 事件唤醒等待中的 host handler，
        # 防止 host 在 wait_for_aggregation 中一直等到超时后因缓冲区已被移除而返回 None
        buf.result = result
        buf.completed.set()
        return result

    def cancel(self, user_id: str, conversation_id: str) -> None:
        """取消指定会话的待处理聚集任务。

        删除缓冲区并通知等待中的 host handler。
        用于 handler 回滚时的清理。

        Args:
            user_id: 用户标识
            conversation_id: 会话标识
        """
        key = self._make_key(user_id, conversation_id)
        buf = self._buffers.get(key)
        if buf is None:
            return
        # 归属校验：仅允许缓冲区当前的 host handler（任务）取消自己的缓冲。
        # 防止上一轮 host 的 finally 清理误杀新一轮已建立的聚集缓冲，
        # 导致新一轮消息被 pop 后无 host 处理，消息静默丢失（无回复）。
        current_task_id = id(asyncio.current_task())
        if buf.host_task_id is not None and buf.host_task_id != current_task_id:
            logger.debug(
                f"消息聚集取消被忽略: key={key}, 缓冲归其他 host 所有"
                f"(host={buf.host_task_id}, current={current_task_id})"
            )
            return
        self._buffers.pop(key, None)
        buf.completed.set()
        logger.debug(f"消息聚集已取消: key={key}, segments={len(buf.text_segments)}")
