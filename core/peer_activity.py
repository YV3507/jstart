# core/peer_activity.py
"""
入站来源（peer）活动注册表。

背景
----
引入多协议适配器后，配置里的「QQ 号 / 群号」不再只有纯数字：
- OneBot：``qq:u:<uin>`` / ``qq:g:<guin>``
- 官方 QQ Bot：``qqbot:u:<user_openid>`` / ``qqbot:g:<group_openid>``，
  群内成员身份是成员级 ``qqbot:gu:<group>:<member>`` 形式的 member_openid
- 微信桥接：``wechat:u:<wxid>``

手工输入这些 ID 不现实，WebUI 需要「从最近收到的消息来源里选」。
记忆库会话列表不能作为数据源——未通过白名单/权限的消息根本不会写入记忆，
而「给刚发言的群/用户开白名单」正是选择器最主要的场景。

因此本模块在三个入站入口（OneBot / 官方 QQ Bot / 微信桥接）**权限过滤之前**
记录 pipeline 实际看到的身份，并提供有界、过期、可持久化的注册表。

记录规则
--------
每次入站消息记录：
- 发送者（kind=user）：``event.user_id``（已命名空间化）+ 昵称；
  群内消息额外记录 ``group_id``，用于在 WebUI 标注「群内身份」——
  官方 QQ Bot 的群成员 openid 与私聊 user_openid 不同，不可跨场景混用。
- 群（kind=group，仅群消息）：``event.group_id``。平台事件不提供群名，名称留空。

存储
----
内存 dict + 定期落盘（``PEER_ACTIVITY_PATH``，默认 ``data/peer_activity.json``）。
``data/`` 已被 .gitignore 忽略。写入使用「临时文件 + os.replace」保证原子性。
"""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from base.identity import is_namespaced, raw_id, split_id
from utils.infra.logger import logger

# 记录名称的最大长度（昵称可能很长且含控制字符）
_MAX_NAME_LENGTH = 64
# 别名最大长度
_MAX_ALIAS_LENGTH = 32
# 两次落盘之间的最小间隔（秒），避免每条消息都写磁盘
_PERSIST_INTERVAL_SECONDS = 30.0


def _platform_of(value: str) -> str | None:
    """命名空间 ID → 平台名；非命名空间格式返回 None。"""
    if not is_namespaced(value):
        return None
    return split_id(value)[0]


@dataclass
class PeerRecord:
    """单个来源记录。"""

    id: str
    platform: str = "unknown"
    kind: str = "user"  # user | group
    name: str = ""
    alias: str = ""
    # 群内成员所属群的 ID（仅 kind=user 且来自群消息时非空）
    group_id: str = ""
    first_seen: float = 0.0
    last_seen: float = 0.0
    count: int = 0

    def public(self, *, configured_in: list[str] | None = None) -> dict[str, Any]:
        """转换为 API 输出（驼峰字段供前端直接使用）。"""
        data = asdict(self)
        data["raw_id"] = raw_id(self.id)
        data["configured_in"] = configured_in or []
        return data


class PeerActivityRegistry:
    """有界、带过期与持久化的来源注册表。"""

    def __init__(
        self,
        path: Path | None = None,
        *,
        ttl_days: int = 30,
        max_entries: int = 500,
        enabled: bool = True,
        clock=time.time,
        persist_interval: float = _PERSIST_INTERVAL_SECONDS,
    ) -> None:
        self._path = Path(path) if path is not None else Path("data/peer_activity.json")
        self._ttl_seconds = max(int(ttl_days), 0) * 86400
        self._max_entries = max(int(max_entries), 0)
        self._enabled = enabled
        self._clock = clock
        self._persist_interval = persist_interval
        self._records: dict[str, PeerRecord] = {}
        self._lock = threading.Lock()
        self._last_persist = 0.0
        self._dirty = False
        self.load()

    # ------------------------------------------------------------------
    # 属性
    # ------------------------------------------------------------------
    @property
    def path(self) -> Path:
        return self._path

    @property
    def enabled(self) -> bool:
        return self._enabled

    def __len__(self) -> int:
        with self._lock:
            return len(self._records)

    # ------------------------------------------------------------------
    # 记录
    # ------------------------------------------------------------------
    def record(
        self,
        peer_id: str,
        *,
        kind: str = "user",
        name: str = "",
        group_id: str = "",
        platform: str | None = None,
        ts: float | None = None,
    ) -> bool:
        """记录一次活跃。返回是否新插入（用于 import 统计）。"""
        if not self._enabled or not peer_id:
            return False
        now = self._clock() if ts is None else float(ts)
        with self._lock:
            inserted = peer_id not in self._records
            rec = self._records.get(peer_id)
            if rec is None:
                rec = PeerRecord(
                    id=str(peer_id),
                    platform=platform or _platform_of(str(peer_id)) or "unknown",
                    kind=kind,
                    name="",
                    group_id=str(group_id or ""),
                    first_seen=now,
                    last_seen=now,
                    count=1,
                )
                self._records[str(peer_id)] = rec
            else:
                rec.last_seen = max(rec.last_seen, now)
                rec.count += 1
                if name:
                    rec.name = _truncate(name, _MAX_NAME_LENGTH)
                if group_id:
                    rec.group_id = str(group_id)
            if name:
                rec.name = _truncate(name, _MAX_NAME_LENGTH)
            self._prune_locked(now)
            self._dirty = True
        self.maybe_persist()
        return inserted

    def record_event(self, event: Any) -> None:
        """从协议无关的 MessageEvent 记录来源（异常不得影响消息处理）。"""
        try:
            user_id = getattr(event, "user_id", None)
            group_id = getattr(event, "group_id", None)
            is_group = bool(getattr(event, "is_group", False))
            user_name = getattr(event, "user_name", "") or ""
            if user_id:
                self.record(
                    str(user_id),
                    kind="user",
                    name=str(user_name),
                    group_id=str(group_id) if group_id else "",
                )
            if is_group and group_id:
                self.record(str(group_id), kind="group")
        except Exception as exc:
            logger.debug(f"记录消息来源失败: {type(exc).__name__}: {exc}")

    def import_from_conversations(self, conversation_ids) -> int:
        """从记忆库会话 ID 导入来源（``group_<gid>`` / ``private_<uid>``）。

        用于历史数据兜底：只补「记忆里出现过」的会话，名称未知、计数为 0。
        返回新增条数。
        """
        added = 0
        now = self._clock()
        with self._lock:
            for raw in conversation_ids or ():
                if not isinstance(raw, str):
                    continue
                if raw.startswith("group_"):
                    peer_id, kind = raw[len("group_"):], "group"
                elif raw.startswith("private_"):
                    peer_id, kind = raw[len("private_"):], "user"
                else:
                    continue
                if not peer_id or peer_id in self._records:
                    continue
                self._records[peer_id] = PeerRecord(
                    id=peer_id,
                    platform=_platform_of(peer_id) or "unknown",
                    kind=kind,
                    name="",
                    first_seen=now,
                    last_seen=now,
                    count=0,
                )
                added += 1
            if added:
                self._prune_locked(now)
                self._dirty = True
        if added:
            self.maybe_persist(force=True)
        return added

    # ------------------------------------------------------------------
    # 查询
    # ------------------------------------------------------------------
    def entries(
        self,
        *,
        platform: str | None = None,
        kind: str | None = None,
        query: str | None = None,
        limit: int = 200,
    ) -> list[PeerRecord]:
        """按最近活跃倒序返回过滤后的记录。"""
        with self._lock:
            self._prune_locked(self._clock())
            items = list(self._records.values())
        items.sort(key=lambda r: (r.last_seen, r.count), reverse=True)
        needle = (query or "").strip().lower()
        filtered = []
        for rec in items:
            if platform and rec.platform != platform:
                continue
            if kind and rec.kind != kind:
                continue
            if needle and needle not in rec.id.lower() and needle not in rec.name.lower():
                continue
            filtered.append(rec)
            if len(filtered) >= max(int(limit), 1):
                break
        return filtered

    def find(self, peer_id: str) -> PeerRecord | None:
        with self._lock:
            return self._records.get(str(peer_id))

    # ------------------------------------------------------------------
    # 修改
    # ------------------------------------------------------------------
    def set_alias(self, peer_id: str, alias: str) -> bool:
        with self._lock:
            rec = self._records.get(str(peer_id))
            if rec is None:
                return False
            rec.alias = _truncate(alias or "", _MAX_ALIAS_LENGTH)
            self._dirty = True
        self.maybe_persist(force=True)
        return True

    def remove(self, peer_id: str) -> bool:
        with self._lock:
            removed = self._records.pop(str(peer_id), None) is not None
            if removed:
                self._dirty = True
        if removed:
            self.maybe_persist(force=True)
        return removed

    def clear(self) -> int:
        with self._lock:
            count = len(self._records)
            self._records.clear()
            self._dirty = True
        self.maybe_persist(force=True)
        return count

    def stats(self) -> dict[str, Any]:
        with self._lock:
            total = len(self._records)
            users = sum(1 for r in self._records.values() if r.kind == "user")
            groups = total - users
            platforms: dict[str, int] = {}
            for rec in self._records.values():
                platforms[rec.platform] = platforms.get(rec.platform, 0) + 1
        return {
            "total": total,
            "users": users,
            "groups": groups,
            "platforms": platforms,
            "ttl_days": self._ttl_seconds // 86400,
            "max_entries": self._max_entries,
            "enabled": self._enabled,
            "path": str(self._path),
        }

    # ------------------------------------------------------------------
    # 持久化
    # ------------------------------------------------------------------
    def load(self) -> None:
        path = self._path
        if not path.exists():
            return
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            raw_records = payload.get("records", []) if isinstance(payload, dict) else []
            records: dict[str, PeerRecord] = {}
            for raw in raw_records:
                if not isinstance(raw, dict) or not raw.get("id"):
                    continue
                rec = PeerRecord(
                    id=str(raw["id"]),
                    platform=str(raw.get("platform") or _platform_of(str(raw["id"])) or "unknown"),
                    kind=str(raw.get("kind") or "user"),
                    name=str(raw.get("name") or ""),
                    alias=str(raw.get("alias") or ""),
                    group_id=str(raw.get("group_id") or ""),
                    first_seen=float(raw.get("first_seen") or 0.0),
                    last_seen=float(raw.get("last_seen") or 0.0),
                    count=int(raw.get("count") or 0),
                )
                records[rec.id] = rec
            with self._lock:
                self._records = records
                self._prune_locked(self._clock())
        except Exception as exc:
            logger.warning(f"加载消息来源记录失败，已忽略: {type(exc).__name__}: {exc}")

    def maybe_persist(self, *, force: bool = False) -> None:
        """按最小间隔节流落盘；force=True 时立即写入。"""
        if not self._enabled:
            return
        now = self._clock()
        if not force and now - self._last_persist < self._persist_interval:
            return
        self.save(force=force)

    def save(self, *, force: bool = False) -> None:
        if not self._enabled:
            return
        with self._lock:
            if not self._dirty and not force:
                return
            payload = {
                "version": 1,
                "updated_at": self._clock(),
                "records": [asdict(rec) for rec in self._records.values()],
            }
            self._dirty = False
        path = self._path
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            os.replace(tmp, path)
            self._last_persist = self._clock()
        except Exception as exc:
            logger.warning(f"保存消息来源记录失败: {type(exc).__name__}: {exc}")

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------
    def _prune_locked(self, now: float) -> None:
        if self._ttl_seconds > 0:
            deadline = now - self._ttl_seconds
            expired = [pid for pid, rec in self._records.items() if rec.last_seen < deadline]
            for pid in expired:
                self._records.pop(pid, None)
            if expired:
                self._dirty = True
        if self._max_entries > 0 and len(self._records) > self._max_entries:
            ordered = sorted(
                self._records.values(), key=lambda r: (r.last_seen, r.count)
            )
            overflow = len(self._records) - self._max_entries
            for rec in ordered[:overflow]:
                self._records.pop(rec.id, None)
            if overflow > 0:
                self._dirty = True


def _truncate(text: str, limit: int) -> str:
    cleaned = " ".join(str(text).split())
    return cleaned[:limit]


_registry: PeerActivityRegistry | None = None
_registry_lock = threading.Lock()


def _read_config() -> dict[str, Any]:
    """从配置视图读取参数；配置加载失败时回退默认值（记录功能不应阻断启动）。"""
    try:
        from base.config_view_base import get_config_view
        from core.config_view import PeerActivityConfig

        cfg = get_config_view(PeerActivityConfig)
    except Exception:
        return {}
    if cfg is None:
        return {}
    return {
        "enabled": bool(getattr(cfg, "peer_activity_enabled", True)),
        "ttl_days": int(getattr(cfg, "peer_activity_ttl_days", 30) or 0),
        "max_entries": int(getattr(cfg, "peer_activity_max_entries", 500) or 0),
        "path": str(getattr(cfg, "peer_activity_path", "data/peer_activity.json") or ""),
    }


def get_peer_activity() -> PeerActivityRegistry:
    """获取全局单例（按当前配置初始化）。"""
    global _registry
    if _registry is not None:
        return _registry
    with _registry_lock:
        if _registry is None:
            options = _read_config()
            path = Path(options.get("path") or "data/peer_activity.json")
            _registry = PeerActivityRegistry(
                path,
                enabled=options.get("enabled", True),
                ttl_days=options.get("ttl_days", 30),
                max_entries=options.get("max_entries", 500),
            )
        return _registry


def reset_peer_activity() -> None:
    """重置单例（热重载/测试用）。"""
    global _registry
    with _registry_lock:
        _registry = None


def record_inbound_peer(event: Any) -> None:
    """入站消息入口调用：记录来源（永不影响消息处理）。"""
    try:
        get_peer_activity().record_event(event)
    except Exception as exc:
        logger.debug(f"记录消息来源失败: {type(exc).__name__}: {exc}")
