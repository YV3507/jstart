# tests/core/test_generate_image_tool.py
"""generate_image 工具（core/tools/generate_image.py）单元测试。"""

import base64
import json
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from base.bot_protocol import CAP_SEND_TEXT
from core.tools import generate_image as gen_mod

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"0" * 64
PNG_B64 = base64.b64encode(PNG_BYTES).decode()
IMAGE_PATH = Path("data/generated_images/abcdef123456.png")


def _cfg(**overrides):
    cfg = SimpleNamespace(
        enable_agnes_image=True,
        agnes_api_key="sk-test",
        agnes_base_url="https://api.agnes-ai.com/v1",
        agnes_image_model="agnes-image-2.5-flash",
        agnes_image_size="1K",
        agnes_image_ratio="1:1",
        agnes_image_timeout=180,
        agnes_image_cooldown_seconds=30,
    )
    for key, value in overrides.items():
        setattr(cfg, key, value)
    return cfg


class _FakeResponse:
    def __init__(self, status: int, payload: dict):
        self.status_code = status
        self._payload = payload
        self.text = json.dumps(payload, ensure_ascii=False)

    def json(self) -> dict:
        return self._payload


class _FakeClient:
    def __init__(self, response):
        self.response = response
        self.posts = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def post(self, url, headers=None, json=None):
        self.posts.append({"url": url, "headers": headers, "json": json})
        if isinstance(self.response, BaseException):
            raise self.response
        return self.response


class _FakeSink:
    """模拟 ReplySink：只记录 send_image 调用。"""

    def __init__(self, result=None, exc=None):
        self.adapter = object()
        self.result = (
            {"ok": True, "status": "sent", "message_id": "MSG_1"}
            if result is None
            else result
        )
        self.exc = exc
        self.images = []

    async def send_image(self, image_path, *, description=""):
        self.images.append({"path": image_path, "description": description})
        if self.exc is not None:
            raise self.exc
        return self.result


class TestGenerateImageTool(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        gen_mod._last_generate_at.clear()

    async def _run(
        self,
        cfg,
        response,
        *,
        prompt="一只猫",
        size="",
        ratio="",
        conversation_id="c1",
        sink=_FakeSink,
        save_path=IMAGE_PATH,
    ):
        client = _FakeClient(response)
        actual_sink = _FakeSink() if sink is _FakeSink else sink
        with patch.object(gen_mod, "_get_cfg", return_value=cfg), patch.object(
            gen_mod, "build_async_client", return_value=client
        ), patch.object(
            gen_mod, "get_reply_sink", return_value=actual_sink
        ), patch.object(
            gen_mod, "save_generated_image", return_value=save_path
        ) as save_mock:
            tool = gen_mod.GenerateImageTool()
            result = await tool.execute(
                prompt=prompt, size=size, ratio=ratio, conversation_id=conversation_id,
            )
        return result, client, save_mock, actual_sink

    async def test_disabled_returns_hint(self):
        result, client, _, sink = await self._run(
            _cfg(enable_agnes_image=False), _FakeResponse(200, {})
        )
        self.assertIn("未启用", result)
        self.assertEqual(client.posts, [])
        self.assertEqual(sink.images, [])

    async def test_missing_key_returns_hint(self):
        result, client, _, _ = await self._run(_cfg(agnes_api_key=""), _FakeResponse(200, {}))
        self.assertIn("API Key", result)
        self.assertEqual(client.posts, [])

    async def test_empty_prompt_returns_hint(self):
        result, _, _, _ = await self._run(_cfg(), _FakeResponse(200, {}), prompt="")
        self.assertIn("缺少图片描述", result)

    async def test_no_session_context_returns_hint_without_calling_api(self):
        result, client, save_mock, _ = await self._run(
            _cfg(), _FakeResponse(200, {"data": [{"b64_json": PNG_B64}]}), sink=None,
        )
        self.assertIn("会话上下文", result)
        self.assertEqual(client.posts, [])
        save_mock.assert_not_called()

    async def test_sink_without_adapter_returns_hint(self):
        sink = SimpleNamespace(adapter=None)
        result, client, _, _ = await self._run(
            _cfg(), _FakeResponse(200, {"data": [{"b64_json": PNG_B64}]}), sink=sink,
        )
        self.assertIn("会话上下文", result)
        self.assertEqual(client.posts, [])

    async def test_unsupported_media_protocol_does_not_call_api(self):
        sink = _FakeSink()
        sink.adapter = SimpleNamespace(capabilities=frozenset({CAP_SEND_TEXT}))
        result, client, save_mock, _ = await self._run(
            _cfg(), _FakeResponse(200, {"data": [{"b64_json": PNG_B64}]}), sink=sink,
        )
        self.assertIn("不支持发送图片", result)
        self.assertEqual(client.posts, [])
        save_mock.assert_not_called()

    async def test_success_sends_image_directly_without_tag(self):
        result, client, save_mock, sink = await self._run(
            _cfg(), _FakeResponse(200, {"data": [{"b64_json": PNG_B64}]}),
            prompt="戴围巾的橘猫", size="2K", ratio="16:9",
        )
        self.assertIn("直接发送给用户", result)
        self.assertNotIn("[图片:", result)
        self.assertEqual(len(sink.images), 1)
        self.assertEqual(sink.images[0]["path"], IMAGE_PATH)
        save_mock.assert_called_once()
        self.assertEqual(save_mock.call_args[0][0], PNG_BYTES)
        self.assertEqual(save_mock.call_args[0][1], ".png")
        post = client.posts[0]
        self.assertTrue(post["url"].endswith("/v1/images/generations"))
        self.assertEqual(post["headers"]["Authorization"], "Bearer sk-test")
        self.assertEqual(post["json"]["model"], "agnes-image-2.5-flash")
        self.assertEqual(post["json"]["prompt"], "戴围巾的橘猫")
        self.assertEqual(post["json"]["size"], "2K")
        self.assertEqual(post["json"]["ratio"], "16:9")
        self.assertIs(post["json"]["return_base64"], True)

    async def test_send_failure_returns_friendly_text(self):
        sink = _FakeSink(
            result={"ok": False, "status": "send_failed", "error": "adapter_returned_no_message_id"}
        )
        result, _, save_mock, _ = await self._run(
            _cfg(), _FakeResponse(200, {"data": [{"b64_json": PNG_B64}]}), sink=sink,
        )
        self.assertIn("直接发送失败", result)
        self.assertIn("adapter_returned_no_message_id", result)
        save_mock.assert_called_once()

    async def test_non_retryable_send_failure_does_not_ask_to_retry_later(self):
        sink = _FakeSink(
            result={
                "ok": False,
                "status": "send_failed",
                "retryable": False,
                "error": "passive_reply_quota_exhausted",
                "hint": "同一消息的被动回复次数已达上限，可等待新消息或保持沉默",
            }
        )
        result, _, _, _ = await self._run(
            _cfg(), _FakeResponse(200, {"data": [{"b64_json": PNG_B64}]}), sink=sink,
        )
        self.assertIn("被动回复次数已达上限", result)
        self.assertNotIn("请稍后再试", result)

    async def test_send_exception_returns_friendly_text(self):
        sink = _FakeSink(exc=RuntimeError("boom"))
        result, _, _, _ = await self._run(
            _cfg(), _FakeResponse(200, {"data": [{"b64_json": PNG_B64}]}), sink=sink,
        )
        self.assertIn("直接发送失败", result)

    async def test_save_failure_returns_friendly_text(self):
        client = _FakeClient(_FakeResponse(200, {"data": [{"b64_json": PNG_B64}]}))
        sink = _FakeSink()
        with patch.object(gen_mod, "_get_cfg", return_value=_cfg()), patch.object(
            gen_mod, "build_async_client", return_value=client
        ), patch.object(gen_mod, "get_reply_sink", return_value=sink), patch.object(
            gen_mod, "save_generated_image", side_effect=OSError("disk full")
        ):
            tool = gen_mod.GenerateImageTool()
            result = await tool.execute(prompt="猫", conversation_id="c1")
        self.assertIn("保存失败", result)
        self.assertEqual(sink.images, [])

    async def test_invalid_size_and_ratio_fall_back(self):
        _, client, _, _ = await self._run(
            _cfg(), _FakeResponse(200, {"data": [{"b64_json": PNG_B64}]}),
            size="9K", ratio="5:4",
        )
        self.assertEqual(client.posts[0]["json"]["size"], "1K")
        self.assertEqual(client.posts[0]["json"]["ratio"], "1:1")

    async def test_base_url_with_trailing_slash_does_not_duplicate_v1(self):
        _, client, _, _ = await self._run(
            _cfg(agnes_base_url="https://api.agnes-ai.com/v1/"),
            _FakeResponse(200, {"data": [{"b64_json": PNG_B64}]}),
        )
        self.assertEqual(
            client.posts[0]["url"],
            "https://api.agnes-ai.com/v1/images/generations",
        )

    async def test_401_returns_auth_error(self):
        result, _, _, _ = await self._run(
            _cfg(), _FakeResponse(401, {"error": {"message": "Invalid token"}})
        )
        self.assertIn("鉴权失败", result)

    async def test_429_returns_rate_limit_hint(self):
        result, _, _, _ = await self._run(_cfg(), _FakeResponse(429, {}))
        self.assertIn("频繁", result)

    async def test_non_image_payload_rejected(self):
        bad_b64 = base64.b64encode(b"hello world").decode()
        result, _, save_mock, sink = await self._run(
            _cfg(), _FakeResponse(200, {"data": [{"b64_json": bad_b64}]})
        )
        self.assertIn("不是有效图片", result)
        save_mock.assert_not_called()
        self.assertEqual(sink.images, [])

    async def test_missing_b64_rejected(self):
        result, _, _, _ = await self._run(
            _cfg(), _FakeResponse(200, {"data": [{"url": "https://x/y.png"}]})
        )
        self.assertIn("未返回 Base64", result)

    async def test_cooldown_blocks_second_call(self):
        sink = _FakeSink()
        client = _FakeClient(_FakeResponse(200, {"data": [{"b64_json": PNG_B64}]}))
        with patch.object(gen_mod, "_get_cfg", return_value=_cfg()), patch.object(
            gen_mod, "build_async_client", return_value=client
        ), patch.object(gen_mod, "get_reply_sink", return_value=sink), patch.object(
            gen_mod, "save_generated_image", return_value=IMAGE_PATH
        ):
            tool = gen_mod.GenerateImageTool()
            first = await tool.execute(prompt="猫", conversation_id="c1")
            second = await tool.execute(prompt="狗", conversation_id="c1")
        self.assertIn("直接发送给用户", first)
        self.assertEqual(len(sink.images), 1)
        self.assertIn("太频繁", second)

    async def test_network_error_returns_friendly_text(self):
        result, _, _, _ = await self._run(_cfg(), RuntimeError("boom"))
        self.assertIn("图片生成失败", result)

    async def test_cooldown_cache_prunes_expired_conversations(self):
        sink = _FakeSink()
        client = _FakeClient(_FakeResponse(200, {"data": [{"b64_json": PNG_B64}]}))
        expired_at = time.monotonic() - 1000
        gen_mod._last_generate_at.update(
            {
                f"old-{i}": expired_at
                for i in range(gen_mod._COOLDOWN_CACHE_LIMIT + 1)
            }
        )
        with patch.object(gen_mod, "_get_cfg", return_value=_cfg()), patch.object(
            gen_mod, "build_async_client", return_value=client
        ), patch.object(gen_mod, "get_reply_sink", return_value=sink), patch.object(
            gen_mod, "save_generated_image", return_value=IMAGE_PATH
        ):
            result = await gen_mod.GenerateImageTool().execute(prompt="猫", conversation_id="c1")
        self.assertIn("直接发送给用户", result)
        self.assertNotIn("old-0", gen_mod._last_generate_at)
        self.assertIn("c1", gen_mod._last_generate_at)
