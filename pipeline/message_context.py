# pipeline/message_context.py
"""
消息处理上下文模块

职责：
  封装单次消息处理的完整生命周期，编排各个处理步骤的顺序和交互。
  这是整个机器人消息处理的核心编排器。

重构说明（2026-05）：
  各步骤的具体实现已提取到 utils/context/steps/ 下的独立模块中。
"""

from __future__ import annotations

"""
消息处理上下文模块 — 模块文档

MessageContext 保留为轻量编排器，负责：
    - 数据持有（通过 MessageContextData 组合）
    - 服务惰性加载（通过 ServiceRegistry）
    - 流程编排（按顺序调用步骤函数）

消息处理管线（共 12 步，Agent 模式下步骤 9 和 12 之间新增延迟提交）：

   1. initialize()       - 获取 Bot 昵称，解析引用/转发消息
   2. check_permission() - 权限检查（黑名单/白名单/@触发/关键词）
   3. check_rate_limit() - 用户级限流检查
   4. extract_images()   - 下载消息中的图片
   5. process_images()   - 图片处理（OCR / 图像描述 / 多模态）
   6. build_final_text() - 组装最终发送给 LLM 的文本
   7. audit_input()      - 输入审核（百度云 + 本地黑名单 + PII）
   8. route()            - 自适应路由（复杂度评估 + 注入检测）
   9. generate_reply()   - 生成回复（Agent 模式返回本地历史，不写全局）
  10. audit_output()     - 输出审核
  11. store_memories()   - 存储记忆（短期 + 长期）
  12. send_reply()       - 发送回复（委托 MessageSender）
  [13]. commit_agent_history()  - ③ send_reply 成功后提交 Agent 历史（由 handler 调用）

  ③ 并发安全设计：Agent 模式在步骤 9 中仅返回本地历史副本，不写入全局。
  步骤 12 发送成功后，handler 调用 commit_agent_history()（per-conversation 锁保护下的 append 操作），
  避免同一会话的并发消息相互覆盖 agent_history。
"""

import asyncio
from typing import (
    Tuple, Optional, List, Dict, Any,
    Callable, Awaitable, TYPE_CHECKING,
)

from base.service_registry import Services
from core.config_view import MessageContextConfig
from utils.infra.logger import logger
from utils.text.text_utils import mask_qq
from utils.throttle import is_rate_limited
from pipeline.parser import get_enhanced_user_message
from pipeline.message_context_data import MessageContextData
from pipeline.message_sender import MessageSender
from pipeline.steps import (
    check_permission as _check_permission,
    extract_images as _extract_images,
    process_images as _process_images,
    build_final_text as _build_final_text,
    audit_input as _audit_input,
    audit_output as _audit_output,
    route as _route,
    store_memories as _store_memories,
    generate_reply as _generate_reply,
)

if TYPE_CHECKING:
    from nonebot.adapters.onebot.v11 import Bot, MessageEvent
    from base.events import MessageEvent as BaseMessageEvent
    from base.bot_protocol import BotProtocol
    from base.interfaces import MemoryService


class MessageContext:
    """
    消息处理上下文：单次消息处理的完整生命周期编排器。

    支持两种构造方式：
    - __init__(event, bot) ：从 NoneBot OneBot 事件构建（传统模式）
    - from_base(event, bot) ：从协议无关的抽象事件构建（协议前置模式）

    使用方式（传统模式）：
        ctx = MessageContext(event, bot, cfg)
        await ctx.initialize()
        if not await ctx.check_permission(): return
        ...
        await ctx.send_reply(reply, send_func)

    使用方式（协议前置模式）：
        ctx = MessageContext.from_base(event, bot, cfg)
        await ctx.initialize()
        ...
        await ctx.send_reply(reply, send_func)
    """

    def __init__(self, event: "MessageEvent", bot: "Bot", cfg: Optional[MessageContextConfig] = None):
        self.data = MessageContextData.from_event(event, bot)
        self._cfg = cfg or MessageContextConfig.from_global()

        self._llm_service = None
        self._memory_service = None
        self._ocr_service = None
        self._audit_service = None
        self._meme_service = None
        self._image_caption_service = None

        self._is_rate_limited = False
        self._cleanup_tasks: List[Callable[[], Awaitable[None]]] = []
        self._enhance_task: Optional[asyncio.Task] = None

    @classmethod
    def from_base(
        cls,
        event: "BaseMessageEvent",
        bot: "BotProtocol",
        cfg: Optional[MessageContextConfig] = None,
        original_event: Optional["MessageEvent"] = None,
        original_bot: Optional["Bot"] = None,
    ) -> "MessageContext":
        ctx = cls.__new__(cls)
        ctx.data = MessageContextData.from_base(event, bot, original_event, original_bot)
        ctx._cfg = cfg or MessageContextConfig.from_global()
        ctx._llm_service = None
        ctx._memory_service = None
        ctx._ocr_service = None
        ctx._audit_service = None
        ctx._meme_service = None
        ctx._image_caption_service = None
        ctx._is_rate_limited = False
        ctx._cleanup_tasks = []
        ctx._enhance_task = None
        return ctx

    # ── 数据属性委托 ──────────────────────────────────────────────
    @property
    def _is_protocol_mode(self) -> bool:
        return self.data.bot_adapter is not None

    @property
    def event(self):
        return self.data.event

    @property
    def base_event(self) -> Optional["BaseMessageEvent"]:
        return self.data.base_event

    @property
    def bot(self):
        return self.data.bot

    @property
    def base_bot(self) -> Optional["BotProtocol"]:
        return self.data.bot_adapter

    @property
    def user_id(self):
        return self.data.user_id

    @property
    def is_group(self):
        return self.data.is_group

    @property
    def group_id(self):
        return self.data.group_id

    @property
    def message_id(self):
        return self.data.message_id

    @property
    def user_name(self):
        return self.data.user_name

    @property
    def conversation_id(self):
        return self.data.conversation_id

    @property
    def raw_text(self):
        return self.data.raw_text

    @property
    def user_text(self):
        return self.data.user_text

    @user_text.setter
    def user_text(self, value):
        self.data.user_text = value

    @property
    def images_data(self):
        return self.data.images_data

    @images_data.setter
    def images_data(self, value):
        self.data.images_data = value

    @property
    def ocr_text(self):
        return self.data.ocr_text

    @ocr_text.setter
    def ocr_text(self, value):
        self.data.ocr_text = value

    @property
    def captions(self):
        return self.data.captions

    @captions.setter
    def captions(self, value):
        self.data.captions = value

    @property
    def _captions(self):
        return self.data._captions

    @_captions.setter
    def _captions(self, value):
        self.data._captions = value

    @property
    def final_text(self):
        return self.data.final_text

    @final_text.setter
    def final_text(self, value):
        self.data.final_text = value

    @property
    def bot_nickname(self):
        return self.data.bot_nickname

    @bot_nickname.setter
    def bot_nickname(self, value):
        self.data.bot_nickname = value

    # ── 资源跟踪与事务性回滚 ─────────────────────────────────────
    def track_resource(self, cleanup: Callable[[], Awaitable[None]]) -> None:
        """注册一个资源清理回调，在 rollback() 时按逆序执行。

        Args:
            cleanup: 异步清理函数，不接收参数。
        """
        self._cleanup_tasks.append(cleanup)

    async def rollback(self) -> None:
        """回滚管线：按逆序执行所有已注册的清理任务。

        设计原则：
          - 逆序执行（后注册的先清理），避免依赖顺序问题
          - 单个清理失败不阻断后续清理
          - 幂等：多次调用仅首次生效
          - 同时清理 _enhance_task 后台任务（早期返回路径泄漏防护）
        """
        # 清理 _enhance_task：若 initialize 后未走到 build_final_text 就异常退出
        self._cancel_enhance_task()

        if not self._cleanup_tasks:
            self._is_rate_limited = False
            return
        errors = []
        tasks = list(reversed(self._cleanup_tasks))
        self._cleanup_tasks.clear()
        for cleanup in tasks:
            try:
                await cleanup()
            except Exception as e:
                errors.append(e)
        self._is_rate_limited = False
        if errors:
            logger.warning(
                f"管线回滚完成，{len(errors)} 个清理任务出错: {errors}"
            )

    def _cancel_enhance_task(self) -> None:
        """取消未完成的引用/转发解析后台任务。

        在 handler 早期返回路径（权限/限流/审核不通过）或 rollback 时调用，
        避免 _enhance_task 在 MessageContext 被 GC 后仍在后台运行。

        注意：无论任务是否已完成，均将 _enhance_task 置为 None，
        使状态机状态更清晰可预测。
        """
        task = getattr(self, '_enhance_task', None)
        if task is not None and not task.done():
            task.cancel()
        self._enhance_task = None

    # ── 服务惰性获取 ──────────────────────────────────────────────
    @property
    def llm_service(self):
        if self._llm_service is None:
            self._llm_service = Services.llm()
        return self._llm_service

    @property
    def memory_service(self) -> MemoryService | None:
        if self._memory_service is None and self._cfg.enable_long_term_memory:
            self._memory_service = Services.memory()
        return self._memory_service

    @property
    def ocr_service(self):
        if self._ocr_service is None:
            self._ocr_service = Services.ocr()
        return self._ocr_service

    @property
    def audit_service(self):
        if self._audit_service is None:
            self._audit_service = Services.audit()
        return self._audit_service

    @property
    def meme_service(self):
        if self._meme_service is None:
            self._meme_service = Services.meme()
        return self._meme_service

    @property
    def image_caption_service(self):
        if self._image_caption_service is None:
            self._image_caption_service = Services.image_caption()
        return self._image_caption_service

    # ── 步骤 1：初始化上下文 ──────────────────────────────────────
    async def initialize(self) -> bool:
        """初始化上下文：获取 Bot 昵称 + 解析引用/转发消息。"""
        if self._is_protocol_mode:
            assert self.base_bot is not None
            try:
                info = await self.base_bot.get_self_info()
                self.bot_nickname = info.nickname or "小叽"
            except Exception as e:
                logger.warning(f"获取 Bot 昵称失败，使用默认值: {e}")
                self.bot_nickname = "Bot"
        else:
            assert self.bot is not None
            try:
                login_info = await self.bot.get_login_info()
                self.bot_nickname = login_info.get("nickname", "小叽")
            except Exception as e:
                logger.warning(f"获取 Bot 昵称失败，使用默认值: {e}")
                self.bot_nickname = "QQ用户"

        if self._cfg.enable_reply_context or self._cfg.enable_forward_context:
            self._enhance_task = asyncio.create_task(self._do_enhance_message())
        return True

    async def _do_enhance_message(self) -> None:
        """后台任务：解析引用/转发消息。"""
        try:
            if self._is_protocol_mode:
                if self.data.original_event is not None and self.data.original_bot is not None:
                    self.user_text = await get_enhanced_user_message(
                        self.data.original_event, self.data.original_bot, self.raw_text
                    )
            else:
                assert self.bot is not None
                assert self.event is not None
                self.user_text = await get_enhanced_user_message(
                    self.event, self.bot, self.raw_text
                )
        except Exception as e:
            logger.error(f"解析引用/转发消息失败: {e}")
            # user_text 保持为 raw_text（MessageContextData 初始化时已设）

    async def ensure_enhanced_message(self) -> None:
        """确保引用/转发消息解析完成（消费方在需要前调用）。"""
        if self._enhance_task is not None:
            try:
                await self._enhance_task
            except Exception:
                pass  # 错误已在 _do_enhance_message 中记录

    # ── 步骤 2：权限检查 ──────────────────────────────────────────
    async def check_permission(self) -> bool:
        return await _check_permission(self)

    # ── 步骤 3：用户级限流检查 ────────────────────────────────────
    async def check_rate_limit(self) -> bool:
        if await is_rate_limited(self.user_id):
            self._is_rate_limited = True
            return False
        logger.debug(f"限流检查通过 user={mask_qq(self.user_id)}")
        return True

    # ── 步骤 4：下载图片 ──────────────────────────────────────────
    async def extract_images(self) -> None:
        await _extract_images(self)

    # ── 步骤 5：处理图片 ──────────────────────────────────────────
    async def process_images(self) -> None:
        await _process_images(self)

    # ── 步骤 6：组装最终文本 ──────────────────────────────────────
    async def build_final_text(self) -> None:
        await _build_final_text(self)

    # ── 步骤 7：输入审核 ──────────────────────────────────────────
    async def audit_input(self) -> bool:
        return await _audit_input(self)

    # ── 步骤 8：自适应路由 ────────────────────────────────────────
    async def route(self, send_func=None) -> Tuple[int, bool]:
        return await _route(self, send_func)

    # ── 步骤 9：生成回复 ──────────────────────────────────────────
    #
    # 在 Agent 模式下，generate_reply() 返回 (reply, pending_agent_history) 元组。
    # pending_agent_history 不会立即写入全局 agent_history，而是在步骤 12 发送成功后，
    # 由 handler 通过 commit_agent_history() 以 append 方式提交，确保并发安全。
    async def generate_reply(
        self, use_agent: bool, complexity: int, send_func=None,
    ) -> Tuple[str, Optional[List[Dict[str, Any]]]]:
        return await _generate_reply(self, use_agent, complexity, send_func)

    # ── 步骤 10：输出审核 ─────────────────────────────────────────
    async def audit_output(self, reply: str) -> bool:
        return await _audit_output(self, reply)

    # ── 步骤 11：存储记忆 ─────────────────────────────────────────
    async def store_memories(self, reply: str) -> None:
        """存储对话到记忆。若有 reply_for_memory 则优先使用（如 mermaid 代码文本）。"""
        memory_reply = self.data.reply_for_memory or reply
        await _store_memories(self, memory_reply)

    # ── 步骤 12：发送回复 ─────────────────────────────────────────
    async def send_reply(self, reply: str, send_func, current_active: int = 1) -> None:
        if self._is_protocol_mode:
            assert self.base_bot is not None
            sender = MessageSender.from_base(
                target_id=str(self.group_id) if self.is_group else str(self.user_id),
                is_group=self.is_group,
                nickname=self.bot_nickname or self.base_bot.self_id,
                bot_adapter=self.base_bot,
                message_id=self.message_id,
            )
        else:
            assert self.bot is not None
            assert self.event is not None
            assert self.bot_nickname is not None
            sender = MessageSender(
                bot=self.bot,
                event=self.event,
                is_group=self.is_group,
                group_id=self.group_id,
                user_id=self.user_id,
                message_id=self.message_id,
                bot_nickname=self.bot_nickname,
            )
        await sender.send_reply(reply, send_func, current_active, self.meme_service)
