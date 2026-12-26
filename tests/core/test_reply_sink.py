# tests/core/test_reply_sink.py
"""agent-only 回复通道（core/reply_sink.py）与 send_reply 工具测试。"""

import json
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from base.bot_protocol import CAP_SEND_TEXT
from base.message import OutgoingMessage
from core.reply_sink import ReplySink, reset_reply_sink, set_reply_sink
from core.tools.send_reply import SendReplyTool
from utils.media import generated_images as generated_mod


@pytest.fixture(autouse=True)
def _fast_send_plumbing(monkeypatch):
    """跳过真实发送限流与退避睡眠，保持单元测试快速、确定。"""
    monkeypatch.setattr(
        "pipeline.message_sender.wait_for_send_capacity", AsyncMock()
    )
    monkeypatch.setattr("pipeline.message_sender.asyncio.sleep", AsyncMock())


class _FakeAdapter:
    """最小适配器：记录 send_message 调用。"""

    def __init__(self, result="MSG_1", exc=None):
        self.result = result
        self.exc = exc
        self.calls = []
        self.self_id = "qq:u:bot"

    async def send_message(self, target, message, is_group=False, reply_to=None):
        self.calls.append(
            {
                "target": target,
                "message": message,
                "is_group": is_group,
                "reply_to": reply_to,
            }
        )
        if self.exc is not None:
            raise self.exc
        return self.result


class _FakeAudit:
    """最小输出审核服务：按队列返回 (passed, reason, detail) 或抛异常。"""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    async def audit_text(self, text, audit_type="output"):
        self.calls += 1
        if not self.outcomes:
            return True, "", None
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def _sink(**overrides):
    cfg = SimpleNamespace(
        human_pacing_enabled=False,
        audit_fail_open_threshold=3,
        human_pacing_chars_per_sec=10.0,
        human_pacing_min_delay=0.6,
        human_pacing_max_delay=6.0,
        human_pacing_jitter=0.0,
    )
    kwargs = {
        "adapter": _FakeAdapter(),
        "target": "qq:u:123",
        "is_group": False,
        "reply_to": "EVENT_1",
        "cfg": cfg,
        "output_audit_fail_message": "(filtered)",
    }
    kwargs.update(overrides)
    return ReplySink(**kwargs)


@contextmanager
def _generated_image():
    """在受控生成目录内创建一张图片，避免测试依赖仓库运行态文件。"""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        image = root / "out.png"
        image.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 16)
        container_file = Path("/container/out.png")
        with (
            patch.object(generated_mod, "_BASE_DIR", root),
            patch(
                "utils.text.meme_utils.get_container_path",
                return_value=container_file,
            ),
        ):
            yield image, container_file


class TestReplySinkSend(unittest.IsolatedAsyncioTestCase):
    async def test_send_success_returns_sent(self):
        sink = _sink()
        result = await sink.send("你好")
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], "sent")
        self.assertEqual(result["message_id"], "MSG_1")
        self.assertTrue(sink.sent)
        self.assertEqual(sink.last_text, "你好")
        self.assertEqual(sink.adapter.calls[0]["target"], "qq:u:123")
        self.assertEqual(sink.adapter.calls[0]["reply_to"], "EVENT_1")
        self.assertIsInstance(sink.adapter.calls[0]["message"], OutgoingMessage)

    async def test_empty_text_rejected(self):
        sink = _sink()
        result = await sink.send("   ")
        self.assertEqual(result["status"], "send_failed")
        self.assertFalse(sink.sent)
        self.assertEqual(sink.adapter.calls, [])

    async def test_second_send_rejected(self):
        sink = _sink()
        await sink.send("第一条")
        result = await sink.send("第二条")
        self.assertEqual(result["status"], "send_failed")
        self.assertIn("already_sent", result["error"])
        self.assertEqual(len(sink.adapter.calls), 1)

    async def test_no_adapter_rejected(self):
        sink = _sink(adapter=None)
        result = await sink.send("你好")
        self.assertEqual(result["status"], "send_failed")
        self.assertIn("no_adapter", result["error"])

    async def test_adapter_without_message_id(self):
        # 适配器返回 None（QQ 限流）经发送层重试后转为可重试的 send_failed
        sink = _sink(adapter=_FakeAdapter(result=None))
        result = await sink.send("你好")
        self.assertEqual(result["status"], "send_failed")
        self.assertTrue(result["retryable"])
        self.assertIn("send_message returned None", result["error"])

    async def test_adapter_exception_is_retryable(self):
        sink = _sink(adapter=_FakeAdapter(exc=RuntimeError("boom")))
        result = await sink.send("你好")
        self.assertEqual(result["status"], "send_failed")
        self.assertTrue(result["retryable"])
        self.assertIn("boom", result["error"])

    async def test_pacing_sleeps_and_reports_delay(self):
        sink = _sink()
        sink.cfg.human_pacing_enabled = True
        with (
            patch("core.reply_sink.compute_delay", return_value=0.5),
            patch("core.reply_sink.asyncio.sleep", new=AsyncMock()) as sleep_mock,
        ):
            result = await sink.send("你好")
        self.assertEqual(result["status"], "sent")
        self.assertEqual(result["delayed_ms"], 500)
        sleep_mock.assert_awaited_once_with(0.5)


class TestReplySinkSendImage(unittest.IsolatedAsyncioTestCase):
    async def test_send_image_success(self):
        sink = _sink()
        with _generated_image() as (image, container_file):
            result = await sink.send_image(image, description="[图片] 猫")

        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], "sent")
        self.assertEqual(result["message_id"], "MSG_1")
        self.assertTrue(sink.sent)
        self.assertTrue(sink.image_sent)
        self.assertFalse(sink.text_sent)
        self.assertEqual(sink.last_text, "[图片] 猫")
        call = sink.adapter.calls[0]
        self.assertEqual(call["target"], "qq:u:123")
        self.assertEqual(call["reply_to"], "EVENT_1")
        message = call["message"]
        self.assertIsInstance(message, OutgoingMessage)
        self.assertEqual(len(message.segments), 1)
        segment = message.segments[0]
        self.assertEqual(segment.type, "image")
        self.assertEqual(segment.data["file"], str(container_file))
        self.assertEqual(segment.data["host_path"], str(image.absolute()))

    async def test_missing_image_rejected(self):
        sink = _sink()
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            generated_mod, "_BASE_DIR", Path(tmp)
        ):
            result = await sink.send_image(Path(tmp) / "missing.png")

        self.assertEqual(result["status"], "send_failed")
        self.assertEqual(result["error"], "image_not_found")
        self.assertFalse(sink.sent)
        self.assertEqual(sink.adapter.calls, [])

    async def test_no_adapter_rejected(self):
        sink = _sink(adapter=None)
        with _generated_image() as (image, _):
            result = await sink.send_image(image)

        self.assertEqual(result["status"], "send_failed")
        self.assertIn("no_adapter", result["error"])
        self.assertFalse(sink.sent)

    async def test_adapter_without_message_id_marks_failure(self):
        sink = _sink(adapter=_FakeAdapter(result=None))
        wait_mock = AsyncMock()
        with (
            _generated_image() as (image, _),
            patch("pipeline.message_sender.wait_for_send_capacity", wait_mock),
        ):
            result = await sink.send_image(image)

        self.assertEqual(result["status"], "send_failed")
        self.assertTrue(result["retryable"])
        self.assertFalse(sink.sent)
        self.assertEqual(len(sink.adapter.calls), 3)
        self.assertEqual(wait_mock.await_count, 3)

    async def test_image_allowed_after_text_reply(self):
        sink = _sink()
        await sink.send("你好")
        with _generated_image() as (image, _):
            result = await sink.send_image(image)

        self.assertTrue(result["ok"])
        self.assertEqual(len(sink.adapter.calls), 2)
        # 原有的文本仍然保留为最终回复文本
        self.assertEqual(sink.last_text, "你好")

    async def test_text_allowed_after_image_reply(self):
        sink = _sink()
        with _generated_image() as (image, _):
            image_result = await sink.send_image(image, description="[图片] 猫")
            text_result = await sink.send("这是配文")
            duplicate = await sink.send("不能重复")

        self.assertTrue(image_result["ok"])
        self.assertTrue(text_result["ok"])
        self.assertFalse(duplicate["ok"])
        self.assertIn("already_sent", duplicate["error"])
        self.assertTrue(sink.sent)
        self.assertTrue(sink.text_sent)
        self.assertTrue(sink.image_sent)
        self.assertEqual(sink.last_text, "这是配文")
        self.assertEqual(len(sink.adapter.calls), 2)

    async def test_unsupported_media_adapter_rejected_before_send(self):
        adapter = _FakeAdapter()
        adapter.capabilities = frozenset({CAP_SEND_TEXT})
        sink = _sink(adapter=adapter)
        with _generated_image() as (image, _):
            result = await sink.send_image(image)

        self.assertFalse(result["ok"])
        self.assertIn("unsupported_media", result["error"])
        self.assertFalse(result["retryable"])
        self.assertEqual(adapter.calls, [])
        self.assertFalse(sink.sent)

    async def test_image_outside_generated_directory_rejected(self):
        sink = _sink()
        with tempfile.TemporaryDirectory() as allowed, tempfile.TemporaryDirectory() as outside:
            outside_image = Path(outside) / "secret.png"
            outside_image.write_bytes(b"\x89PNG\r\n\x1a\nsecret")
            with patch.object(generated_mod, "_BASE_DIR", Path(allowed)):
                result = await sink.send_image(outside_image)

        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "image_not_allowed")
        self.assertEqual(sink.adapter.calls, [])

    async def test_image_counts_against_passive_quota(self):
        sink = _sink()
        sink.cfg.agent_passive_reply_window_seconds = 300
        sink.cfg.agent_passive_reply_max_per_message = 1
        with _generated_image() as (image, _):
            first = await sink.send_image(image)
            second = await sink.send_image(image)

        self.assertTrue(first["ok"])
        self.assertEqual(first["quota"]["remaining"], 0)
        self.assertFalse(second["ok"])
        self.assertEqual(second["error"], "passive_reply_quota_exhausted")
        self.assertIn("hint", second)
        self.assertEqual(len(sink.adapter.calls), 1)

    async def test_send_image_applies_human_pacing(self):
        sink = _sink()
        sink.cfg.human_pacing_enabled = True
        with (
            _generated_image() as (image, _),
            patch("core.reply_sink.compute_delay", return_value=0.5),
            patch("core.reply_sink.asyncio.sleep", new=AsyncMock()) as sleep_mock,
        ):
            result = await sink.send_image(image, description="[图片] 猫")

        self.assertTrue(result["ok"])
        sleep_mock.assert_awaited_once_with(0.5)


class TestReplySinkAudit(unittest.IsolatedAsyncioTestCase):
    async def test_blocked_sends_fallback_once(self):
        sink = _sink(
            enable_audit=True,
            audit_service=_FakeAudit([(False, "敏感", None), (False, "敏感", None)]),
        )
        first = await sink.send("坏内容")
        self.assertEqual(first["status"], "audit_blocked")
        self.assertTrue(first["fallback_sent"])
        self.assertEqual(sink.adapter.calls[0]["message"].segments[0].data["text"], "(filtered)")

        second = await sink.send("坏内容2")
        self.assertEqual(second["status"], "audit_blocked")
        self.assertFalse(second["fallback_sent"])
        self.assertEqual(len(sink.adapter.calls), 1)

    async def test_transport_error_fail_closed_then_fail_open(self):
        sink = _sink(
            enable_audit=True,
            audit_service=_FakeAudit([RuntimeError("net"), RuntimeError("net")]),
        )
        sink.cfg.audit_fail_open_threshold = 2

        first = await sink.send("你好")
        self.assertEqual(first["status"], "send_failed")
        self.assertIn("audit_unavailable", first["error"])
        self.assertEqual(sink.adapter.calls, [])

        second = await sink.send("你好")
        self.assertEqual(second["status"], "sent")
        self.assertEqual(len(sink.adapter.calls), 1)


class TestReplySinkRichContent(unittest.IsolatedAsyncioTestCase):
    """send_reply 复用正常回复系统：表情包 / mermaid / Markdown 格式化。"""

    async def test_meme_tag_sent_as_image_segment(self):
        sink = _sink()
        resolution = (
            "image",
            {
                "file": "/tmp/meme.png",
                "host_path": "/tmp/meme.png",
                "original_path": "/tmp/meme.png",
            },
        )
        with patch(
            "pipeline.message_sender.resolve_meme_tag",
            new=AsyncMock(return_value=resolution),
        ):
            result = await sink.send("看这个[表情:开心]")
        self.assertTrue(result["ok"])
        image_segments = [
            seg
            for call in sink.adapter.calls
            for seg in call["message"].segments
            if seg.type == "image"
        ]
        self.assertEqual(len(image_segments), 1)
        self.assertTrue(image_segments[0].data["host_path"].endswith("meme.png"))
        # 首段引用用户消息，与普通回复一致
        self.assertEqual(sink.adapter.calls[0]["reply_to"], "EVENT_1")

    async def test_mermaid_placeholder_sent_as_image_segment(self):
        sink = _sink()
        with patch(
            "pipeline.message_sender.get_mermaid_image_path",
            return_value="/tmp/diagram.png",
        ):
            result = await sink.send("图表[表情:mermaid:abc123]")
        self.assertTrue(result["ok"])
        image_segments = [
            seg
            for call in sink.adapter.calls
            for seg in call["message"].segments
            if seg.type == "image"
        ]
        self.assertEqual(len(image_segments), 1)
        self.assertTrue(image_segments[0].data["host_path"].endswith("diagram.png"))

    async def test_mermaid_code_block_preprocessed_before_send(self):
        sink = _sink()
        renderer = AsyncMock(return_value="图表见下 [mermaid:abc123]")
        with (
            patch("utils.text.mermaid_renderer.process_mermaid_blocks", new=renderer),
            patch(
                "pipeline.message_sender.get_mermaid_image_path",
                return_value="/tmp/diagram.png",
            ),
        ):
            result = await sink.send("```mermaid\ngraph TD;\nA-->B;\n```")
        renderer.assert_awaited_once()
        self.assertTrue(result["ok"])
        sent_texts = "".join(
            seg.data.get("text", "")
            for call in sink.adapter.calls
            for seg in call["message"].segments
            if seg.type == "text"
        )
        # 原始代码围栏不应作为文本发出
        self.assertNotIn("graph TD", sent_texts)
        self.assertNotIn("```", sent_texts)

    async def test_unresolvable_meme_tag_not_sent_literally(self):
        sink = _sink()
        with patch(
            "pipeline.message_sender.resolve_meme_tag",
            new=AsyncMock(return_value=(None, None)),
        ):
            result = await sink.send("[表情:不存在的标签]")
        self.assertEqual(result["status"], "send_failed")
        self.assertEqual(sink.adapter.calls, [])


class TestSendReplyTool(unittest.IsolatedAsyncioTestCase):
    async def test_without_sink_returns_not_in_agent_session(self):
        result = json.loads(await SendReplyTool().execute(text="你好"))
        self.assertFalse(result["ok"])
        self.assertIn("not_in_agent_session", result["error"])

    async def test_with_sink_sends_message(self):
        sink = _sink()
        token = set_reply_sink(sink)
        try:
            result = json.loads(await SendReplyTool().execute(text="你好"))
        finally:
            reset_reply_sink(token)
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], "sent")
        self.assertEqual(sink.adapter.calls[0]["target"], "qq:u:123")

    def test_timeout_seconds_declared(self):
        self.assertEqual(SendReplyTool.timeout_seconds, 30.0)


class TestAgentOnlyActive(unittest.TestCase):
    def _cfg(self, **overrides):
        values = {
            "enable_agent_only": True,
            "agent_only_admin_private": True,
            "admin_ids": ["123"],
        }
        values.update(overrides)
        return SimpleNamespace(**values)

    def _ctx(self, *, is_group=False, user_id="qq:u:123"):
        return SimpleNamespace(is_group=is_group, user_id=user_id)

    def test_admin_private_active(self):
        from pipeline.runner import _agent_only_active

        self.assertTrue(_agent_only_active(self._ctx(), self._cfg()))

    def test_non_admin_private_inactive(self):
        from pipeline.runner import _agent_only_active

        self.assertFalse(_agent_only_active(self._ctx(user_id="qq:u:999"), self._cfg()))

    def test_group_inactive(self):
        from pipeline.runner import _agent_only_active

        self.assertFalse(_agent_only_active(self._ctx(is_group=True), self._cfg()))

    def test_disabled_switch_inactive(self):
        from pipeline.runner import _agent_only_active

        self.assertFalse(_agent_only_active(self._ctx(), self._cfg(enable_agent_only=False)))

    def test_full_mode_active_for_private_and_group(self):
        """P3 默认全量：关闭「仅管理员私聊」后私聊与群聊均走 agent-only。"""
        from pipeline.runner import _agent_only_active

        cfg = self._cfg(agent_only_admin_private=False)
        self.assertTrue(_agent_only_active(self._ctx(user_id="qq:u:999"), cfg))
        self.assertTrue(_agent_only_active(self._ctx(is_group=True), cfg))


if __name__ == "__main__":
    unittest.main()
