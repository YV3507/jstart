#!/usr/bin/env python3
# tests/base/test_cq_codes.py
"""
CQ 码协议无关层测试。

覆盖：
  - ``parse_cq_codes`` / ``format_cq_code`` / ``segment_to_cq_text`` 基础行为；
  - 未知 CQ 码保留为文本、参数值转义（& [ ] ,）；
  - ``expand_cq_segments`` 按适配器解析字典展开、None/False 丢弃、未知类型保留；
  - 三个适配器的「CQ 码 → 平台原生」解析字典（OneBot 原生段、
    官方 QQBot 丢弃、微信降级为文本）。
"""

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from base.message import (
    CQ_SUPPORTED_TYPES,
    IncomingMessage,
    IncomingSegment,
    OutgoingMessage,
    OutgoingSegment,
    escape_cq_value,
    expand_cq_segments,
    format_cq_code,
    get_cq_native_parsers,
    parse_cq_codes,
    parse_cq_params,
    segment_to_cq_text,
)


class TestParseCqCodes(unittest.TestCase):
    def test_plain_text(self):
        segments = parse_cq_codes("你好呀")
        self.assertEqual(len(segments), 1)
        self.assertEqual(segments[0].type, "text")
        self.assertEqual(segments[0].data["text"], "你好呀")

    def test_empty_text(self):
        self.assertEqual(parse_cq_codes(""), [])

    def test_supported_codes(self):
        text = "[CQ:at,qq=123][CQ:face,id=14][CQ:reply,id=456][CQ:poke,qq=789]"
        segments = parse_cq_codes(text)
        self.assertEqual([s.type for s in segments], ["at", "face", "reply", "poke"])
        self.assertEqual(segments[0].data, {"qq": "123"})
        self.assertEqual(segments[1].data, {"id": "14"})
        self.assertEqual(segments[2].data, {"id": "456"})
        self.assertEqual(segments[3].data, {"qq": "789"})

    def test_mixed_text_and_code(self):
        segments = parse_cq_codes("hi [CQ:at,qq=1] 早安")
        self.assertEqual([s.type for s in segments], ["text", "at", "text"])
        self.assertEqual(segments[0].data["text"], "hi ")
        self.assertEqual(segments[1].data, {"qq": "1"})
        self.assertEqual(segments[2].data["text"], " 早安")

    def test_unknown_code_kept_as_text(self):
        segments = parse_cq_codes("[CQ:image,file=abc.jpg]配图")
        text = "".join(s.data.get("text", "") for s in segments if s.type == "text")
        self.assertIn("[CQ:image,file=abc.jpg]", text)
        self.assertIn("配图", text)

    def test_case_insensitive_type(self):
        segments = parse_cq_codes("[CQ:AT,qq=5]")
        self.assertEqual(segments[0].type, "at")

    def test_supported_types_constant(self):
        self.assertEqual(CQ_SUPPORTED_TYPES, frozenset({"at", "face", "reply", "poke"}))


class TestCqEscaping(unittest.TestCase):
    def test_escape_and_parse_roundtrip(self):
        raw = "a[b],c&d"
        escaped = escape_cq_value(raw)
        self.assertEqual(escaped, "a&#91;b&#93;&#44;c&amp;d")
        code = format_cq_code("at", {"qq": raw, "name": "x"})
        self.assertIn("qq=a&#91;b&#93;&#44;c&amp;d", code)
        segments = parse_cq_codes(code)
        self.assertEqual(segments[0].data["qq"], raw)
        self.assertEqual(segments[0].data["name"], "x")

    def test_parse_params_ignores_invalid_parts(self):
        self.assertEqual(parse_cq_params(",a=1,bad,b=2"), {"a": "1", "b": "2"})

    def test_format_skips_empty_values(self):
        self.assertEqual(format_cq_code("at", {"qq": "1", "name": ""}), "[CQ:at,qq=1]")


class TestSegmentToCqText(unittest.TestCase):
    def test_text_segment(self):
        self.assertEqual(
            segment_to_cq_text(IncomingSegment("text", {"text": "abc"})), "abc"
        )

    def test_at_segment(self):
        code = segment_to_cq_text(IncomingSegment("at", {"qq": "42"}))
        self.assertEqual(code, "[CQ:at,qq=42]")

    def test_unsupported_segment_returns_empty(self):
        self.assertEqual(segment_to_cq_text(IncomingSegment("image", {"file": "a"})), "")


class TestExpandCqSegments(unittest.TestCase):
    def test_parsers_replace_drop_and_keep(self):
        parsers = {
            "at": lambda data: OutgoingSegment.at(data.get("qq") or "all"),
            "poke": lambda _data: None,
            "face": lambda data: f"[face:{data.get('id')}]",
        }
        message = OutgoingMessage(
            [OutgoingSegment.text("hi [CQ:at,qq=1][CQ:poke,qq=2][CQ:face,id=3] 早安")]
        )
        expanded = expand_cq_segments(message.segments, parsers)
        self.assertEqual([s.type for s in expanded], ["text", "at", "text", "text"])
        self.assertEqual(expanded[0].data["text"], "hi ")
        self.assertEqual(expanded[1].data["qq"], "1")
        self.assertEqual(expanded[2].data["text"], "[face:3]")
        self.assertEqual(expanded[3].data["text"], " 早安")

    def test_unknown_cq_type_kept_as_text(self):
        expanded = expand_cq_segments(
            [OutgoingSegment.text("[CQ:at,qq=1][CQ:image,file=x]")],
            {"at": lambda data: OutgoingSegment.at(data.get("qq") or "all")},
        )
        types = [s.type for s in expanded]
        self.assertEqual(types, ["at", "text"])
        self.assertEqual(expanded[1].data["text"], "[CQ:image,file=x]")

    def test_non_text_segments_pass_through(self):
        segment = OutgoingSegment.at("1")
        expanded = expand_cq_segments([segment], {})
        self.assertIs(expanded[0], segment)


class TestGetCqNativeParsers(unittest.TestCase):
    def test_missing_attribute_returns_empty_dict(self):
        class _Plain:
            pass

        self.assertEqual(get_cq_native_parsers(_Plain()), {})

    def test_dict_attribute_returned(self):
        parsers = {"at": lambda data: data}

        class _Adapter:
            cq_native_parsers = parsers

        self.assertIs(get_cq_native_parsers(_Adapter()), parsers)


class TestNativeParsersPerAdapter(unittest.TestCase):
    def test_onebot_converts_cq_at_to_native_segment(self):
        from adapters.onebot_v11.message import outgoing_to_onebot

        result = outgoing_to_onebot(OutgoingMessage.text("[CQ:at,qq=123]你好"))
        self.assertEqual(result[0].type, "at")
        self.assertEqual(int(result[0].data["qq"]), 123)
        self.assertEqual(result[1].type, "text")
        self.assertEqual(result[1].data["text"], "你好")

    def test_qqbot_drops_cq_at(self):
        from adapters.qqbot.message import outgoing_message_to_text

        text = outgoing_message_to_text(OutgoingMessage.text("[CQ:at,qq=123]你好"))
        self.assertEqual(text, "你好")

    def test_wechat_degrades_cq_at(self):
        from adapters.wechat.message import onebot_message_to_text

        text = onebot_message_to_text(OutgoingMessage.text("[CQ:at,qq=123]你好"))
        self.assertEqual(text, "[@123]你好")

    def test_incoming_message_from_cq_text(self):
        message = IncomingMessage.from_cq_text("[CQ:reply,id=9]原消息")
        self.assertEqual([s.type for s in message.segments], ["reply", "text"])
        self.assertEqual(message.get_plaintext(), "原消息")


if __name__ == "__main__":
    unittest.main()
