# tests/pipeline/test_runner_agent_only.py
"""agent-only 路径：模型漏调 send_reply 时的兜底直发。

背景：部分工具调用能力弱的模型会直接输出正文而不调用 send_reply，
导致「模型明明说话了，用户却收不到」。兜底逻辑把最终文本交回 ReplySink
发送（仍走审核/配额/拟人延迟），并写入 reply_fallback 追踪事件。
"""

import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from pipeline.runner import _agent_only_fallback_text, _run_agent_only
from utils.media import generated_images as generated_mod


@pytest.fixture(autouse=True)
def _fast_send_plumbing(monkeypatch):
    """跳过真实发送限流与退避睡眠，保持单元测试快速、确定。"""
    monkeypatch.setattr(
        "pipeline.message_sender.wait_for_send_capacity", AsyncMock()
    )
    monkeypatch.setattr("pipeline.message_sender.asyncio.sleep", AsyncMock())


class _FakeTrace:
    """最小化 trace 替身，记录事件顺序。"""

    def __init__(self):
        self.events = []
        self.finished = None

    def event(self, kind, **fields):
        self.events.append((kind, fields))

    def reply(self, **fields):
        self.events.append(("reply", fields))

    def finish(self, **fields):
        self.finished = fields
        self.events.append(("finish", fields))


class _FakeAdapter:
    """最小适配器：记录 send_message 调用。"""

    def __init__(self):
        self.self_id = "qqbot:bot"
        self.sent = []

    async def send_message(self, target, message, is_group=False, reply_to=None):
        self.sent.append(
            {
                "target": target,
                "message": message,
                "is_group": is_group,
                "reply_to": reply_to,
            }
        )
        return f"MSG_{len(self.sent)}"


def _make_cfg(**overrides):
    values = {
        "enable_agent_only": True,
        "agent_only_admin_private": True,
        "admin_ids": ["qqbot:u:USER"],
        "enable_output_audit": False,
        "output_audit_fail_message": "",
        "human_pacing_enabled": False,
        "typing_indicator_enabled": False,
        "audit_fail_open_threshold": 3,
        "agent_passive_reply_window_seconds": 300,
        "agent_passive_reply_max_per_message": 5,
        "agent_only_fallback_send": True,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _make_ctx(adapter, reply_text, pending=None):
    pending = (
        pending
        if pending is not None
        else [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": reply_text},
        ]
    )

    async def generate_reply(use_agent, complexity, effort, send_func=None):
        return reply_text, pending

    async def store_memories(text):
        return None

    return SimpleNamespace(
        conversation_id="private_qqbot:u:USER",
        user_id="qqbot:u:USER",
        user_name="星",
        is_group=False,
        group_id=None,
        message_id="m1",
        raw_text="hi",
        base_bot=adapter,
        bot_nickname="",
        audit_service=None,
        _cfg=SimpleNamespace(enable_output_audit=False),
        generate_reply=generate_reply,
        store_memories=store_memories,
    )


class TestAgentOnlyFallbackText(unittest.TestCase):
    """纯函数：兜底文本清洗。"""

    def test_keeps_meme_tags_for_rich_pipeline(self):
        text = _agent_only_fallback_text("叽！在呢～[表情:探头]")
        self.assertEqual(text, "叽！在呢～[表情:探头]")

    def test_empty_when_no_content(self):
        self.assertEqual(_agent_only_fallback_text(""), "")
        self.assertEqual(_agent_only_fallback_text("   "), "")

    def test_keeps_plain_text(self):
        self.assertEqual(_agent_only_fallback_text("  普通回复 "), "普通回复")


class TestRunAgentOnlyFallback(unittest.IsolatedAsyncioTestCase):
    """集成：模型未调工具时 runner 兜底发送。"""

    async def _run(self, ctx, cfg, trace, commit):
        with (
            patch("core.agent_trace.create_agent_trace", return_value=trace),
            patch("pipeline.runner.commit_agent_history", commit),
        ):
            return await _run_agent_only(
                ctx,
                cfg,
                send_func=None,
                finish_func=None,
                log_prefix="test ",
                effort="low",
                complexity=0,
            )

    async def test_fallback_sends_final_text(self):
        trace = _FakeTrace()
        commit = AsyncMock()
        adapter = _FakeAdapter()
        ctx = _make_ctx(adapter, "叽！在呢～[表情:探头]")

        ok = await self._run(ctx, _make_cfg(), trace, commit)
        await asyncio.sleep(0)

        self.assertTrue(ok)
        self.assertEqual(len(adapter.sent), 1)
        sent_text = adapter.sent[0]["message"].segments[0].data["text"]
        self.assertTrue(sent_text.startswith("叽！在呢～"))
        self.assertTrue(any(kind == "reply_fallback" for kind, _ in trace.events))
        self.assertEqual(trace.finished["status"], "replied")
        commit.assert_awaited_once()

    async def test_fallback_keeps_meme_tag_for_image_resolution(self):
        """兜底正文保留表情标签，交由富回复管线解析成本地表情包图片。"""

        class _FakeMemeService:
            async def get_meme_by_tag_fuzzy(self, tag):
                self.last_tag = tag
                return "data/memes/images/probe.jpg"

        meme_service = _FakeMemeService()
        trace = _FakeTrace()
        adapter = _FakeAdapter()
        ctx = _make_ctx(adapter, "叽！在呢～[表情:思考]")

        with patch(
            "base.service_registry.Services.meme",
            return_value=meme_service,
        ):
            ok = await self._run(ctx, _make_cfg(), trace, AsyncMock())

        self.assertTrue(ok)
        self.assertEqual(meme_service.last_tag, "思考")
        segments = [
            seg
            for entry in adapter.sent
            for seg in entry["message"].segments
            if getattr(seg, "data", None) and "host_path" in seg.data
        ]
        self.assertTrue(segments, "表情标签应解析为图片段发送")

    async def test_empty_final_text_stays_silent(self):
        trace = _FakeTrace()
        adapter = _FakeAdapter()
        ctx = _make_ctx(adapter, "", pending=None)

        ok = await self._run(ctx, _make_cfg(), trace, AsyncMock())

        self.assertFalse(ok)
        self.assertEqual(adapter.sent, [])
        self.assertEqual(trace.finished["status"], "silent")

    async def test_fallback_disabled_stays_silent(self):
        trace = _FakeTrace()
        adapter = _FakeAdapter()
        ctx = _make_ctx(adapter, "有话说但没调工具")

        ok = await self._run(
            ctx, _make_cfg(agent_only_fallback_send=False), trace, AsyncMock()
        )

        self.assertFalse(ok)
        self.assertEqual(adapter.sent, [])
        self.assertEqual(trace.finished["status"], "silent")

    async def test_fallback_sends_text_after_direct_image(self):
        """图片先直发成功时，仍应允许模型最终文本通过兜底发送并进入历史。"""
        trace = _FakeTrace()
        commit = AsyncMock()
        adapter = _FakeAdapter()
        pending = [
            {"role": "user", "content": "画一只猫"},
            {"role": "assistant", "content": "原占位文本"},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "cat.png"
            image.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 16)

            async def generate_reply(use_agent, complexity, effort, send_func=None):
                from core.reply_sink import get_reply_sink

                sink = get_reply_sink()
                await sink.send_image(image, description="[图片] 猫")
                return "这是配文", pending

            ctx = _make_ctx(adapter, "这是配文", pending=pending)
            ctx.generate_reply = generate_reply
            with (
                patch.object(generated_mod, "_BASE_DIR", Path(tmp)),
                patch(
                    "utils.text.meme_utils.get_container_path",
                    return_value=Path("/container/cat.png"),
                ),
            ):
                ok = await self._run(ctx, _make_cfg(), trace, commit)
        await asyncio.sleep(0)

        self.assertTrue(ok)
        self.assertEqual(len(adapter.sent), 2)
        self.assertEqual(adapter.sent[0]["message"].segments[0].type, "image")
        text = "".join(
            str(seg.data.get("text") or "")
            for seg in adapter.sent[1]["message"].segments
            if seg.type == "text"
        )
        self.assertEqual(text, "这是配文")
        commit.assert_awaited_once()
        history = commit.call_args.args[1]
        self.assertEqual(history[-1]["content"], "这是配文")
        self.assertEqual(trace.finished["status"], "replied")
        self.assertTrue(any(kind == "reply_fallback" for kind, _ in trace.events))


if __name__ == "__main__":
    unittest.main()
