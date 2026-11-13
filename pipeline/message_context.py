# pipeline/message_context.py
"""
消息处理上下文模块

职责：
  封装单次消息处理的完整生命周期，编排各个处理步骤的顺序和交互。
  这是整个机器人消息处理的核心编排器。

重构说明（2026-05）：
  各步骤的具体实现已提取到 pipeline/steps/ 下的独立模块中。

MessageContext 保留为轻量编排器，负责：
    - 数据持有（通过 MessageContextData 组合）
    - 服务惰性加载（通过 ServiceRegistry）
    - 流程编排（按顺序调用步骤函数）

消息处理管线（共 12 步，Agent 模式下步骤 9 之后新增延迟提交）：

   1. initialize()       - 获取 Bot 昵称，解析引用/转发消息
   2. check_permission() - 权限检查（黑名单/白名单/@触发/关键词）
   3. wait_rate_limit()  - 用户级限流：阻塞等待窗口配额（不拒绝消息）
   4. extract_images()   - 下载消息中的图片
   5. process_images()   - 图片处理（OCR / 图像描述 / 多模态）
   6. build_final_text() - 组装最终发送给 LLM 的文本
   7. audit_input()      - 输入审核（百度云 + 本地黑名单 + PII）
   8. route()            - 自适应路由（复杂度评估 + 注入检测）
   9. generate_reply()   - 生成回复（Agent 模式返回本地历史，不写全局）
  10. audit_output()     - 输出审核
  11. send_reply()       - 发送回复（委托 MessageSender）
  12. store_memories()   - send_reply 成功后后台存储记忆（短期 + 长期）
  [13]. commit_agent_history()  - send_reply 成功后提交 Agent 历史（由 handler 调用）

  并发安全设计：Agent 模式在步骤 9 中仅返回本地历史副本，不写入全局。
  步骤 11 发送成功后，handler 调用 commit_agent_history()（per-conversation 锁保护下的 append 操作），
  避免同一会话的并发消息相互覆盖 agent_history。
"""

from __future__ import annotations

import asyncio
import contextlib
from typing import (
    TYPE_CHECKING,
    Any,
)

from base.service_registry import Services
from core.config_view import MessageContextConfig
from pipeline.message_context_data import MessageContextData
from pipeline.message_sender import MessageSender
from pipeline.parser import get_enhanced_user_message
from pipeline.steps import (
    audit_input as _audit_input,
)
from pipeline.steps import (
    audit_output as _audit_output,
)
from pipeline.steps import (
    build_final_text as _build_final_text,
)
from pipeline.steps import (
    check_permission as _check_permission,
)
from pipeline.steps import (
    extract_images as _extract_images,
)
from pipeline.steps import (
    generate_reply as _generate_reply,
)
from pipeline.steps import (
    process_images as _process_images,
)
from pipeline.steps import (
    route as _route,
)
from pipeline.steps import (
    store_memories as _store_memories,
)
from utils.infra.logger import logger
from utils.infra.metrics import jstart_pipeline_duration_seconds
from utils.text.text_utils import mask_qq
from utils.throttle import is_rate_limited, wait_for_capacity

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from base.bot_protocol import BotProtocol
    from base.events import MessageEvent as BaseMessageEvent
    from base.interfaces import MemoryService


# ── 管线步骤计时辅助 ──────────────────────────────────────────────
# 在管线步骤执行前后记录耗时，更新 Prometheus 直方图指标。
# 用于监控各步骤延迟，帮助定位性能瓶颈。
import time as _time


async def _timed_step(step_name: str, coro):
    """执行一步管线并记录耗时到 Prometheus 指标。

    Args:
        step_name: 步骤名称，用作 histogram label 'step' 的值
        coro: 待执行的协程

    Returns:
        协程的返回值
    """
    start = _time.monotonic()
    try:
        return await coro
    finally:
        elapsed = _time.monotonic() - start
        jstart_pipeline_duration_seconds.labels(step=step_name).observe(elapsed)


class MessageContext:
    """
    消息处理上下文：单次消息处理的完整生命周期编排器（协议前置模式）。

    MessageContext 保留为轻量编排器，负责：
      - 数据持有（通过 MessageContextData 组合）
      - 服务惰性加载（通过 ServiceRegistry）
      - 流程编排（按顺序调用步骤函数）

    使用方式：
        ctx = MessageContext.from_base(event, bot_adapter, cfg)
        await ctx.initialize()
        if not await ctx.check_permission(): return
        ...
        await ctx.send_reply(reply, send_func)
    """

    # 实例属性声明（由 from_base() 动态赋值，供类型检查器识别）
    data: MessageContextData
    _cfg: MessageContextConfig
    _llm_service: Any  # Optional[LLMService] 延迟加载
    _memory_service: Any
    _ocr_service: Any
    _audit_service: Any
    _meme_service: Any
    _image_caption_service: Any
    _is_rate_limited: bool
    _cleanup_tasks: list[Callable[[], Awaitable[None]]]
    _enhance_task: asyncio.Task | None

    @classmethod
    def from_base(
        cls,
        event: "BaseMessageEvent",
        bot: "BotProtocol",
        cfg: MessageContextConfig | None = None,
        original_event: Any | None = None,
        original_bot: Any | None = None,
    ) -> "MessageContext":
        """从协议无关的抽象事件和 Bot 适配器构造上下文。

        Args:
            event: 协议无关的抽象消息事件
            bot: 协议无关的 Bot 适配器
            cfg: 消息上下文配置（可选，默认从全局读取）
            original_event: 原始平台事件（用于引用/转发消息解析，协议前置模式可选）
            original_bot: 原始平台 Bot 实例（用于引用/转发消息解析，协议前置模式可选）
        """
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
    def base_event(self) -> "BaseMessageEvent | None":
        return self.data.base_event

    @property
    def base_bot(self) -> "BotProtocol | None":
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
    def effort(self):
        return self.data.effort

    @effort.setter
    def effort(self, value):
        self.data.effort = value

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
        task = getattr(self, "_enhance_task", None)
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
        # 图像描述是主模型视觉识别的下位替代：视觉开启时不启用该服务。
        if self._cfg.enable_vision:
            return None
        if self._image_caption_service is None:
            self._image_caption_service = Services.image_caption()
        return self._image_caption_service

    # ── 步骤 1：初始化上下文 ──────────────────────────────────────
    async def initialize(self) -> bool:
        """初始化上下文：获取 Bot 昵称 + 解析引用/转发消息。"""
        if self.base_bot is None:
            raise RuntimeError("MessageContext.base_bot is None — cannot initialize")
        try:
            info = await self.base_bot.get_self_info()
            self.bot_nickname = info.nickname or "小叽"
        except Exception as e:
            logger.warning(f"获取 Bot 昵称失败，使用默认值: {e}")
            self.bot_nickname = "Bot"

        if self._cfg.enable_reply_context or self._cfg.enable_forward_context:
            self._enhance_task = asyncio.create_task(self._do_enhance_message())
        return True

    async def _do_enhance_message(self) -> None:
        """后台任务：解析引用/转发消息。"""
        try:
            if self.data.original_event is not None:
                self.user_text = await get_enhanced_user_message(
                    self.data.original_event, self.base_bot, self.raw_text
                )
        except Exception as e:
            logger.error(f"解析引用/转发消息失败: {e}")
            # user_text 保持为 raw_text（MessageContextData 初始化时已设）

    async def ensure_enhanced_message(self) -> None:
        """确保引用/转发消息解析完成（消费方在需要前调用）。"""
        if self._enhance_task is not None:
            # 错误已在 _do_enhance_message 中记录，此处静默等待任务完成
            with contextlib.suppress(Exception):
                await self._enhance_task

    # ── 步骤 2：权限检查 ──────────────────────────────────────────
    async def check_permission(self) -> bool:
        return await _timed_step("check_permission", _check_permission(self))

    # ── 步骤 3：用户级限流检查 ────────────────────────────────────
    async def check_rate_limit(self) -> bool:
        start = _time.monotonic()
        try:
            if await is_rate_limited(self.user_id):
                self._is_rate_limited = True
                return False
            logger.debug(f"限流检查通过 user={mask_qq(self.user_id)}")
            return True
        finally:
            elapsed = _time.monotonic() - start
            jstart_pipeline_duration_seconds.labels(step="check_rate_limit").observe(elapsed)

    async def wait_rate_limit(self) -> None:
        """
        等待用户级限流配额（阻塞式等待，不拒绝消息）。

        与 check_rate_limit() 不同，此方法在配额不足时不会返回 False，
        而是 async sleep 等待直到窗口内有可用配额。
        用于替代"超出限额直接丢弃"的硬拒绝行为。
        """
        start = _time.monotonic()
        try:
            await wait_for_capacity(self.user_id)
            logger.debug(f"限流等待通过 user={mask_qq(self.user_id)}")
        finally:
            elapsed = _time.monotonic() - start
            jstart_pipeline_duration_seconds.labels(step="wait_rate_limit").observe(elapsed)

    # ── 步骤 4：下载图片 ──────────────────────────────────────────
    async def extract_images(self) -> None:
        await _timed_step("extract_images", _extract_images(self))

    # ── 步骤 5：处理图片 ──────────────────────────────────────────
    async def process_images(self) -> None:
        await _timed_step("process_images", _process_images(self))

    # ── 步骤 6：组装最终文本 ──────────────────────────────────────
    async def build_final_text(self) -> None:
        await _timed_step("build_final_text", _build_final_text(self))

    # ── 步骤 7：输入审核 ──────────────────────────────────────────
    async def audit_input(self) -> bool:
        return await _timed_step("audit_input", _audit_input(self))

    # ── 步骤 8：自适应路由 ────────────────────────────────────────
    async def route(self, send_func=None) -> tuple[int, str, bool]:
        return await _timed_step("route", _route(self, send_func))

    # ── 步骤 9：生成回复 ──────────────────────────────────────────
    #
    # 在 Agent 模式下，generate_reply() 返回 (reply, pending_agent_history) 元组。
    # pending_agent_history 不会立即写入全局 agent_history，而是在步骤 11 发送成功后，
    # 由 handler 通过 commit_agent_history() 以 append 方式提交，确保并发安全。
    async def generate_reply(
        self, use_agent: bool, complexity: int, effort: str, send_func=None,
    ) -> tuple[str, list[dict[str, Any]] | None]:
        return await _timed_step("generate_reply", _generate_reply(self, use_agent, complexity, effort, send_func))

    # ── 步骤 10：输出审核 ─────────────────────────────────────────
    async def audit_output(self, reply: str) -> bool:
        return await _timed_step("audit_output", _audit_output(self, reply))

    # ── 步骤 12：存储记忆 ─────────────────────────────────────────
    async def store_memories(self, reply: str) -> None:
        """存储对话到记忆。若有 reply_for_memory 则优先使用（如 mermaid 代码文本）。"""
        memory_reply = self.data.reply_for_memory or reply
        await _timed_step("store_memories", _store_memories(self, memory_reply))

    # ── 步骤 11：发送回复 ─────────────────────────────────────────
    async def send_reply(self, reply: str, send_func, current_active: int = 1) -> bool:
        """发送回复，返回是否成功送达（False 表示重试后仍失败，用户未收到回复）。"""
        if self.base_bot is None:
            raise RuntimeError("MessageContext.base_bot is None — cannot send reply")
        start = _time.monotonic()
        try:
            sender = MessageSender.from_base(
                target_id=str(self.group_id) if self.is_group else str(self.user_id),
                is_group=self.is_group,
                nickname=self.bot_nickname or self.base_bot.self_id,
                bot_adapter=self.base_bot,
                message_id=self.message_id,
            )
            return await sender.send_reply(reply, send_func, current_active, self.meme_service)
        finally:
            elapsed = _time.monotonic() - start
            jstart_pipeline_duration_seconds.labels(step="send_reply").observe(elapsed)
