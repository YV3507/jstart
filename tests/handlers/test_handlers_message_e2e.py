#!/usr/bin/env python3
# tests/handlers/test_handlers_message_e2e.py
"""
端到端集成测试：handlers/message.py 的 handle_message 函数。

覆盖完整的消息处理管线编排逻辑：
  - 消息去重
  - 命令前缀跳过
  - 权限检查
  - 用户级限流
  - 输入审核
  - 占位文本路径（含启发式注入）
  - 正常路径（并行路由 + 安全扫描）
  - 回复发送 + 记忆存储
  - Agent 历史延迟提交
  - 异常处理（限流/LLM失败/未知异常）

注意：
  - 不依赖 NoneBot 运行时环境（通过 patch 隔离）
  - patch 策略：优先 patch 外部调用点，最小化改动模块内部状态
  - 需要 nonebot 包安装（否则跳过）
"""

import asyncio
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import ANY, AsyncMock, MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

_HAS_NONEBOT = False
try:
    __import__("nonebot")
    _HAS_NONEBOT = True
except ImportError:
    pass


def _make_mock_event(
    message_id: int = 1001,
    user_id: int = 123456,
    self_id: str = "99999",
    group_id: int | None = 88888,
    plain_text: str = "你好",
):
    """构造模拟的 NoneBot MessageEvent。"""
    event = MagicMock()
    event.message_id = message_id
    event.user_id = user_id
    event.self_id = self_id
    event.group_id = group_id
    event.get_plaintext.return_value = plain_text
    event.sender = MagicMock(card="测试用户", nickname="测试")
    event.message = MagicMock()
    event.reply = None
    return event


def _make_mock_bot(self_id: str = "99999"):
    """构造模拟的 NoneBot Bot。"""
    bot = MagicMock()
    bot.self_id = self_id
    return bot


def _make_mock_context():
    """
    构造模拟的 MessageContext，所有步骤方法为 AsyncMock。
    测试可覆盖特定方法的行为。
    """
    ctx = MagicMock()
    ctx.user_id = "123456"
    ctx.is_group = True
    ctx.conversation_id = "group_88888"
    ctx.final_text = "你好"
    ctx.llm_service = None

    ctx.initialize = AsyncMock()
    ctx.check_permission = AsyncMock(return_value=True)
    ctx.check_rate_limit = AsyncMock(return_value=True)
    ctx.wait_rate_limit = AsyncMock()
    ctx.extract_images = AsyncMock()
    ctx.process_images = AsyncMock()
    ctx.build_final_text = AsyncMock()
    ctx.audit_input = AsyncMock(return_value=True)
    ctx.route = AsyncMock(return_value=(0, "low", False))
    ctx.generate_reply = AsyncMock(return_value=("测试回复", None))
    ctx.audit_output = AsyncMock(return_value=True)
    ctx.send_reply = AsyncMock()
    ctx.store_memories = AsyncMock()
    ctx.rollback = AsyncMock()
    ctx._cancel_enhance_task = MagicMock()
    return ctx


# ══════════════════════════════════════════════════════════════════
# 集成测试
# ══════════════════════════════════════════════════════════════════


@unittest.skipUnless(_HAS_NONEBOT, "需要 nonebot 依赖")
class TestHandleMessageE2E(unittest.IsolatedAsyncioTestCase):
    """
    handle_message 端到端测试。

    策略：通过 patch 外部依赖（MessageContext、ServiceRegistry 等），
    直接验证 handle_message 的编排逻辑和错误处理。
    """

    def setUp(self) -> None:
        from base.service_registry import Services, registry

        # 保存服务快照
        self._original_services = dict(registry._services)
        registry._services.clear()

        # 注册 Mock 服务
        self.mock_llm = MagicMock()
        self.mock_llm.call = AsyncMock(return_value="测试回复")
        self.mock_llm.adaptive_router = AsyncMock(return_value=(0, False))
        self.mock_audit = MagicMock()
        self.mock_audit.audit_text = AsyncMock(return_value=(True, "pass"))
        self.mock_audit.check_blacklist = MagicMock(return_value=False)
        self.mock_audit.detect_pii = MagicMock(return_value=[])
        registry.register(Services.LLM, self.mock_llm)
        registry.register(Services.AUDIT, self.mock_audit)

        # 默认 HandlerConfig mock（含 HandlerConfig + MessageContextConfig）
        self._cfg_patch = patch(
            "handlers.message.HandlerConfig.from_global",
            return_value=self._make_cfg(),
        )
        self._cfg_patch.start()
        self._msg_cfg_patch = patch(
            "handlers.message.MessageContextConfig.from_global",
            return_value=self._make_msg_cfg(),
        )
        self._msg_cfg_patch.start()

        # 清理消息去重缓存
        from handlers.message import _get_processed_message_ids
        _get_processed_message_ids().clear()

        # 注册测试用协议适配器
        from adapters import set_adapter
        from adapters.onebot_v11 import OneBotProtocolAdapter

        set_adapter(OneBotProtocolAdapter())

    def _make_cfg(self, overrides: dict | None = None):
        cfg = MagicMock()
        cfg.command_start = ["/", "！"]
        cfg.ratelimit_message = "系统繁忙，请稍后再试"
        cfg.enable_agent = True
        cfg.enable_context_security_scan = False
        cfg.context_security_scan_interval = 300
        cfg.input_audit_reject_message = ""
        cfg.output_audit_fail_message = ""
        cfg.enable_message_aggregation = False
        # 消息去重缓存配置（TTLCache 需要真实 int 值）
        cfg.message_dedup_maxsize = 10000
        cfg.message_dedup_ttl = 300
        # 安全/黑名单相关配置（下游函数需要真实值）
        cfg.injection_blacklist_threshold = 3
        cfg.injection_response_message = ""
        cfg.enable_auto_blacklist = False
        if overrides:
            for k, v in overrides.items():
                setattr(cfg, k, v)
        return cfg

    def _make_msg_cfg(self):
        """模拟 MessageContextConfig：禁用消息聚集。"""
        cfg = MagicMock()
        cfg.enable_message_aggregation = False
        return cfg

    def tearDown(self) -> None:
        from base.service_registry import registry
        registry._services.clear()
        registry._services.update(self._original_services)
        self._cfg_patch.stop()
        self._msg_cfg_patch.stop()

    async def _run(self, event: Any, bot: Any, ctx_override: MagicMock | None = None):
        """
        调用 handle_message。

        自动 patch：
          - message_handler.finish / send（避免 NoneBot ContextVar 依赖）
          - MessageContext.from_base（返回 mock context）

        Args:
            ctx_override: 如果提供，patch MessageContext.from_base 返回此 mock

        Returns:
            (exception, return_value_of_handler)
        """
        from handlers.message import message_handler

        ctx = ctx_override or _make_mock_context()

        with patch(
            "handlers.message.MessageContext.from_base",
            return_value=ctx,
        ), patch.object(
            message_handler, "finish", AsyncMock(),
        ), patch.object(
            message_handler, "send", AsyncMock(),
        ):
            from handlers.message import handle_message
            try:
                await handle_message(event, bot)
                return (None, None)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                return (e, None)

    # ══════════════════════════════════════════════════════════════
    # 测试用例
    # ══════════════════════════════════════════════════════════════

    # ── 路径 1: 消息去重 ──

    async def test_duplicate_message_skipped(self):
        """重复消息 ID 应被跳过。"""
        from handlers.message import _get_processed_message_ids

        event = _make_mock_event(message_id=9999)
        bot = _make_mock_bot()
        _get_processed_message_ids()[9999] = True

        with patch.object(event, "get_plaintext") as mock_get:
            exc, _ = await self._run(event, bot)
            self.assertIsNone(exc)
            mock_get.assert_not_called()

    # ── 路径 2: 命令前缀跳过 ──

    async def test_command_prefix_skips(self):
        """以命令前缀开头的消息应跳过管线。"""
        event = _make_mock_event(plain_text="/测试")
        bot = _make_mock_bot()
        exc, _ = await self._run(event, bot)
        self.assertIsNone(exc)

    async def test_command_prefix_chinese_exclamation(self):
        """以中文感叹号开头的消息应跳过管线。"""
        event = _make_mock_event(plain_text="！测试")
        bot = _make_mock_bot()
        exc, _ = await self._run(event, bot)
        self.assertIsNone(exc)

    # ── 路径 3: 权限检查失败 ──

    async def test_permission_check_failure(self):
        """权限检查失败时直接返回，不继续管线。"""
        ctx = _make_mock_context()
        ctx.check_permission = AsyncMock(return_value=False)

        event = _make_mock_event()
        bot = _make_mock_bot()
        exc, _ = await self._run(event, bot, ctx)
        self.assertIsNone(exc)
        # 后续步骤不应执行
        ctx.extract_images.assert_not_called()

    # ── 路径 4: 用户级限流等待 ──

    async def test_rate_limit_wait_called(self):
        """限流等待应被调用，不抛异常。"""
        ctx = _make_mock_context()

        event = _make_mock_event()
        bot = _make_mock_bot()
        exc, _ = await self._run(event, bot, ctx)
        self.assertIsNone(exc)
        ctx.wait_rate_limit.assert_awaited_once()

    # ── 路径 5: 输入审核拒绝 ──

    async def test_input_audit_rejected(self):
        """输入审核未通过时不应抛异常。"""
        cfg = self._make_cfg({"input_audit_reject_message": "内容不合规"})
        ctx = _make_mock_context()
        ctx.audit_input = AsyncMock(return_value=False)

        with patch(
            "handlers.message.HandlerConfig.from_global",
            return_value=cfg,
        ):
            event = _make_mock_event()
            bot = _make_mock_bot()
            exc, _ = await self._run(event, bot, ctx)
            self.assertIsNone(exc)

    # ── 路径 6: 占位文本 + 启发式注入检测 ──

    async def test_placeholder_text_injection(self):
        """占位文本且注入检测命中时应触发注入响应。"""
        ctx = _make_mock_context()
        ctx.final_text = "（用户未发送任何有效内容）"

        with patch(
            "handlers.message.trigger_injection_response",
            new_callable=AsyncMock,
        ) as mock_trigger, patch(
            "handlers.message._heuristic_injection_check",
            return_value=True,
        ):
            event = _make_mock_event()
            bot = _make_mock_bot()
            exc, _ = await self._run(event, bot, ctx)
            self.assertIsNone(exc)
            mock_trigger.assert_awaited_once()

    # ── 路径 7: 路由注入检测 ──

    async def test_route_injection_detected(self):
        """路由返回 is_injection=True 时应触发注入响应。"""
        ctx = _make_mock_context()
        ctx.route = AsyncMock(return_value=(0, "low", True))

        with patch(
            "handlers.message.trigger_injection_response",
            new_callable=AsyncMock,
        ) as mock_trigger:
            event = _make_mock_event()
            bot = _make_mock_bot()
            exc, _ = await self._run(event, bot, ctx)
            self.assertIsNone(exc)
            mock_trigger.assert_awaited_once()

    # ── 路径 8: 占位文本 + 上下文安全扫描拦截 ──

    async def test_placeholder_security_scan_blocks(self):
        """占位文本路径：安全扫描检测到违规应触发安全处理。"""
        import pipeline.security  # noqa: F811 — 确保模块在 sys.modules 中

        cfg = self._make_cfg({"enable_context_security_scan": True})
        ctx = _make_mock_context()
        ctx.final_text = "（用户未发送任何有效内容）"

        mock_breach = AsyncMock()

        with patch(
            "handlers.message.HandlerConfig.from_global",
            return_value=cfg,
        ), patch(
            "handlers.message._heuristic_injection_check",
            return_value=False,
        ), patch(
            "handlers.message.is_context_safe",
            new_callable=AsyncMock,
            return_value=(False, "上下文违规"),
        ), patch.object(
            pipeline.security, "handle_context_security_breach",
            mock_breach,
        ):
            event = _make_mock_event()
            bot = _make_mock_bot()
            exc, _ = await self._run(event, bot, ctx)
            self.assertIsNone(exc)
            mock_breach.assert_awaited_once()

    # ── 路径 9: 完整管线成功 ──

    async def test_pipeline_success(self):
        """完整管线成功：所有步骤依次调用，不抛异常。"""
        event = _make_mock_event()
        bot = _make_mock_bot()
        exc, _ = await self._run(event, bot)
        self.assertIsNone(exc)

    # ── 路径 10: Agent 历史延迟提交 ──

    async def test_pipeline_agent_history_committed(self):
        """Agent 模式产生的 pending_history 应提交到全局。"""
        pending_history = [{"role": "assistant", "content": "思考中"}]
        ctx = _make_mock_context()
        ctx.generate_reply = AsyncMock(
            return_value=("Agent回复", pending_history),
        )

        with patch(
            "handlers.message.commit_agent_history",
            new_callable=AsyncMock,
        ) as mock_commit:
            event = _make_mock_event()
            bot = _make_mock_bot()
            exc, _ = await self._run(event, bot, ctx)
            self.assertIsNone(exc)
            mock_commit.assert_awaited_once_with(
                ANY,
                pending_history,
            )

    # ── 路径 11: Agent 历史 — 无历史不提交 ──

    async def test_pipeline_no_agent_history_skips_commit(self):
        """无 pending_history 时不提交 Agent 历史。"""
        ctx = _make_mock_context()
        ctx.generate_reply = AsyncMock(return_value=("回复", None))

        with patch(
            "handlers.message.commit_agent_history",
            new_callable=AsyncMock,
        ) as mock_commit:
            event = _make_mock_event()
            bot = _make_mock_bot()
            exc, _ = await self._run(event, bot, ctx)
            self.assertIsNone(exc)
            mock_commit.assert_not_called()

    # ── 路径 12: 异常 — RateLimitExceeded ──

    async def test_rate_limit_exceeded_error(self):
        """RateLimitExceeded 应被捕获，不抛到外部。"""
        from utils.infra.errors import RateLimitExceeded

        ctx = _make_mock_context()
        ctx.route = AsyncMock(side_effect=RateLimitExceeded("限流"))

        event = _make_mock_event()
        bot = _make_mock_bot()
        exc, _ = await self._run(event, bot, ctx)
        self.assertIsNone(exc)
        ctx.rollback.assert_awaited_once()

    # ── 路径 13: 异常 — OpenAIError ──

    async def test_openai_error(self):
        """OpenAIError 应被捕获，不抛到外部。"""
        from openai import OpenAIError

        ctx = _make_mock_context()
        ctx.route = AsyncMock(side_effect=OpenAIError("API错误"))

        event = _make_mock_event()
        bot = _make_mock_bot()
        exc, _ = await self._run(event, bot, ctx)
        self.assertIsNone(exc)
        ctx.rollback.assert_awaited_once()

    # ── 路径 14: 异常 — 通用异常 ──

    async def test_generic_exception(self):
        """通用异常应被捕获，不抛到外部。"""
        ctx = _make_mock_context()
        ctx.route = AsyncMock(side_effect=RuntimeError("未知错误"))

        event = _make_mock_event()
        bot = _make_mock_bot()
        exc, _ = await self._run(event, bot, ctx)
        self.assertIsNone(exc)
        ctx.rollback.assert_awaited_once()

    # ── 路径 15: 并发处理器计数 ──

    async def test_active_handler_counter(self):
        """处理器进入时计数器+1，退出时计数器-1。"""
        from handlers.message import _active_handlers

        initial = _active_handlers
        ctx = _make_mock_context()
        ctx.check_permission = AsyncMock(return_value=False)

        event = _make_mock_event()
        bot = _make_mock_bot()
        exc, _ = await self._run(event, bot, ctx)
        self.assertIsNone(exc)
        self.assertEqual(_active_handlers, initial)

    # ── 路径 16: 输出审核拒绝 ──

    async def test_output_audit_rejected(self):
        """输出审核未通过时不抛异常。"""
        cfg = self._make_cfg({"output_audit_fail_message": "回复不合规"})
        ctx = _make_mock_context()
        ctx.audit_output = AsyncMock(return_value=False)

        with patch(
            "handlers.message.HandlerConfig.from_global",
            return_value=cfg,
        ):
            event = _make_mock_event()
            bot = _make_mock_bot()
            exc, _ = await self._run(event, bot, ctx)
            self.assertIsNone(exc)

    # ── 路径 17: 正常路径 + 上下文安全扫描通过 ──

    async def test_pipeline_with_security_scan_passes(self):
        """安全扫描通过时管线正常完成。"""
        cfg = self._make_cfg({"enable_context_security_scan": True})
        ctx = _make_mock_context()

        with patch(
            "handlers.message.HandlerConfig.from_global",
            return_value=cfg,
        ), patch(
            "handlers.message.is_context_safe",
            new_callable=AsyncMock,
            return_value=(True, ""),
        ):
            event = _make_mock_event()
            bot = _make_mock_bot()
            exc, _ = await self._run(event, bot, ctx)
            self.assertIsNone(exc)

    # ── 路径 18: 正常路径 + 安全扫描拦截 ──

    async def test_pipeline_with_security_scan_blocks(self):
        """安全扫描检测到违规时应触发安全处理。"""
        import pipeline.security  # noqa: F811 — 确保模块在 sys.modules 中

        cfg = self._make_cfg({"enable_context_security_scan": True})
        ctx = _make_mock_context()
        mock_breach = AsyncMock()

        with patch(
            "handlers.message.HandlerConfig.from_global",
            return_value=cfg,
        ), patch(
            "handlers.message.is_context_safe",
            new_callable=AsyncMock,
            return_value=(False, "重复刷屏"),
        ), patch.object(
            pipeline.security, "handle_context_security_breach",
            mock_breach,
        ):
            event = _make_mock_event()
            bot = _make_mock_bot()
            exc, _ = await self._run(event, bot, ctx)
            self.assertIsNone(exc)
            mock_breach.assert_awaited_once()
