# core/agent_session.py
"""会话级 AgentSession（P1）：同会话串行、inbox 暂存、空闲回收与明文快照。

设计（docs/TODO.md 1.2）：
  - 每个会话一个 inbox（有界队列）+ 一把会话锁，保证同会话严格串行；
  - 处理批次（debounce 聚合的入口）由调用方提供 processor；
  - 快照为明文 JSON（``data/agent_sessions/``），每轮边界写入，按 idle 过期；
  - 重启后未消费事件可重放（准入仍由调用方逐条重过）。

本模块不依赖 pipeline/adapters，便于单测；真实接入由 runner/bridge 完成。
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import time
from collections import deque
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from utils.infra.logger import logger

MAX_PENDING_EVENTS = 50
DEFAULT_IDLE_SECONDS = 1800.0
DEFAULT_MAX_ROUNDS = 8

Processor = Callable[[list["InboundEvent"]], Awaitable[None]]


@dataclass
class InboundEvent:
    """会话层看到的一条入站消息（平台无关，已通过准入层）。"""

    conversation_id: str
    platform: str = ""
    kind: str = "user"  # user | group
    text: str = ""
    message_id: str | int = 0
    sender_id: str = ""
    ts: float = field(default_factory=time.time)
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def dedup_key(self) -> str:
        return f"{self.platform}:{self.message_id}" if self.message_id else ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "InboundEvent":
        known = {
            "conversation_id",
            "platform",
            "kind",
            "text",
            "message_id",
            "sender_id",
            "ts",
            "extra",
        }
        payload = {k: v for k, v in data.items() if k in known}
        payload.setdefault("conversation_id", "")
        return cls(**payload)


@dataclass
class SessionSnapshot:
    conversation_id: str
    updated_at: float
    last_active: float
    rounds: int = 0
    pending: list[dict[str, Any]] = field(default_factory=list)
    token_day: str = ""
    token_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SessionSnapshot":
        return cls(
            conversation_id=str(data.get("conversation_id", "")),
            updated_at=float(data.get("updated_at", 0.0) or 0.0),
            last_active=float(data.get("last_active", 0.0) or 0.0),
            rounds=int(data.get("rounds", 0) or 0),
            pending=list(data.get("pending", []) or []),
            token_day=str(data.get("token_day", "") or ""),
            token_count=int(data.get("token_count", 0) or 0),
        )


class AgentSessionStore:
    """明文快照存储：``<root>/<sha256(conversation_id)[:16]>.json``。"""

    def __init__(self, root: str | Path = "data/agent_sessions") -> None:
        self.root = Path(root)

    def path_for(self, conversation_id: str) -> Path:
        digest = hashlib.sha256(conversation_id.encode("utf-8")).hexdigest()[:16]
        return self.root / f"{digest}.json"

    def save(self, snapshot: SessionSnapshot) -> Path | None:
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            path = self.path_for(snapshot.conversation_id)
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps(snapshot.to_dict(), ensure_ascii=False),
                encoding="utf-8",
            )
            os.replace(tmp, path)
            return path
        except OSError as exc:
            logger.warning(f"会话快照写入失败（{snapshot.conversation_id}）：{exc}")
            return None

    def load(self, conversation_id: str) -> SessionSnapshot | None:
        path = self.path_for(conversation_id)
        try:
            return SessionSnapshot.from_dict(
                json.loads(path.read_text(encoding="utf-8"))
            )
        except (OSError, ValueError):
            return None

    def load_all(self) -> list[SessionSnapshot]:
        try:
            files = sorted(self.root.glob("*.json"))
        except OSError:
            return []
        snapshots: list[SessionSnapshot] = []
        for path in files:
            try:
                snapshots.append(SessionSnapshot.from_dict(json.loads(path.read_text(encoding="utf-8"))))
            except (OSError, ValueError):
                continue
        return snapshots

    def delete(self, conversation_id: str) -> None:
        with contextlib.suppress(OSError):
            self.path_for(conversation_id).unlink(missing_ok=True)


class AgentSession:
    """单个会话的 inbox + 串行执行器。"""

    def __init__(
        self,
        conversation_id: str,
        *,
        processor: Processor | None = None,
        store: AgentSessionStore | None = None,
        max_pending: int = MAX_PENDING_EVENTS,
        now: Callable[[], float] = time.time,
    ) -> None:
        self.conversation_id = conversation_id
        self.processor = processor
        self.store = store
        self.max_pending = max(1, int(max_pending))
        self.rounds = 0
        self.last_active = 0.0
        self._inbox: deque[InboundEvent] = deque()
        self._lock = asyncio.Lock()
        self._now = now
        # 重启恢复提示（一次性，由 agent 注入首轮上下文后清空）
        self.resume_notice: str | None = None
        # 最近一次入站时间（debounce 聚合窗口依据）
        self.last_submit_at: float = 0.0
        # 当日 token 用量（成本预算，按自然日重置）
        self.token_day: str = ""
        self.token_count: int = 0
        # P2 去重：最近入站事件键（msg_id 维度，环形保留）
        self._dedup_max: int = max(50, self.max_pending * 4)
        self._recent_keys: deque[str] = deque()

    # ── inbox ────────────────────────────────────────────────
    def submit(self, event: InboundEvent) -> bool:
        # P2 去重：同一消息（platform:message_id）重复投递只保留首个。
        key = event.dedup_key
        if key and key in self._recent_keys:
            logger.debug(f"重复入站事件已忽略: {key}（{self.conversation_id}）")
            return False
        if key:
            self._recent_keys.append(key)
            while len(self._recent_keys) > self._dedup_max:
                self._recent_keys.popleft()
        self.last_submit_at = self._now()
        self._inbox.append(event)
        dropped = 0
        while len(self._inbox) > self.max_pending:
            self._inbox.popleft()
            dropped += 1
        if dropped:
            logger.warning(f"会话 inbox 溢出，丢弃最旧 {dropped} 条（{self.conversation_id}）")
        return True

    def pending_count(self) -> int:
        return len(self._inbox)

    def drain_pending(self) -> list[InboundEvent]:
        batch = list(self._inbox)
        self._inbox.clear()
        return batch

    def consume_resume_notice(self) -> str | None:
        """取出并清空重启提示（一次性），供 agent 注入首轮上下文。"""
        notice = self.resume_notice
        self.resume_notice = None
        return notice

    def debounce_remaining(self, debounce_ms: int, *, now: float | None = None) -> float:
        """返回还需要等待多少秒才满足聚合窗口（无入站记录时返回 0）。"""
        window = max(0.0, float(debounce_ms) / 1000.0)
        if window <= 0 or not self.last_submit_at:
            return 0.0
        current = self._now() if now is None else now
        return max(0.0, window - (current - self.last_submit_at))

    # ── 串行执行 ─────────────────────────────────────────────
    def make_processor(self, processor: Processor) -> Processor:
        self.processor = processor
        return processor

    async def run_once(self) -> bool:
        """取当前 inbox 执行一轮；空闲返回 False。"""
        async with self._lock:
            batch = self.drain_pending()
            if not batch:
                return False
            if self.processor is None:
                logger.warning(f"会话 {self.conversation_id} 无 processor，丢弃 {len(batch)} 条事件")
                return False
            await self.processor(batch)
            self.rounds += 1
            self.last_active = self._now()
            self.save_snapshot()
            return True

    def snapshot(self) -> SessionSnapshot:
        return SessionSnapshot(
            conversation_id=self.conversation_id,
            updated_at=self._now(),
            last_active=self.last_active,
            rounds=self.rounds,
            pending=[event.to_dict() for event in self._inbox],
            token_day=self.token_day,
            token_count=self.token_count,
        )

    def save_snapshot(self) -> None:
        if self.store is not None:
            self.store.save(self.snapshot())

    def is_idle(self, *, idle_seconds: float, now: float | None = None) -> bool:
        current = self._now() if now is None else now
        if self.pending_count():
            return False
        if not self.last_active:
            return False
        return current - self.last_active >= idle_seconds

    def lock(self) -> asyncio.Lock:
        """返回会话锁；runner 可用它在 P1 过渡期实现同会话串行。"""
        return self._lock

    # ── 成本预算（token/日）─────────────────────────────────────
    def tokens_today(self, *, now: float | None = None) -> int:
        """返回当日已用 token；跨日视为 0（下一次 add_tokens 会重置）。"""
        current = self._now() if now is None else now
        day = time.strftime("%Y-%m-%d", time.localtime(current))
        return self.token_count if self.token_day == day else 0

    def add_tokens(self, count: int, *, now: float | None = None) -> None:
        """累加 token 用量；跨自然日自动清零后重新计数。"""
        current = self._now() if now is None else now
        day = time.strftime("%Y-%m-%d", time.localtime(current))
        if self.token_day != day:
            self.token_day = day
            self.token_count = 0
        self.token_count += max(0, int(count or 0))


# ── 当前会话（ContextVar）────────────────────────────────────
# runner 在 agent 执行期间绑定当前会话；AgentService 在 LLM 调用边界
# drain inbox，使「思考期间」到达的新消息在同一轮可见。
_CURRENT_SESSION: ContextVar[Any] = ContextVar("jstart_current_agent_session", default=None)


def set_current_session(session: AgentSession | None) -> Any:
    """绑定当前上下文所属会话（返回 token 供 reset）。"""
    return _CURRENT_SESSION.set(session)


def reset_current_session(token: Any) -> None:
    _CURRENT_SESSION.reset(token)


def get_current_session() -> AgentSession | None:
    return _CURRENT_SESSION.get()


class AgentSessionManager:
    """会话注册表：按 conversation_id 复用 AgentSession，并提供同会话互斥锁。"""

    def __init__(
        self,
        *,
        store: AgentSessionStore | None = None,
        idle_seconds: float = DEFAULT_IDLE_SECONDS,
        max_pending: int = MAX_PENDING_EVENTS,
        max_concurrent: int = 4,
        max_snapshot_age_seconds: float = 86400.0,
    ) -> None:
        self.store = store
        self.idle_seconds = float(idle_seconds)
        self.max_pending = int(max_pending)
        self.max_concurrent = max(1, int(max_concurrent))
        # 快照属「文件化短期记忆」：超过该时长未更新的快照在回收周期里清理
        self.max_snapshot_age_seconds = float(max_snapshot_age_seconds)
        self._sessions: dict[str, AgentSession] = {}
        self._started = False
        self._reaper_task: asyncio.Task[None] | None = None
        self._semaphore: asyncio.Semaphore | None = None

    @property
    def semaphore(self) -> asyncio.Semaphore:
        """跨会话并发上限（延迟创建，需在有事件循环时访问）。"""
        if self._semaphore is None:
            self._semaphore = asyncio.Semaphore(self.max_concurrent)
        return self._semaphore

    def get(self, conversation_id: str) -> AgentSession | None:
        return self._sessions.get(conversation_id)

    def get_or_create(
        self,
        conversation_id: str,
        *,
        processor: Processor | None = None,
    ) -> AgentSession:
        session = self._sessions.get(conversation_id)
        if session is None:
            session = AgentSession(
                conversation_id,
                processor=processor,
                store=self.store,
                max_pending=self.max_pending,
            )
            self._sessions[conversation_id] = session
        elif processor is not None:
            session.make_processor(processor)
        return session

    def lock(self, conversation_id: str) -> asyncio.Lock:
        """同会话串行锁（P1 过渡期由 runner 使用）。"""
        return self.get_or_create(conversation_id).lock()

    def ensure_started(self) -> None:
        """幂等启动：恢复重启前待处理事件，并启动空闲会话回收任务。"""
        if self._started:
            return
        self._started = True
        restored = self.resume_pending()
        if restored:
            logger.info(
                f"AgentSession: 恢复 {len(restored)} 个会话的重启前未处理消息"
            )
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:  # 无事件循环（如单测同步环境）时仅恢复，不启动任务
            return
        self._reaper_task = loop.create_task(self._reap_loop())

    async def _reap_loop(self, interval: float = 300.0) -> None:
        """周期回收空闲会话（保存快照后移出注册表）。"""
        while True:
            try:
                await asyncio.sleep(interval)
                reaped = self.reap_idle()
                if reaped:
                    logger.info(f"AgentSession: 回收空闲会话 {len(reaped)} 个")
                pruned = self.prune_snapshots()
                if pruned:
                    logger.info(f"AgentSession: 清理过期快照 {len(pruned)} 个")
            except asyncio.CancelledError:
                raise
            except Exception as e:  # 回收任务自身异常不应中断
                logger.warning(f"AgentSession 空闲回收异常: {e}")

    def prune_snapshots(
        self, *, max_age_seconds: float | None = None, now: float | None = None
    ) -> list[str]:
        """删除超过保留期的会话快照文件（默认 1 天），返回被清理的会话 ID。"""
        if self.store is None:
            return []
        max_age = (
            self.max_snapshot_age_seconds
            if max_age_seconds is None
            else float(max_age_seconds)
        )
        if max_age <= 0:
            return []
        current = time.time() if now is None else now
        pruned: list[str] = []
        for snapshot in self.store.load_all():
            last = snapshot.updated_at or snapshot.last_active or 0.0
            if last and current - last > max_age:
                self.store.delete(snapshot.conversation_id)
                pruned.append(snapshot.conversation_id)
        return pruned

    def stop_reaper(self) -> None:
        if self._reaper_task is not None:
            self._reaper_task.cancel()
            self._reaper_task = None

    def active_count(self) -> int:
        return len(self._sessions)

    def reap_idle(self) -> list[str]:
        reaped = [cid for cid, s in self._sessions.items() if s.is_idle(idle_seconds=self.idle_seconds)]
        for cid in reaped:
            session = self._sessions.pop(cid, None)
            if session is not None:
                session.save_snapshot()
        return reaped

    def resume_pending(self) -> dict[str, list[InboundEvent]]:
        """重启恢复：从快照重建 inbox（调用方负责逐条重过准入）。"""
        restored: dict[str, list[InboundEvent]] = {}
        if self.store is None:
            return restored
        for snapshot in self.store.load_all():
            events = [InboundEvent.from_dict(item) for item in snapshot.pending]
            if not events:
                continue
            session = self.get_or_create(snapshot.conversation_id)
            session.rounds = snapshot.rounds
            session.last_active = snapshot.last_active
            session.token_day = snapshot.token_day
            session.token_count = snapshot.token_count
            for event in events:
                session.submit(event)
            now = time.time()
            last = snapshot.last_active or snapshot.updated_at or now
            session.resume_notice = (
                f"（系统提示：服务已于 {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(last))} "
                f"前后重启，当前时间为 {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(now))}；"
                "以下为重启前未处理的消息，请结合当前时间判断是否仍需要回应）"
            )
            restored[snapshot.conversation_id] = events
        return restored

    def close(self, conversation_id: str) -> None:
        session = self._sessions.pop(conversation_id, None)
        if session is not None:
            session.save_snapshot()

    def close_all(self) -> None:
        for session in self._sessions.values():
            session.save_snapshot()
        self._sessions.clear()


_manager: AgentSessionManager | None = None


def get_session_manager() -> AgentSessionManager:
    """进程级单例会话管理器（延迟初始化，配置由调用方注入 store/idle）。"""
    global _manager
    if _manager is None:
        try:
            from core.config_view import HandlerConfig

            cfg = HandlerConfig.from_global()
        except Exception:  # 配置不可用时用默认值，保证入站路径不崩
            cfg = None
        idle = float(getattr(cfg, "agent_session_idle_seconds", DEFAULT_IDLE_SECONDS) or DEFAULT_IDLE_SECONDS)
        max_pending = int(getattr(cfg, "agent_session_queue_max", MAX_PENDING_EVENTS) or MAX_PENDING_EVENTS)
        store = AgentSessionStore(getattr(cfg, "agent_session_dir", "data/agent_sessions") or "data/agent_sessions")
        max_concurrent = int(
            getattr(cfg, "agent_session_max_concurrent", 4) or 4
        )
        max_age = float(
            getattr(cfg, "agent_session_max_age_seconds", 86400) or 86400
        )
        _manager = AgentSessionManager(
            store=store,
            idle_seconds=idle,
            max_pending=max_pending,
            max_concurrent=max_concurrent,
            max_snapshot_age_seconds=max_age,
        )
    return _manager


def reset_session_manager() -> None:
    """重置单例（测试用）。"""
    global _manager
    _manager = None
