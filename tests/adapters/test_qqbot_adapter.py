#!/usr/bin/env python3
# tests/adapters/test_qqbot_adapter.py
"""
官方 QQ Bot 适配器单元测试（离线）。

覆盖：
  - 事件转换（C2C / 群 @）与命名空间身份映射；
  - access_token 单飞缓存与失败路径（httpx.MockTransport）；
  - OpenAPI 调用（鉴权头、业务错误码）；
  - 发送载荷构造与纯文本降级；
  - QQBotAdapter 发送、能力声明与不支持能力的兜底。
"""

import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from adapters.qqbot import (
    QQBotAdapter,
    QQBotAPI,
    QQBotAPIError,
    QQBotAuthError,
    QQBotEventError,
    QQBotProtocolAdapter,
    TokenManager,
    build_media_payload,
    build_reference,
    build_text_payload,
    convert_message_event,
    outgoing_message_to_text,
)
from adapters.qqbot.message import first_media_segment, first_media_url
from base.bot_protocol import (
    CAP_SEND_MEDIA,
    CAP_SEND_REPLY,
    CAP_SEND_TEXT,
)
from base.identity import make_group_id, make_user_id
from base.message import OutgoingMessage, OutgoingSegment

USER_OPENID = "TEST_USER_OPENID_0000000000000000000001"
GROUP_OPENID = "TEST_GROUP_OPENID_00000000000000000001"

C2C_EVENT = {
    "t": "C2C_MESSAGE_CREATE",
    "d": {
        "id": "EVT_C2C_1",
        "content": "叽",
        "message_type": 0,
        "author": {"user_openid": USER_OPENID, "username": ""},
        "message_scene": {"ext": ["msg_idx=REFIDX_abc"]},
    },
}

GROUP_EVENT = {
    "t": "GROUP_AT_MESSAGE_CREATE",
    "d": {
        "id": "EVT_GROUP_1",
        "content": " 测试",
        "message_type": 0,
        "group_openid": GROUP_OPENID,
        "group_id": GROUP_OPENID,
        "author": {"member_openid": USER_OPENID, "username": "星"},
        "message_scene": {
            "ext": ["msg_idx=REFIDX_g", "auth_token=AUTH_TOKEN"],
        },
    },
}


def _cfg(**overrides):
    values = {
        "qqbot_app_id": "1000000000",
        "qqbot_app_secret": "secret",
        "qqbot_api_base": "https://api.bot.qq.com",
        "qqbot_active_messages": True,
        "qqbot_media_enable": False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class FakeAPI:
    """记录调用的假 OpenAPI 客户端。"""

    def __init__(self, response=None):
        self.response = response or {"id": "MSG_ID", "timestamp": "now"}
        self.calls = []

    async def send_c2c_message(self, openid, payload):
        self.calls.append(("c2c", openid, payload))
        return self.response

    async def send_group_message(self, openid, payload):
        self.calls.append(("group", openid, payload))
        return self.response

    async def upload_c2c_media(self, openid, url, *, file_type=1):
        self.calls.append(("upload_c2c", openid, url))
        return {"file_info": "FILE_INFO_C2C", "file_uuid": "u", "ttl": 86400}

    async def upload_group_media(self, openid, url, *, file_type=1):
        self.calls.append(("upload_group", openid, url))
        return {"file_info": "FILE_INFO_GROUP", "ttl": 86400}


class TestEventConversion(unittest.TestCase):
    """事件 → MessageEvent 的字段映射。"""

    def test_c2c_event(self):
        event = convert_message_event(C2C_EVENT)
        self.assertEqual(event.message_id, "EVT_C2C_1")
        self.assertEqual(event.user_id, make_user_id("qqbot", USER_OPENID))
        self.assertEqual(event.self_id, "qqbot:bot")
        self.assertFalse(event.is_group)
        self.assertIsNone(event.group_id)
        self.assertEqual(event.raw_text, "叽")
        self.assertEqual(event.message.get_plaintext(), "叽")
        self.assertEqual(event.extra["msg_idx"], "REFIDX_abc")

    def test_group_at_event(self):
        event = convert_message_event(GROUP_EVENT)
        self.assertTrue(event.is_group)
        self.assertEqual(event.user_id, make_user_id("qqbot", USER_OPENID))
        self.assertEqual(event.group_id, make_group_id("qqbot", GROUP_OPENID))
        self.assertEqual(event.raw_text, " 测试")
        self.assertEqual(event.user_name, "星")
        self.assertEqual(event.extra["auth_token"], "AUTH_TOKEN")
        self.assertEqual(
            event.extra["qqbot_group_openid"], GROUP_OPENID
        )

    def test_group_at_event_marks_at_self(self):
        """默认模式：GROUP_AT_MESSAGE_CREATE 本身即代表 @ 了机器人。"""
        event = convert_message_event(GROUP_EVENT)
        self.assertTrue(event.extra["at_self"])
        self.assertTrue(event.is_mentioned())

    def test_group_full_mode_bot_mention_marks_at_self(self):
        """全量模式：mentions 里 bot=True 的成员即机器人自身。"""
        payload = {
            "t": "GROUP_MESSAGE_CREATE",
            "d": {
                "id": "EVT_FULL_1",
                "content": "<@BOT_OPENID_0000000000000000000> 你好",
                "message_type": 0,
                "group_openid": GROUP_OPENID,
                "author": {"member_openid": USER_OPENID, "username": "星"},
                "mentions": [
                    {
                        "member_openid": "BOT_OPENID_0000000000000000000",
                        "username": "小叽",
                        "bot": True,
                    }
                ],
                "message_scene": {"ext": ["msg_idx=REFIDX_full"]},
            },
        }
        event = convert_message_event(payload)
        self.assertTrue(event.extra["at_self"])
        self.assertTrue(event.is_mentioned())

    def test_group_full_mode_mention_all_marks_at_self(self):
        payload = {
            "t": "GROUP_MESSAGE_CREATE",
            "d": {
                "id": "EVT_FULL_ALL",
                "content": "<@all> 集合",
                "message_type": 0,
                "group_openid": GROUP_OPENID,
                "author": {"member_openid": USER_OPENID, "username": "星"},
                "message_scene": {"ext": ["msg_idx=REFIDX_all"]},
            },
        }
        event = convert_message_event(payload)
        self.assertTrue(event.extra["at_self"])
        self.assertIn("at", [seg.type for seg in event.message.segments])

    def test_group_full_mode_mention_other_user_not_at_self(self):
        payload = {
            "t": "GROUP_MESSAGE_CREATE",
            "d": {
                "id": "EVT_FULL_2",
                "content": "<@OTHER_OPENID_000000000000000000> 你看",
                "message_type": 0,
                "group_openid": GROUP_OPENID,
                "author": {"member_openid": USER_OPENID, "username": "星"},
                "mentions": [
                    {
                        "member_openid": "OTHER_OPENID_000000000000000000",
                        "username": "Quaner",
                        "bot": False,
                    }
                ],
                "message_scene": {"ext": ["msg_idx=REFIDX_other"]},
            },
        }
        event = convert_message_event(payload)
        self.assertFalse(event.extra["at_self"])
        self.assertFalse(event.is_mentioned())

    def test_quote_event_embeds_reply_content(self):
        payload = {
            "t": "C2C_MESSAGE_CREATE",
            "d": {
                "id": "EVT_QUOTE_1",
                "content": "这句是什么意思",
                "message_type": 103,
                "author": {"user_openid": USER_OPENID, "username": ""},
                "message_scene": {
                    "ext": [
                        "msg_idx=REFIDX_new",
                        "ref_msg_idx=REFIDX_old",
                    ]
                },
                "msg_elements": [
                    {
                        "content": "之前说过的话",
                        "message_type": 103,
                        "msg_idx": "REFIDX_old",
                    }
                ],
            },
        }
        event = convert_message_event(payload)
        segments = event.message.segments
        self.assertEqual(segments[0].type, "reply")
        self.assertEqual(segments[0].data["id"], "REFIDX_old")
        self.assertIn("之前说过的话", segments[0].data["content"])
        self.assertEqual(event.message.get_plaintext(), "这句是什么意思")

    def test_plain_event_has_no_reply_segment(self):
        event = convert_message_event(C2C_EVENT)
        self.assertEqual([seg.type for seg in event.message.segments], ["text"])

    def test_bare_payload_without_wrapper(self):
        event = convert_message_event(C2C_EVENT["d"])
        self.assertEqual(event.message_id, "EVT_C2C_1")

    def test_missing_id_raises(self):
        payload = {"t": "C2C_MESSAGE_CREATE", "d": {"author": {"user_openid": "x"}}}
        with self.assertRaises(QQBotEventError):
            convert_message_event(payload)

    def test_missing_openid_raises(self):
        payload = {"t": "C2C_MESSAGE_CREATE", "d": {"id": "1", "author": {}}}
        with self.assertRaises(QQBotEventError):
            convert_message_event(payload)


class TestTokenManager(unittest.TestCase):
    """access_token 缓存、单飞与失败路径。"""

    def _client(self, handler):
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    def test_cached_token_single_request(self):
        counter = {"n": 0}

        def handler(request):
            counter["n"] += 1
            return httpx.Response(
                200,
                json={"access_token": "tok1", "expires_in": 7200},
            )

        manager = TokenManager("app", "secret", "https://api.bot.qq.com",
                               client=self._client(handler))
        token1 = asyncio.run(manager.get_token())
        token2 = asyncio.run(manager.get_token())
        self.assertEqual(token1, "tok1")
        self.assertEqual(token2, "tok1")
        self.assertEqual(counter["n"], 1)

    def test_invalidate_forces_refresh(self):
        counter = {"n": 0}

        def handler(request):
            counter["n"] += 1
            return httpx.Response(
                200,
                json={"access_token": f"tok{counter['n']}", "expires_in": 7200},
            )

        manager = TokenManager("app", "secret", "https://api.bot.qq.com",
                               client=self._client(handler))
        asyncio.run(manager.get_token())
        asyncio.run(manager.invalidate())
        self.assertEqual(asyncio.run(manager.get_token()), "tok2")
        self.assertEqual(counter["n"], 2)

    def test_error_without_token(self):
        def handler(request):
            return httpx.Response(200, json={"code": 100016, "message": "bad"})

        manager = TokenManager("app", "secret", "https://api.bot.qq.com",
                               client=self._client(handler))
        with self.assertRaises(QQBotAuthError):
            asyncio.run(manager.get_token())


class TestOpenAPI(unittest.TestCase):
    """OpenAPI 封装：鉴权头、业务错误、路径。"""

    def _api(self, responder):
        def handler(request):
            if request.url.path.endswith("/app/getAppAccessToken"):
                return httpx.Response(
                    200, json={"access_token": "tok1", "expires_in": 7200}
                )
            return responder(request)

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        manager = TokenManager(
            "app", "secret", "https://api.bot.qq.com",
            client=client,
        )
        return QQBotAPI(manager, api_base="https://api.bot.qq.com", client=client)

    def test_bearer_header_and_path(self):
        seen = {}

        def responder(request):
            seen["auth"] = request.headers.get("Authorization")
            seen["path"] = request.url.path
            return httpx.Response(200, json={"id": "MID", "timestamp": "t"})

        api = self._api(responder)
        result = asyncio.run(
            api.send_c2c_message(USER_OPENID, {"content": "hi", "msg_type": 0})
        )
        self.assertEqual(result["id"], "MID")
        self.assertEqual(seen["auth"], "QQBot tok1")
        self.assertEqual(seen["path"], f"/v2/users/{USER_OPENID}/messages")

    def test_send_c2c_input_notify_payload(self):
        import json

        seen = {}

        def responder(request):
            seen["body"] = json.loads(request.content.decode())
            return httpx.Response(200, json={"id": "MID"})

        api = self._api(responder)
        asyncio.run(api.send_c2c_input_notify(USER_OPENID, seconds=3))
        self.assertEqual(seen["body"]["msg_type"], 6)
        self.assertEqual(
            seen["body"]["input_notify"],
            {"input_type": 1, "input_second": 3},
        )

    def test_business_error_code(self):
        def responder(request):
            return httpx.Response(
                200,
                json={"err_code": 40034005, "message": "回复消息msg_id已过期",
                      "trace_id": "trace"},
            )

        api = self._api(responder)
        with self.assertRaises(QQBotAPIError) as ctx:
            asyncio.run(api.send_c2c_message(USER_OPENID, {"content": "x"}))
        self.assertEqual(ctx.exception.err_code, 40034005)
        self.assertEqual(ctx.exception.trace_id, "trace")

    def test_http_error(self):
        def responder(request):
            return httpx.Response(500, text="boom")

        api = self._api(responder)
        with self.assertRaises(QQBotAPIError) as ctx:
            asyncio.run(api.get_self())
        self.assertEqual(ctx.exception.status, 500)


class TestMessageBuilders(unittest.TestCase):
    """发送载荷与纯文本降级。"""

    def test_text_payload_passive(self):
        payload = build_text_payload("hi", msg_id="EVT", msg_seq=2)
        self.assertEqual(payload, {"content": "hi", "msg_type": 0,
                                   "msg_id": "EVT", "msg_seq": 2})

    def test_text_payload_active_and_reference(self):
        payload = build_text_payload(
            "hi", reference=build_reference("REFIDX_x"), is_wakeup=True
        )
        self.assertNotIn("msg_id", payload)
        self.assertEqual(payload["message_reference"], {"message_id": "REFIDX_x"})
        self.assertTrue(payload["is_wakeup"])

    def test_text_payload_empty_raises(self):
        with self.assertRaises(ValueError):
            build_text_payload("   ")

    def test_media_payload(self):
        payload = build_media_payload("FILE_INFO", msg_id="EVT")
        self.assertEqual(payload["msg_type"], 7)
        self.assertEqual(payload["media"], {"file_info": "FILE_INFO"})
        self.assertEqual(payload["msg_id"], "EVT")

    def test_outgoing_message_to_text(self):
        message = OutgoingMessage(segments=[
            OutgoingSegment.text("hi"),
            OutgoingSegment.at("qqbot:u:abc"),
            OutgoingSegment.image("https://example.com/a.png"),
        ])
        self.assertEqual(outgoing_message_to_text(message), "hi[图片]")
        self.assertEqual(
            first_media_url(message), "https://example.com/a.png"
        )

    def test_mface_degrades_to_summary_text(self):
        message = OutgoingMessage(
            segments=[
                OutgoingSegment(
                    type="mface",
                    data={"summary": "[开心]", "emoji_id": "1"},
                ),
                OutgoingSegment(type="face", data={"id": "14"}),
            ]
        )
        self.assertEqual(outgoing_message_to_text(message), "[开心][表情]")

    def test_outgoing_message_to_text_can_drop_media_placeholders(self):
        """富媒体降级兜底时不能把 “[图片]”“[表情]” 当正文发给用户。"""
        message = OutgoingMessage(segments=[
            OutgoingSegment.text("hi"),
            OutgoingSegment.image("https://example.com/a.png"),
            OutgoingSegment(type="face", data={"id": "14"}),
            OutgoingSegment(
                type="mface", data={"summary": "[开心]", "emoji_id": "1"}
            ),
        ])
        self.assertEqual(
            outgoing_message_to_text(message), "hi[图片][表情][开心]"
        )
        self.assertEqual(
            outgoing_message_to_text(
                message, include_media_placeholders=False
            ),
            "hi",
        )

    def test_local_path_counts_as_media(self):
        message = OutgoingMessage(
            segments=[OutgoingSegment.image("data/memes/x.gif")]
        )
        self.assertEqual(
            first_media_segment(message), ("data/memes/x.gif", 1)
        )

    def test_host_path_preferred_over_container_path(self):
        message = OutgoingMessage(
            segments=[
                OutgoingSegment(
                    type="image",
                    data={
                        "file": "/host/jstart/data/memes/x.png",
                        "host_path": "/home/u/jstart/data/memes/x.png",
                    },
                )
            ]
        )
        self.assertEqual(
            first_media_segment(message),
            ("/home/u/jstart/data/memes/x.png", 1),
        )


class TestQQBotAdapter(unittest.TestCase):
    """BotProtocol 发送侧与能力声明。"""

    def test_send_c2c_passive(self):
        api = FakeAPI()
        adapter = QQBotAdapter(_cfg(), api=api)
        message = OutgoingMessage.text("hello")
        msg_id = asyncio.run(adapter.send_message(
            make_user_id("qqbot", USER_OPENID), message, is_group=False,
            reply_to="EVT_C2C_1",
        ))
        self.assertEqual(msg_id, "MSG_ID")
        self.assertEqual(api.calls[0][0], "c2c")
        self.assertEqual(api.calls[0][1], USER_OPENID)
        self.assertEqual(api.calls[0][2]["msg_id"], "EVT_C2C_1")
        self.assertEqual(api.calls[0][2]["content"], "hello")

    def test_send_group(self):
        api = FakeAPI()
        adapter = QQBotAdapter(_cfg(), api=api)
        asyncio.run(adapter.send_message(
            make_group_id("qqbot", GROUP_OPENID),
            OutgoingMessage.text("hi"), is_group=True, reply_to="EVT_G",
        ))
        self.assertEqual(api.calls[0][0], "group")
        self.assertEqual(api.calls[0][1], GROUP_OPENID)

    def test_active_message_disabled_raises(self):
        adapter = QQBotAdapter(_cfg(qqbot_active_messages=False), api=FakeAPI())
        with self.assertRaises(QQBotAPIError):
            asyncio.run(adapter.send_message(
                make_user_id("qqbot", USER_OPENID),
                OutgoingMessage.text("hi"),
            ))

    def test_media_upload_when_enabled(self):
        api = FakeAPI()
        adapter = QQBotAdapter(_cfg(qqbot_media_enable=True), api=api)
        asyncio.run(adapter.send_message(
            make_user_id("qqbot", USER_OPENID),
            OutgoingMessage(segments=[
                OutgoingSegment.image("https://example.com/a.png"),
            ]),
            reply_to="EVT",
        ))
        self.assertEqual(api.calls[0][0], "upload_c2c")
        self.assertEqual(api.calls[1][0], "c2c")
        self.assertEqual(api.calls[1][2]["msg_type"], 7)

    def test_capabilities_and_identity(self):
        adapter = QQBotAdapter(_cfg(qqbot_media_enable=False), api=FakeAPI())
        self.assertEqual(adapter.self_id, "qqbot:bot")
        self.assertIn(CAP_SEND_TEXT, adapter.capabilities)
        self.assertIn(CAP_SEND_REPLY, adapter.capabilities)
        self.assertNotIn(CAP_SEND_MEDIA, adapter.capabilities)
        self.assertIsNone(asyncio.run(adapter.get_message("1")))
        self.assertIsNone(asyncio.run(adapter.get_forward_message("1")))
        self.assertFalse(asyncio.run(adapter.send_poke("qqbot:u:x", "x")))


class TestProtocolAdapter(unittest.TestCase):
    """ProtocolAdapter 注册层。"""

    def test_convert_message_event(self):
        adapter = QQBotProtocolAdapter()
        event = adapter.convert_message_event(C2C_EVENT, "qqbot:bot")
        self.assertEqual(event.user_id, make_user_id("qqbot", USER_OPENID))
        self.assertEqual(adapter.platform, "qqbot")
        self.assertEqual(adapter.bot_id, "qqbot:bot")

    def test_convert_notice_event_returns_none(self):
        adapter = QQBotProtocolAdapter()
        self.assertIsNone(adapter.convert_notice_event({}, "qqbot:bot"))


if __name__ == "__main__":
    unittest.main()
