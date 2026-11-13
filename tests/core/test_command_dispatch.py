#!/usr/bin/env python3
# tests/core/test_command_dispatch.py
"""测试协议无关命令识别与能力门控（core/command_dispatch.py）。

覆盖：
  - 前缀 + 命令名/别名匹配（含空格、unknown、非整词）
  - required_capabilities 能力门控：缺少能力时阻断并提示，不执行 handler
  - handler 异常兜底、未知命令返回 False
  - event_bindings 为 4 条平台强绑命令声明能力
  - 官方 QQBot 桥接在命中命令后短路，不再进入消息管线
"""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from base.bot_protocol import (
    CAP_EMOJI_REACTION,
    CAP_GROUP_SIGN,
    CAP_ONLINE_STATUS,
    CAP_SEND_POKE,
    CAP_SEND_TEXT,
)
from core.command_dispatch import dispatch_command, match_command
from core.dispatcher import EventDispatcher


def _event(text: str) -> SimpleNamespace:
    return SimpleNamespace(
        user_id="qqbot:u:u_opaque",
        group_id="qqbot:g:g_opaque",
        is_group=True,
        get_plaintext=lambda: text,
    )


def _adapter(*capabilities: str) -> SimpleNamespace:
    return SimpleNamespace(capabilities=frozenset(capabilities))


class TestMatchCommand(unittest.TestCase):
    def setUp(self):
        self.dispatcher = EventDispatcher()
        self.handler = AsyncMock()
        self.dispatcher.register_command("测试", self.handler, aliases={"自检"})
        self.dispatcher.register_command("发", self.handler, aliases={"发送"})

    def test_matches_command_name(self):
        defn = match_command("#测试", {"#"}, self.dispatcher)
        assert defn is not None
        self.assertEqual(defn.name, "测试")

    def test_matches_alias(self):
        defn = match_command("#自检", {"#"}, self.dispatcher)
        assert defn is not None
        self.assertEqual(defn.name, "测试")

    def test_allows_space_after_prefix(self):
        defn = match_command("# 测试", {"#"}, self.dispatcher)
        assert defn is not None
        self.assertEqual(defn.name, "测试")

    def test_requires_prefix(self):
        self.assertIsNone(match_command("测试", {"#"}, self.dispatcher))

    def test_unknown_command_returns_none(self):
        self.assertIsNone(match_command("#不存在", {"#"}, self.dispatcher))

    def test_command_token_must_be_whole_word(self):
        self.assertIsNone(match_command("#测试abc", {"#"}, self.dispatcher))

    def test_empty_text_returns_none(self):
        self.assertIsNone(match_command("#   ", {"#"}, self.dispatcher))


class TestDispatchCommand(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.dispatcher = EventDispatcher()
        self.handler = AsyncMock()
        self.send = AsyncMock()
        self.finish = AsyncMock()

    def _register(self, name: str, **kwargs) -> None:
        self.dispatcher.register_command(name, self.handler, **kwargs)

    async def test_runs_handler_when_capability_present(self):
        self._register("戳", required_capabilities={CAP_SEND_POKE}, block=True)
        adapter = _adapter(CAP_SEND_TEXT, CAP_SEND_POKE)
        event = _event("#戳 123")

        handled = await dispatch_command(
            event, adapter, self.send, self.finish, dispatcher=self.dispatcher
        )

        self.assertTrue(handled)
        self.handler.assert_awaited_once()
        self.finish.assert_not_awaited()

    async def test_blocks_when_capability_missing(self):
        self._register("贴表情", required_capabilities={CAP_EMOJI_REACTION})
        adapter = _adapter(CAP_SEND_TEXT)
        event = _event("#贴表情 1 2")

        handled = await dispatch_command(
            event, adapter, self.send, self.finish, dispatcher=self.dispatcher
        )

        self.assertTrue(handled)
        self.handler.assert_not_awaited()
        self.finish.assert_awaited_once()
        message = self.finish.await_args.args[0]
        self.assertIn("当前协议不支持该指令", message)
        self.assertIn("表情回应", message)

    async def test_adapter_without_capabilities_is_treated_as_full_support(self):
        self._register("签到", required_capabilities={CAP_GROUP_SIGN})
        adapter = SimpleNamespace()  # 未声明 capabilities → 视为全支持
        event = _event("#签到")

        handled = await dispatch_command(
            event, adapter, self.send, self.finish, dispatcher=self.dispatcher
        )

        self.assertTrue(handled)
        self.handler.assert_awaited_once()

    async def test_handler_exception_is_reported(self):
        self.handler.side_effect = RuntimeError("boom")
        self._register("在线状态")
        adapter = _adapter(CAP_SEND_TEXT)
        event = _event("#在线状态")

        handled = await dispatch_command(
            event,
            adapter,
            self.send,
            self.finish,
            dispatcher=self.dispatcher,
            prefixes={"#"},
        )

        self.assertTrue(handled)
        self.finish.assert_awaited_once()
        self.assertIn("指令执行失败", self.finish.await_args.args[0])

    async def test_unknown_command_returns_false(self):
        self._register("测试")
        handled = await dispatch_command(
            _event("#别的"), _adapter(CAP_SEND_TEXT), self.send, self.finish,
            dispatcher=self.dispatcher,
        )
        self.assertFalse(handled)
        self.handler.assert_not_awaited()
        self.finish.assert_not_awaited()


class TestEventBindingsCapabilities(unittest.TestCase):
    def test_capability_bound_commands_declared(self):
        import core.event_bindings  # noqa: F401  注册全局 dispatcher
        from core.dispatcher import dispatcher

        expected = {
            "戳": CAP_SEND_POKE,
            "贴表情": CAP_EMOJI_REACTION,
            "签到": CAP_GROUP_SIGN,
            "在线状态": CAP_ONLINE_STATUS,
        }
        for name, capability in expected.items():
            defn = dispatcher.get_command(name)
            assert defn is not None, name
            self.assertEqual(defn.required_capabilities, frozenset({capability}))

    def test_protocol_agnostic_commands_keep_empty_capabilities(self):
        import core.event_bindings  # noqa: F401
        from core.dispatcher import dispatcher

        for name in ("测试", "发", "查看标签", "重载服务", "重启"):
            defn = dispatcher.get_command(name)
            assert defn is not None, name
            self.assertEqual(defn.required_capabilities, frozenset())


class TestQqBotBridgeHook(unittest.IsolatedAsyncioTestCase):
    async def test_group_command_sends_to_group_target(self):
        """群聊命令必须用群 openid 作发送目标（修复 400 11255）。"""
        import handlers.qqbot_bridge as bridge
        from base.message import OutgoingMessage

        adapter = SimpleNamespace(
            capabilities=frozenset({CAP_SEND_TEXT}),
            send_message=AsyncMock(),
        )
        event = _event("#测试")

        async def _fake_dispatch(_event, _adapter, send, finish):
            await send(OutgoingMessage.text("ok"))
            return True

        with patch.object(bridge, "dispatch_command", _fake_dispatch):
            await bridge._on_qqbot_base_event(event, adapter)

        kwargs = adapter.send_message.await_args.kwargs
        self.assertEqual(kwargs["target"], "qqbot:g:g_opaque")
        self.assertTrue(kwargs["is_group"])

    async def test_private_command_sends_to_user_target(self):
        import handlers.qqbot_bridge as bridge
        from base.message import OutgoingMessage

        adapter = SimpleNamespace(
            capabilities=frozenset({CAP_SEND_TEXT}),
            send_message=AsyncMock(),
        )
        event = SimpleNamespace(
            user_id="qqbot:u:u_opaque",
            group_id=None,
            is_group=False,
            get_plaintext=lambda: "#测试",
        )

        async def _fake_dispatch(_event, _adapter, send, finish):
            await send(OutgoingMessage.text("ok"))
            return True

        with patch.object(bridge, "dispatch_command", _fake_dispatch):
            await bridge._on_qqbot_base_event(event, adapter)

        kwargs = adapter.send_message.await_args.kwargs
        self.assertEqual(kwargs["target"], "qqbot:u:u_opaque")
        self.assertFalse(kwargs["is_group"])

    async def test_command_hook_short_circuits_pipeline(self):
        import handlers.qqbot_bridge as bridge

        adapter = SimpleNamespace(
            capabilities=frozenset({CAP_SEND_TEXT}),
            send_message=AsyncMock(),
        )
        event = _event("#测试")

        with (
            patch.object(
                bridge, "dispatch_command", AsyncMock(return_value=True)
            ) as mock_dispatch,
            patch.object(bridge, "run_message_pipeline", AsyncMock()) as pipeline,
        ):
            await bridge._on_qqbot_base_event(event, adapter)

        mock_dispatch.assert_awaited_once()
        pipeline.assert_not_awaited()
        adapter.send_message.assert_not_awaited()


class TestBridgeFinishFuncAcceptsOutgoingMessage(unittest.IsolatedAsyncioTestCase):
    """finish_func 需与 NoneBot 通道一致：同时接受 str 与 OutgoingMessage。

    回归 #发：表情包指令通过 finish_func(OutgoingMessage.image(...)) 发送，
    旧实现把这个对象当字符串包成 text，用户收到的是 OutgoingMessage(...) 的 repr。
    """

    async def test_qqbot_finish_sends_outgoing_message(self):
        import handlers.qqbot_bridge as bridge
        from base.message import OutgoingMessage

        adapter = SimpleNamespace(
            capabilities=frozenset({CAP_SEND_TEXT}),
            send_message=AsyncMock(),
        )
        sent = OutgoingMessage.image("data/memes/x.jpg")

        async def _fake_dispatch(_event, _adapter, _send, finish):
            await finish(sent)
            return True

        with patch.object(bridge, "dispatch_command", _fake_dispatch):
            await bridge._on_qqbot_base_event(_event("#发"), adapter)

        adapter.send_message.assert_awaited_once()
        kwargs = adapter.send_message.await_args.kwargs
        self.assertIs(kwargs["message"], sent)
        self.assertEqual(kwargs["message"].segments[0].type, "image")

    async def test_wechat_finish_sends_outgoing_message(self):
        import handlers.wechat_bridge as bridge
        from base.message import OutgoingMessage

        adapter = SimpleNamespace(
            capabilities=frozenset({CAP_SEND_TEXT}),
            send_message=AsyncMock(),
        )
        sent = OutgoingMessage.image("data/memes/x.jpg")

        async def _fake_dispatch(_event, _adapter, _send, finish):
            await finish(sent)
            return True

        with patch.object(bridge, "dispatch_command", _fake_dispatch):
            await bridge._on_wechat_base_event(_event("#发"), adapter)

        adapter.send_message.assert_awaited_once()
        kwargs = adapter.send_message.await_args.kwargs
        self.assertIs(kwargs["message"], sent)


if __name__ == "__main__":
    unittest.main()
