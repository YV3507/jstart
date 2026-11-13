# adapters/wechat/bot.py
"""
微信桥接适配器 — WeChatBotAdapter

职责：
  将 WeChatBot SDK 包装为 Protocol-First 抽象 BotProtocol，
  使得微信消息像 QQ 消息一样进入主项目的统一处理管线。

核心功能：
  1. **生命周期管理**：SDK 初始化、登录（含凭证持久化）、启动/停止
  2. **BotProtocol 实现**：send_message / get_self_info / send_forward 等
  3. **消息路由**：接收微信消息 → 转换为 base.events.MessageEvent → 注入主管线
  4. **降级处理**：CQ 码替换、text_only 模式、图片→表情标签解析
  5. **心跳保活**：防止微信 iLink 24h 断连

设计原则：
  - SDK 解耦：通过 BotProtocol 接口隔离 WeChatBot SDK，主项目不直接依赖
  - 配置驱动：所有可调参数来自 WeChatConfig，用户通过 .env 或 WebUI 配置
  - 渐进集成：on_message_callback 由 init 代码注入，WeChatBotAdapter 本身不关心管线细节

身份映射（平台前缀命名空间）：
  微信用户 ID 统一为 `wechat:u:<wx_user_id>`，机器人自身为 `wechat:bot`
  （见 base/identity.py）。伪 QQ 号仅保留给 WebUI 展示/兼容旧数据，
  不再参与事件身份、发送寻址、会话键或权限判定。
"""

import asyncio
import contextlib
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING, Any

from cachetools import TTLCache

from base.bot_protocol import BotSelf, ForwardNode
from base.identity import (
    KIND_USER,
    PLATFORM_WECHAT,
    is_namespaced,
    make_user_id,
    split_id,
)
from base.message import MessageId, OutgoingMessage
from utils.infra.logger import logger
from utils.throttle import common_retry_with_5xx
from utils.throttle.sliding_window import SlidingWindowRateLimiter

from . import message as _wechat_message
from .degrade import degrade_reply
from .event import (
    _next_message_id,
    bot_user_id,
    compute_fake_qq,
    wechat_message_to_base_event,
)
from .heartbeat import (
    get_expired_users,
    mark_no_reply,
    snapshot_stats,
    update_last_active,
)
from .message import CQ_NATIVE_PARSERS, onebot_message_to_text

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from base.events import MessageEvent


def _wx_user_id_from_target(target: MessageId) -> str | None:
    """从命名空间 ID 还原微信用户 ID。

    仅接受 `wechat:u:<wx_user_id>` 形式；旧版伪 QQ 号（纯数字）无法反查，
    返回 None，按 BotProtocol 契约由调用方处理为「目标不可达」。
    """
    if not is_namespaced(target):
        return None
    platform, kind, raw = split_id(target)
    if platform == PLATFORM_WECHAT and kind == KIND_USER:
        return raw
    return None


class WeChatBotAdapter:
    """
    微信 BotProtocol 实现。

    使用方式（通常由 init 代码自动完成）：
        adapter = WeChatBotAdapter(cfg)
        adapter.on_message_callback = my_message_handler
        await adapter.start()  # 扫码登录 + 启动长轮询

    BotProtocol 方法（供主项目管线调用）：
        await adapter.send_message(target, message, ...)
        info = await adapter.get_self_info()
    """

    cq_native_parsers = CQ_NATIVE_PARSERS
    """CQ 码解析字典：微信无消息段能力，四类 CQ 码统一降级为文本占位。"""

    def __init__(self, cfg):
        """
        初始化适配器。

        Args:
            cfg: WeChatConfig 实例（来自 base/config_views/system_configs.py）
        """
        self._cfg = cfg
        self._bot = None
        """WeChatBot SDK 实例，在 start() 中惰性创建。"""
        self._logged_in = False
        """登录状态标记。首次启动需扫码，后续启动可凭凭证自动恢复。"""

        # ── 消息管线注入点 ──────────────────────────────────────────
        # init 代码通过设置此回调来连接主项目的消息处理管线。
        # 签名：async on_message(event: MessageEvent, adapter: WeChatBotAdapter) -> None
        self.on_message_callback: Callable[[MessageEvent, "WeChatBotAdapter"], Awaitable[None]] | None = None

        # ── 心跳保活 ────────────────────────────────────────────────
        self._heartbeat_task: asyncio.Task | None = None

        # ── 启动互斥 ────────────────────────────────────────────────
        # 串行化 start()：同一时刻至多一个启动/长轮询生命周期在运行，
        # 防止并发 start() 覆盖 _bot / _heartbeat_task 引用导致旧任务泄漏
        self._start_lock: asyncio.Lock = asyncio.Lock()

        # ── 限流器（滑动窗口，独立于主项目限流） ─────────────────────
        self._rate_limiter = SlidingWindowRateLimiter(cfg.wechat_rate_limit)

        # ── 凭证路径 ─────────────────────────────────────────────────
        self._cred_path: Path = Path("~/.wechatbot/credentials.json").expanduser()

        # ── 二维码 URL 回调 ───────────────────────────────────────
        self._latest_qr_url: str | None = None
        self._qr_url_event: asyncio.Event | None = None
        self._login_error: str | None = None
        self._message_count: int = 0
        self._last_message_time: float | None = None
        self._start_completed: bool = False
        self._callback_success_count: int = 0
        self._callback_error_count: int = 0
        self._callback_last_error: str | None = None
        self._whitelist_blocked: int = 0
        self._ratelimit_blocked: int = 0
        self._dedup_skipped: int = 0

        # ── 入站消息去重 ─────────────────────────────────────────
        # 微信 SDK 在会话过期重登后会重置 get_updates cursor，导致历史消息
        # 被重新投递；而微信消息 ID 是伪造的自增序列，主管线按 message_id
        # 的去重完全失效。此处以 (user_id, create_time_ms, text) 为键做
        # 短窗口去重（同一消息重复投递时三个字段完全一致）。
        self._msg_dedup_cache: TTLCache = TTLCache(maxsize=5000, ttl=300)

        # ── 注入表情包标签解析器 ────────────────────────────────────
        # 让 message.onebot_message_to_text() 在将图片段降级为文本时，
        # 能通过回调查询主项目的 memes.db，输出 "[表情：开心]" 而非 generic "[图片]"
        _wechat_message.try_resolve_meme_label = self._resolve_meme_tag

    # ────────────────────────── 生命周期 ──────────────────────────

    async def start(self) -> None:
        """
        启动微信桥接服务。

        流程：
          1. 延迟导入 WeChatBot SDK（弱依赖，SDK 不可用时微信功能降级）
          2. 注册 on_message 回调（接收微信消息 → MessageEvent → on_message_callback）
          3. 登录（首次扫码，后续自动恢复凭证）
          4. 启动长轮询接收消息
          5. 启动心跳保活后台任务

        注意：
          - 首次启动会在控制台输出二维码，需要手机微信扫码确认
          - 扫码成功后 SDK 自动保存凭证文件（~/.wechatbot/credentials.json），后续启动自动登录
          - WebUI 可通过 /relogin 清除凭证触发重新扫码
          - 此方法不会返回直到 SDK 停止或发生不可恢复错误
        """
        # 互斥启动：串行化 start()（同一时刻至多一个启动/长轮询生命周期在运行）。
        # 若前一个 start() 仍在运行（/reconnect、/relogin 会先 ensure_stopped 停掉
        # SDK，旧任务即将退出），此处等待其退出后再启动，避免 _bot / _heartbeat_task
        # 引用互相覆盖导致旧后台任务永久泄漏。
        async with self._start_lock:
            await self._start_locked()

    async def _start_locked(self) -> None:
        """执行实际启动流程（须已持有 _start_lock）。"""
        from wechatbot import WeChatBot

        self._latest_qr_url = None
        self._qr_url_event = asyncio.Event()
        self._login_error = None

        self._bot = WeChatBot(
            cred_path=str(self._cred_path),
            on_qr_url=lambda url: self._on_qr_url(url),
        )

        @self._bot.on_message
        async def _on_wechat_message(msg):
            """WeChatBot SDK 消息回调 → 注入主项目管线。"""
            await self._handle_incoming_message(msg)

        if not self._logged_in:
            try:
                await self._bot.login()
                self._logged_in = True
                logger.success("微信桥接 已连接")
            except Exception as e:
                 err_msg = str(e)
                 self._login_error = err_msg
                 logger.error(f"微信登录失败: {err_msg}")
                 if self._bot:
                     with contextlib.suppress(Exception):
                         self._bot.stop()
                     self._bot = None
                 if self._qr_url_event and not self._qr_url_event.is_set():
                     self._qr_url_event.set()
                 return

        self._heartbeat_task = asyncio.create_task(self._heartbeat_loop())
        self._start_completed = True
        try:
            await self._bot.start()
        finally:
            # SDK 断开或启动异常时清理心跳任务，避免任务空转泄漏。
            # 正常停走路径由 stop()/ensure_stopped() 负责取消，这里兜底。
            if self._heartbeat_task and not self._heartbeat_task.done():
                self._heartbeat_task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await self._heartbeat_task
                self._heartbeat_task = None

    def _on_qr_url(self, url: str) -> None:
        """SDK on_qr_url 回调：保存二维码 URL 并通知等待者。"""
        self._latest_qr_url = url
        if self._qr_url_event and not self._qr_url_event.is_set():
            self._qr_url_event.set()

    async def stop(self) -> None:
        """停止微信桥接服务。"""
        if self._heartbeat_task and not self._heartbeat_task.done():
            self._heartbeat_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._heartbeat_task
            self._heartbeat_task = None

        if self._bot:
            with contextlib.suppress(Exception):
                self._bot.stop()
            self._bot = None

    @property
    def self_id(self) -> str:
        """返回机器人自身的命名空间 ID（wechat:bot）。"""
        return bot_user_id()

    @property
    def capabilities(self) -> frozenset[str]:
        """微信桥接仅支持纯文本发送。"""
        from base.bot_protocol import CAP_SEND_TEXT

        return frozenset({CAP_SEND_TEXT})

    # ────────────────────────── BotProtocol ──────────────────────────

    async def get_self_info(self) -> BotSelf:
        """
        返回机器人自身信息（BotProtocol 接口）。

        WeChat 桥接没有 QQ 的 get_login_info() 概念，
        直接返回固定的命名空间 ID 和固定昵称。

        Returns:
            BotSelf(user_id="wechat:bot", nickname="微信桥接机器人")
        """
        return BotSelf(
            user_id=bot_user_id(),
            nickname="微信桥接机器人",
        )

    async def send_message(
        self,
        target: str,
        message: OutgoingMessage,
        is_group: bool = False,
        reply_to: MessageId | None = None,
    ) -> MessageId | None:
        """
        发送消息到微信（BotProtocol 接口）。

        因微信仅支持私聊文本，此方法：
        - 忽略 is_group 参数（微信端不支持群发）
        - 忽略 reply_to 参数（WeChatBot SDK 的引用回复需额外处理，暂不支持）
        - 将 OutgoingMessage 降级为纯文本后通过 SDK 发送

        Args:
            target: 目标用户的伪 QQ 号（字符串），会被反查为 wx_user_id
            message: 协议无关的 OutgoingMessage（含文本/图片段等）
            is_group: 忽略（微信仅私聊）
            reply_to: 忽略（暂不支持引用回复）

        Returns:
            伪造的消息 ID（int），或 None（发送失败/用户不存在）
        """
        try:
            wx_user_id = _wx_user_id_from_target(target)
        except (ValueError, TypeError):
            # 非法 target：按 BotProtocol 契约返回 None，不抛异常
            return None
        if not wx_user_id:
            return None

        # 降级门控：按 WECHAT_DEGRADE_MODE 分支。
        #   normal     → 保留 [表情:标签] 标记，非文本段替换为文字描述
        #                （onebot_message_to_text 会查询 memes.db 解析表情标签）
        #   text_only  → 所有非文本段统一替换为 [图片]/[语音]/[表情] 等通用文字标记
        #                （跳过 memes.db 标签解析，mface 也降为 [表情]）
        # 随后 degrade_reply 兜底清理可能残留的 CQ 码，两种模式均执行。
        use_meme_label = self._cfg.wechat_degrade_mode != "text_only"
        # onebot_message_to_text 在解析表情标签时会查询 memes.db（同步 SQLite），
        # 经 asyncio.to_thread 卸载到线程池，避免阻塞事件循环热路径。
        text = await asyncio.to_thread(
            onebot_message_to_text, message, use_meme_label=use_meme_label
        )
        if not text.strip():
            text = "（空消息）"
        text = degrade_reply(text)
        text = text[:2048]

        # 重试发送：由 common_retry_with_5xx 提供指数退避（最多 3 次尝试）。
        # 微信 SDK 的 ApiError 以 http_status 属性携带状态码，5xx 亦被判定为可重试。
        try:
            await self._send_with_retry(wx_user_id, text)
            return _next_message_id()
        except Exception as e:
            logger.error(f"微信消息发送失败（已重试3次）: {e}")
            with contextlib.suppress(Exception):
                await self._bot.send_typing(wx_user_id)  # type: ignore[union-attr]
            return None

    @common_retry_with_5xx
    async def _send_with_retry(self, wx_user_id: str, text: str) -> None:
        """发送微信消息（指数退避重试，最多 3 次，由 common_retry_with_5xx 提供）。"""
        await self._bot.send(wx_user_id, text)  # type: ignore[union-attr]

    async def send_forward(
        self,
        target: str,
        nodes: list[ForwardNode],
        is_group: bool = False,
    ) -> MessageId | None:
        """
        发送合并转发消息（BotProtocol 接口）。

        微信没有合并转发概念，降级为依次发送每个节点的文本内容。

        Args:
            target: 目标用户的伪 QQ 号
            nodes: 转发节点列表（取每个节点的文本内容依次发送）
            is_group: 忽略

        Returns:
            伪造的消息 ID（int），或 None
        """
        sent_any = False
        for node in nodes:
            # 提取节点的实际文本内容（避免发送字数的 bug）
            node_text = "".join(
                seg.data.get("text", "")
                for seg in node.content.segments
                if seg.type == "text"
            ).strip()
            if not node_text:
                continue
            content = OutgoingMessage.text(
                f"{node.name}: {node_text}" if node.name else node_text
            )
            result = await self.send_message(target, content, is_group=False)
            if result is not None:
                sent_any = True
            await asyncio.sleep(0.5)
        # 全部节点均发送失败时返回 None（与"成功返回消息 ID、失败返回 None"
        # 的契约一致），否则上层会把失败当作成功，用户收不到回复也不降级。
        return 0 if sent_any else None

    async def get_message(self, message_id: MessageId) -> None:
        """WeChat SDK 暂不支持按 ID 获取历史消息。"""
        return

    async def get_forward_message(self, message_id: MessageId) -> None:
        """WeChat SDK 暂不支持获取转发消息详情。"""
        return

    async def send_poke(
        self,
        target: str,
        user_id: str,
        is_group: bool = False,
    ) -> bool:
        """微信不支持戳一戳（poke）功能。"""
        return False

    async def call_api(self, action: str, **params: Any) -> Any:
        """
        通用 API 调用（BotProtocol 接口）。

        微信桥接仅支持有限的 API 集合，不支持的动作返回错误响应。
        """
        if action == "get_login_info":
            return {
                "user_id": bot_user_id(),
                "nickname": "微信桥接机器人",
            }
        if action == "get_status":
            return {"online": self._bot is not None, "good": True}
        return {"error": f"不支持的 API: {action}"}

    # ────────────────────────── 消息接收 ──────────────────────────

    @staticmethod
    def _dedup_key(msg) -> str | None:
        """计算微信消息的去重键，无法唯一定位时返回 None（不参与去重）。

        微信 SDK 的 IncomingMessage 没有真实消息 ID，但 raw 中携带
        create_time_ms（毫秒级服务器时间戳）。同一用户在同一毫秒发出的
        同一条消息（含重连后的重复投递）三个字段必然一致，可作为去重键。
        """
        try:
            raw = getattr(msg, "raw", None) or {}
            ts = raw.get("create_time_ms")
            if ts is None:
                return None
            user_id = getattr(msg, "user_id", "")
            text = getattr(msg, "text", "") or ""
            return f"{user_id}:{ts}:{text}"
        except Exception:
            return None

    async def _handle_incoming_message(self, msg) -> None:
        """
        处理 WeChatBot SDK 收到的微信消息。

        流程：
          1. 消息去重（会话过期重登后 SDK 会重置 cursor，导致重复投递）
          2. 白名单检查
          3. 限流检查
          4. 更新活跃时间（心跳用）
          5. 分配/获取伪 QQ 号
          6. 转换为 base.events.MessageEvent
          7. 调用 on_message_callback 注入主管线

        Args:
            msg: WeChatBot SDK IncomingMessage 对象
        """
        wx_user_id = getattr(msg, "user_id", None)
        if not wx_user_id:
            return

        # ── 消息去重 ────────────────────────────────────────────
        dedup_key = self._dedup_key(msg)
        if dedup_key is not None:
            if dedup_key in self._msg_dedup_cache:
                self._dedup_skipped += 1
                logger.debug(f"WeChat | 跳过重复消息: {dedup_key}")
                return
            self._msg_dedup_cache[dedup_key] = True

        self._message_count += 1
        self._last_message_time = __import__("time").time()

        # ── 白名单检查 ────────────────────────────────────────────
        allowed = self._parse_allow_users()
        if allowed is not None and wx_user_id not in allowed:
            self._whitelist_blocked += 1
            return

        # ── 限流等待（不吞消息，阻塞直到有配额） ──────────────────
        await self._wait_rate_limit()

        # ── 更新活跃时间 ──────────────────────────────────────────
        await update_last_active(wx_user_id)

        # ── 转换为协议无关事件 ────────────────────────────────────
        event = wechat_message_to_base_event(msg, wx_user_id)

        # ── 记录接收日志 ──────────────────────────────────────────
        msg_text = (getattr(msg, "text", "") or "")[:60]
        _quoted = f"'{msg_text}'" if msg_text else ""
        logger.success(
            f"WeChat | [private.message]: Message from "
            f"{wx_user_id} "
            f"{_quoted}"
        )

        # ── 注入主管线 ────────────────────────────────────────────
        if self.on_message_callback:
            try:
                await self.on_message_callback(event, self)
                self._callback_success_count += 1
            except Exception as e:
                self._callback_error_count += 1
                self._callback_last_error = str(e)[:200]
                logger.error(f"微信消息处理管线异常: {e}")

    # ────────────────────────── 降级处理 ──────────────────────────

    # ────────────────────────── 限流 ──────────────────────────────

    async def _check_rate_limit(self) -> bool:
        """微信消息频率限制（委托给 SlidingWindowRateLimiter）。"""
        return await self._rate_limiter.acquire()

    async def _wait_rate_limit(self) -> None:
        """微信消息频率限制等待（阻塞直到有配额，不吞消息）。"""
        blocked = await self._rate_limiter.wait_acquire()
        if blocked:
            self._ratelimit_blocked += 1

    # ────────────────────────── 心跳保活 ──────────────────────────

    async def _heartbeat_loop(self) -> None:
        """后台心跳任务：定期检查不活跃用户并发送保活消息。"""
        interval = self._cfg.wechat_heartbeat_interval
        if interval <= 0:
            return
        # 检查周期与过期阈值解耦：阈值是 wechat_heartbeat_interval（默认 22h），
        # 检查周期固定 min(interval, 300s)。若周期 == 阈值（原实现），用户活跃时间
        # 落在检查点之间时，最坏需 2 个周期（如 43h）才发出保活消息，
        # 远超 iLink 约 24h 的断连上限，保活机制形同虚设。
        check_period = max(min(interval, 300.0), 1.0)
        while True:
            await asyncio.sleep(check_period)
            try:
                expired = await self._get_expired_users()
                for wx_user_id, _ in expired:
                    try:
                        if self._bot:
                            await self._bot.send(
                                wx_user_id,
                                self._cfg.wechat_heartbeat_message,
                            )
                    except Exception:
                        pass
                    finally:
                        # 无论发送成败都计入"无回复"（用户均未回复），
                        # 达到阈值后进入被动模式；由 update_last_active 恢复
                        await mark_no_reply(
                            wx_user_id,
                            max_no_reply=self._cfg.wechat_max_no_reply_heartbeats,
                        )
            except Exception:
                pass

    async def _get_expired_users(self) -> list:
        """获取超过心跳间隔未活跃的用户列表。"""
        interval = self._cfg.wechat_heartbeat_interval
        if interval <= 0:
            return []
        return await get_expired_users(
            max_no_reply=self._cfg.wechat_max_no_reply_heartbeats,
            heartbeat_interval=interval,
        )

    # ────────────────────────── 白名单 ────────────────────────────

    def _parse_allow_users(self) -> set | None:
        """
        解析 wechat_allow_users 配置为集合。

        Returns:
            None 表示允许所有用户
            集合对象表示仅允许集合中的微信用户 ID
        """
        raw = self._cfg.wechat_allow_users.strip()
        if not raw:
            return None
        return {u.strip() for u in raw.split(",") if u.strip()}

    # ────────────────────────── 表情标签 ──────────────────────────

    def _resolve_meme_tag(self, file_hash: str) -> str | None:
        """
        从主项目的 memes.db 中查询哈希对应的表情标签。

        这是 wechat-bridge 对主项目的唯一只读访问点。
        数据库不可用或查询失败时静默返回 None，由调用方降级为 "[图片]"。

        Args:
            file_hash: 图片的 SHA-256 哈希（hex 字符串）

        Returns:
            标签名（如 "开心"）或 None
        """
        if self._cfg.wechat_meme_db_path:
            db_path = Path(self._cfg.wechat_meme_db_path)
        else:
            db_path = Path(__file__).parent.parent.parent / "data" / "memes" / "memes.db"
        if not db_path.exists():
            return None
        try:
            conn = sqlite3.connect(str(db_path))
            try:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT t.name FROM memes m "
                    "JOIN meme_tags mt ON m.id = mt.meme_id "
                    "JOIN tags t ON mt.tag_id = t.id "
                    "WHERE m.file_hash = ? "
                    "ORDER BY mt.confidence DESC LIMIT 1",
                    (file_hash,),
                )
                row = cursor.fetchone()
                return row[0] if row else None
            finally:
                conn.close()
        except Exception:
            return None

    # ────────────────────────── WebUI 状态 ────────────────────────

    @property
    def status(self) -> dict:
        """
        返回适配器的完整运行状态快照，供 WebUI 前端展示。

        包含：SDK 连接状态、登录状态、心跳健康度、用户统计数据。
        """
        import time


        heartbeat_interval = self._cfg.wechat_heartbeat_interval
        now = time.time()
        # 线程安全快照（锁内拷贝），避免并发修改导致迭代异常
        snap = snapshot_stats()
        _last_active = snap["last_active"]
        _passive_users = snap["passive_users"]
        active_users = 0
        expired_users = 0

        # 统计活跃/过期用户（避免阻塞；被动用户不计入任何一方）
        for uid, last_time in list(_last_active.items()):
            if uid in _passive_users:
                continue
            if heartbeat_interval <= 0 or now - last_time < heartbeat_interval:
                active_users += 1
            else:
                expired_users += 1

        return {
            "enabled": True,
            "logged_in": self._logged_in,
            "bot_online": self._bot is not None,
            "heartbeat_alive": heartbeat_interval > 0,
            "heartbeat_task_running": self._heartbeat_task is not None and not self._heartbeat_task.done(),
            "heartbeat_interval": heartbeat_interval,
            "user_count": len(_last_active),
            "active_users": active_users,
            "expired_users": expired_users,
            "passive_users": len(_passive_users),
            "bot_fake_qq": self._cfg.wechat_fake_qq_base,
            "self_id": bot_user_id(),
            "degrade_mode": self._cfg.wechat_degrade_mode,
            "rate_limit": self._cfg.wechat_rate_limit,
            "allow_users": self._cfg.wechat_allow_users or None,
            "cred_path": str(self._cred_path),
            "cred_exists": self._cred_path.exists(),
            "login_error": self._login_error,
            "message_count": self._message_count,
            "last_message_time": self._last_message_time,
            "last_message_ago": None if self._last_message_time is None else round(__import__("time").time() - self._last_message_time, 1),
            "start_completed": self._start_completed,
            "callback_registered": self.on_message_callback is not None,
            "callback_success_count": self._callback_success_count,
            "callback_error_count": self._callback_error_count,
            "callback_last_error": self._callback_last_error,
            "whitelist_blocked": self._whitelist_blocked,
            "ratelimit_blocked": self._ratelimit_blocked,
            "dedup_skipped": self._dedup_skipped,
            "known_users": [
                {
                    "wx_user_id": uid,
                    "user_id": make_user_id("wechat", uid),
                    "fake_qq": compute_fake_qq(uid, self._cfg.wechat_fake_qq_base),
                }
                for uid in list(_last_active.keys())
            ] if self._logged_in else [],
        }

    async def ensure_stopped(self) -> None:
        """确保适配器已停止，等待任务完全取消。"""
        if self._heartbeat_task and not self._heartbeat_task.done():
            self._heartbeat_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._heartbeat_task
            self._heartbeat_task = None
        if self._bot:
            with contextlib.suppress(Exception):
                self._bot.stop()
            self._bot = None
        self._logged_in = False
        self._latest_qr_url = None
        if self._qr_url_event:
            self._qr_url_event.clear()
        logger.success("微信桥接 已断开")

    async def clear_credentials(self) -> bool:
        """清除 SDK 登录凭证文件，强制下次 login() 生成二维码。

        Returns:
            True 表示文件存在并已删除，False 表示文件不存在。
        """
        try:
            if self._cred_path.exists():
                self._cred_path.unlink()
                logger.info(f"已清除微信登录凭证: {self._cred_path}")
                return True
            logger.warning(f"凭证文件不存在，尝试删除失败: {self._cred_path}")
            return False
        except Exception as e:
            logger.warning(f"清除凭证文件失败 {self._cred_path}: {e}")
            return False

    async def try_get_qrcode_url(self) -> str | None:
        """
        获取登录二维码内容 URL。

        WeChatBot SDK 在 `on_qr_url` 回调中提供二维码的登录链接
        （如 `https://login.weixin.qq.com/l/{uuid}`），
        前端可用 qrcode.js 等库在浏览器本地渲染 QR 码。

        等待最多 10 秒让 SDK 回调触发，避免 /relogin 后立即调用时的竞态条件。
        若 `logged_in=True` 则立即返回 None（无需扫码）。

        Returns:
            二维码登录 URL（str），或 None（尚未触发扫码流程或无可用 URL）
        """
        if self._logged_in:
            return None
        if self._latest_qr_url is None and self._qr_url_event is not None:
            with contextlib.suppress(asyncio.TimeoutError, asyncio.CancelledError):
                await asyncio.wait_for(self._qr_url_event.wait(), timeout=10.0)
        return self._latest_qr_url
