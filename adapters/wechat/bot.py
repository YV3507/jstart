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

身份映射（方案 A — 伪 QQ）：
  WeChatBotAdapter 内部处理 fake_qq ←→ wx_user_id 的双向转换。
  外部（主管线）看到的 user_id 始终是伪 QQ 号——这是有意的设计权衡，
  详见 adapters/wechat/event.py 中的详尽注释。
"""

import asyncio
import re
import sqlite3
from pathlib import Path
from typing import Optional, Callable, Awaitable, List, Any

from base.bot_protocol import BotProtocol, BotSelf, ForwardNode
from base.events import MessageEvent
from base.message import OutgoingMessage, MessageId

from utils.infra.logger import logger

from .message import onebot_message_to_text
from . import message as _wechat_message
from .event import (
    wechat_message_to_base_event,
    get_or_create_fake_qq,
    get_wx_user_id,
    set_bot_fake_qq,
    _user_to_fake_qq,
)
from .heartbeat import (
    update_last_active,
    get_expired_users,
    mark_no_reply,
    is_passive,
)


# CQ 码正则（用于 text_only 降级模式）
_CQ_IMAGE_PATTERN = re.compile(r'\[CQ:image,[^\]]*\]')
_CQ_RECORD_PATTERN = re.compile(r'\[CQ:record,[^\]]*\]')
_CQ_VIDEO_PATTERN = re.compile(r'\[CQ:video,[^\]]*\]')
_CQ_FACE_PATTERN = re.compile(r'\[CQ:face,[^\]]*\]')
_ALL_CQ_PATTERNS = [
    (_CQ_IMAGE_PATTERN, "[图片]"),
    (_CQ_RECORD_PATTERN, "[语音]"),
    (_CQ_VIDEO_PATTERN, "[视频]"),
    (_CQ_FACE_PATTERN, "[表情]"),
]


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
        self.on_message_callback: Optional[
            Callable[[MessageEvent, "WeChatBotAdapter"], Awaitable[None]]
        ] = None

        # ── 心跳保活 ────────────────────────────────────────────────
        self._heartbeat_task: Optional[asyncio.Task] = None

        # ── 限流器 ───────────────────────────────────────────────────
        self._rate_window = []
        self._rate_lock = asyncio.Lock()

        # ── 凭证路径 ─────────────────────────────────────────────────
        self._cred_path: Path = Path("~/.wechatbot/credentials.json").expanduser()

        # ── 二维码 URL 回调 ───────────────────────────────────────
        self._latest_qr_url: Optional[str] = None
        self._qr_url_event: Optional[asyncio.Event] = None
        self._login_error: Optional[str] = None
        self._message_count: int = 0
        self._last_message_time: Optional[float] = None
        self._start_completed: bool = False
        self._callback_success_count: int = 0
        self._callback_error_count: int = 0
        self._callback_last_error: Optional[str] = None
        self._whitelist_blocked: int = 0
        self._ratelimit_blocked: int = 0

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
        from wechatbot import WeChatBot

        self._latest_qr_url = None
        self._qr_url_event = asyncio.Event()
        self._login_error = None

        self._bot = WeChatBot(
            cred_path=str(self._cred_path),
            on_qr_url=lambda url: self._on_qr_url(url),
        )
        set_bot_fake_qq(self._cfg.wechat_fake_qq_base)

        @self._bot.on_message
        async def _on_wechat_message(msg):
            """WeChatBot SDK 消息回调 → 注入主项目管线。"""
            await self._handle_incoming_message(msg)

        if not self._logged_in:
            try:
                await self._bot.login()
                self._logged_in = True
                logger.success(f"微信桥接 已连接 (伪QQ号段: {self._cfg.wechat_fake_qq_base})")
            except Exception as e:
                 err_msg = str(e)
                 self._login_error = err_msg
                 logger.error(f"微信登录失败: {err_msg}")
                 if self._bot:
                     try:
                         self._bot.stop()
                     except Exception:
                         pass
                     self._bot = None
                 if self._qr_url_event and not self._qr_url_event.is_set():
                     self._qr_url_event.set()
                 return

        self._heartbeat_task = asyncio.create_task(self._heartbeat_loop())
        self._start_completed = True
        await self._bot.start()

    def _on_qr_url(self, url: str) -> None:
        """SDK on_qr_url 回调：保存二维码 URL 并通知等待者。"""
        self._latest_qr_url = url
        if self._qr_url_event and not self._qr_url_event.is_set():
            self._qr_url_event.set()

    async def stop(self) -> None:
        """停止微信桥接服务。"""
        if self._heartbeat_task and not self._heartbeat_task.done():
            self._heartbeat_task.cancel()
            try:
                await self._heartbeat_task
            except (asyncio.CancelledError, Exception):
                pass
            self._heartbeat_task = None

        if self._bot:
            try:
                self._bot.stop()
            except Exception:
                pass
            self._bot = None

    @property
    def self_id(self) -> str:
        """返回机器人自身的伪 QQ 号（字符串形式）。"""
        return str(self._cfg.wechat_fake_qq_base)

    # ────────────────────────── BotProtocol ──────────────────────────

    async def get_self_info(self) -> BotSelf:
        """
        返回机器人自身信息（BotProtocol 接口）。

        WeChat 桥接没有 QQ 的 get_login_info() 概念，
        直接返回配置中指定的伪 QQ 号和固定昵称。

        Returns:
            BotSelf(user_id=fake_qq_base, nickname="微信桥接机器人")
        """
        return BotSelf(
            user_id=str(self._cfg.wechat_fake_qq_base),
            nickname="微信桥接机器人",
        )

    async def send_message(
        self,
        target: str,
        message: OutgoingMessage,
        is_group: bool = False,
        reply_to: Optional[MessageId] = None,
    ) -> Optional[MessageId]:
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
        wx_user_id = get_wx_user_id(int(target))
        if not wx_user_id:
            return None

        text = onebot_message_to_text(message)
        if not text.strip():
            text = "（空消息）"
        text = self._degrade_reply(text)
        text = text[:2048]

        try:
            await self._bot.send(wx_user_id, text)  # type: ignore[union-attr]
            return hash(text) & 0x7FFFFFFF
        except Exception:
            try:
                await self._bot.send_typing(wx_user_id)  # type: ignore[union-attr]
            except Exception:
                pass
            return None

    async def send_forward(
        self,
        target: str,
        nodes: List[ForwardNode],
        is_group: bool = False,
    ) -> Optional[MessageId]:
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
        for node in nodes:
            content = OutgoingMessage.text(
                f"{node.name}: {node.content.total_text_length()}"
            )
            await self.send_message(target, content, is_group=False)
            await asyncio.sleep(0.5)
        return 0

    async def get_message(self, message_id: MessageId) -> None:
        """WeChat SDK 暂不支持按 ID 获取历史消息。"""
        return None

    async def get_forward_message(self, message_id: MessageId) -> None:
        """WeChat SDK 暂不支持获取转发消息详情。"""
        return None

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
                "user_id": self._cfg.wechat_fake_qq_base,
                "nickname": "微信桥接机器人",
            }
        if action == "get_status":
            return {"online": self._bot is not None, "good": True}
        return {"error": f"不支持的 API: {action}"}

    # ────────────────────────── 消息接收 ──────────────────────────

    async def _handle_incoming_message(self, msg) -> None:
        """
        处理 WeChatBot SDK 收到的微信消息。

        流程：
          1. 白名单检查
          2. 限流检查
          3. 更新活跃时间（心跳用）
          4. 分配/获取伪 QQ 号
          5. 转换为 base.events.MessageEvent
          6. 调用 on_message_callback 注入主管线

        Args:
            msg: WeChatBot SDK IncomingMessage 对象
        """
        wx_user_id = getattr(msg, "user_id", None)
        if not wx_user_id:
            return

        self._message_count += 1
        self._last_message_time = __import__("time").time()

        # ── 白名单检查 ────────────────────────────────────────────
        allowed = self._parse_allow_users()
        if allowed is not None and wx_user_id not in allowed:
            self._whitelist_blocked += 1
            return

        # ── 限流检查 ──────────────────────────────────────────────
        if not await self._check_rate_limit():
            self._ratelimit_blocked += 1
            return

        # ── 更新活跃时间 ──────────────────────────────────────────
        await update_last_active(wx_user_id)

        # ── 分配伪 QQ 号 ──────────────────────────────────────────
        fake_qq = get_or_create_fake_qq(wx_user_id, self._cfg.wechat_fake_qq_base)

        # ── 转换为协议无关事件 ────────────────────────────────────
        event = wechat_message_to_base_event(
            msg,
            fake_qq,
            bot_fake_qq=self._cfg.wechat_fake_qq_base,
            degrade_mode=self._cfg.wechat_degrade_mode,
        )

        # ── 记录接收日志 ──────────────────────────────────────────
        msg_text = (getattr(msg, "text", "") or "")[:60]
        _quoted = f"'{msg_text}'" if msg_text else ""
        logger.success(
            f"WeChat | [private.message]: Message from "
            f"{wx_user_id}({fake_qq}) "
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

    @staticmethod
    def _degrade_reply(original_text: Optional[str]) -> str:
        """
        将回复文本中的 CQ 码降级为微信可读的文本标签。

        CQ 码是 OneBot 协议的消息段格式，WeChat SDK 无法识别。
        text_only 模式下所有 CQ 码都被替换为文字描述（如 [CQ:image,...] → [图片]）。
        正常模式下仅为兜底处理，实际消息在发送前已由 onebot_message_to_text() 处理。

        Args:
            original_text: 可能含 CQ 码的文本

        Returns:
            降级后的纯文本
        """
        if not original_text:
            return original_text or ""
        result = original_text
        for pattern, replacement in _ALL_CQ_PATTERNS:
            result = pattern.sub(replacement, result)
        return result

    # ────────────────────────── 限流 ──────────────────────────────

    async def _check_rate_limit(self) -> bool:
        """微信消息频率限制（滑动窗口，独立于主项目的限流器）。"""
        limit = self._cfg.wechat_rate_limit
        if limit <= 0:
            return True
        async with self._rate_lock:
            now = asyncio.get_event_loop().time()
            while self._rate_window and self._rate_window[0] < now - 60:
                self._rate_window.pop(0)
            if len(self._rate_window) >= limit:
                return False
            self._rate_window.append(now)
            return True

    # ────────────────────────── 心跳保活 ──────────────────────────

    async def _heartbeat_loop(self) -> None:
        """后台心跳任务：定期检查不活跃用户并发送保活消息。"""
        interval = self._cfg.wechat_heartbeat_interval
        if interval <= 0:
            return
        while True:
            await asyncio.sleep(300)
            try:
                expired = await self._get_expired_users()
                for wx_user_id, _ in expired:
                    try:
                        if self._bot:
                            await self._bot.send(
                                wx_user_id,
                                self._cfg.wechat_heartbeat_message,
                            )
                            await mark_no_reply(wx_user_id)
                    except Exception:
                        pass
            except Exception:
                pass

    async def _get_expired_users(self) -> list:
        """获取超过心跳间隔未活跃的用户列表。"""
        interval = self._cfg.wechat_heartbeat_interval
        if interval <= 0:
            return []
        return await get_expired_users()

    # ────────────────────────── 白名单 ────────────────────────────

    def _parse_allow_users(self) -> Optional[set]:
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

    def _resolve_meme_tag(self, file_hash: str) -> Optional[str]:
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
        from .heartbeat import _last_active, _passive_users, _no_reply_count, _lock

        heartbeat_interval = self._cfg.wechat_heartbeat_interval
        now = time.time()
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
            "degrade_mode": self._cfg.wechat_degrade_mode,
            "rate_limit": self._cfg.wechat_rate_limit,
            "allow_users": self._cfg.wechat_allow_users if self._cfg.wechat_allow_users else None,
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
            "known_users": [
                {"wx_user_id": uid, "fake_qq": fqq}
                for uid, fqq in _user_to_fake_qq.items()
            ] if self._logged_in else [],
        }

    async def ensure_stopped(self) -> None:
        """确保适配器已停止，等待任务完全取消。"""
        if self._heartbeat_task and not self._heartbeat_task.done():
            self._heartbeat_task.cancel()
            try:
                await self._heartbeat_task
            except (asyncio.CancelledError, Exception):
                pass
            self._heartbeat_task = None
        if self._bot:
            try:
                self._bot.stop()
            except Exception:
                pass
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
            else:
                logger.warning(f"凭证文件不存在，尝试删除失败: {self._cred_path}")
                return False
        except Exception as e:
            logger.warning(f"清除凭证文件失败 {self._cred_path}: {e}")
            return False

    async def try_get_qrcode_url(self) -> Optional[str]:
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
            try:
                await asyncio.wait_for(self._qr_url_event.wait(), timeout=10.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass
        return self._latest_qr_url
