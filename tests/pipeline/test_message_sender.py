#!/usr/bin/env python3
# tests/pipeline/test_message_sender.py
"""
测试消息发送模块 (utils/context/message_sender.py)。

MessageSender 依赖 nonebot，在无 nonebot 环境中通过 sys.modules mock
模拟缺失的模块，然后对核心发送逻辑进行单元测试。

覆盖：
  - 构造与工厂方法
  - send_reply 的段解析流程（纯文本、表情标签、表情包、Emoji 降级）
  - 合并转发逻辑（阈值判断、节点构建、降级）
  - 分段发送逻辑（合并连续文本段、重试）
  - 空回复和空段处理
"""

import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock, AsyncMock
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# ---------------------------------------------------------------------------
# Mock nonebot 及其子模块
# ---------------------------------------------------------------------------

class ActionFailed(Exception):
    """模拟 nonebot.adapters.onebot.v11.exception.ActionFailed。"""

_MOCK_NONEBOT = MagicMock()
_MOCK_ADAPTERS = MagicMock()
_MOCK_ONEBOT = MagicMock()
_MOCK_V11 = MagicMock()

_MOCK_V11.Bot = MagicMock
_MOCK_V11.MessageEvent = MagicMock
_MOCK_V11.GroupMessageEvent = MagicMock
_MOCK_V11.PrivateMessageEvent = MagicMock
_MOCK_V11.Message = MagicMock
_MOCK_V11.MessageSegment = MagicMock()
_MOCK_V11.MessageSegment.image = MagicMock(return_value="image_segment")
_MOCK_V11.MessageSegment.text = MagicMock(side_effect=lambda x: x)
_MOCK_V11.ActionFailed = ActionFailed  # type: ignore[attr-defined]
_MOCK_V11.exception = MagicMock()
_MOCK_V11.exception.ActionFailed = _MOCK_V11.ActionFailed

_MOCK_V11_EXCEPTION = MagicMock()
_MOCK_V11_EXCEPTION.ActionFailed = _MOCK_V11.ActionFailed

_MOCK_ADAPTERS.onebot = _MOCK_ONEBOT
_MOCK_ONEBOT.v11 = _MOCK_V11
_MOCK_NONEBOT.adapters = _MOCK_ADAPTERS
_MOCK_NONEBOT.adapters.onebot.v11 = _MOCK_V11

# tenacity 也可能缺失，一并 mock
_MOCK_TENACITY = MagicMock()
_MOCK_TENACITY.retry = lambda **kw: lambda f: f
_MOCK_TENACITY.stop_after_attempt = lambda n: MagicMock()
_MOCK_TENACITY.wait_exponential = lambda **kw: MagicMock()
_MOCK_TENACITY.retry_if_exception_type = lambda *a: MagicMock()
_MOCK_TENACITY.retry_if_not_exception_type = lambda *a: MagicMock()
_MOCK_TENACITY.before_sleep_log = lambda *a: MagicMock()

_MISSING = {
    "nonebot": _MOCK_NONEBOT,
    "nonebot.adapters": _MOCK_ADAPTERS,
    "nonebot.adapters.onebot": _MOCK_ONEBOT,
    "nonebot.adapters.onebot.v11": _MOCK_V11,
    "nonebot.adapters.onebot.v11.exception": _MOCK_V11_EXCEPTION,
    "tenacity": _MOCK_TENACITY,
}
# 保存并移除已缓存的 nonebot 相关模块和受影响的业务模块
_SAVED_MODULES = {}
for mod_name in list(sys.modules.keys()):
    if mod_name.startswith("nonebot.") or mod_name.startswith("pipeline.message_sender") or mod_name.startswith("pipeline.message_context"):
        _SAVED_MODULES[mod_name] = sys.modules.pop(mod_name)
for mod_name, mod in _MISSING.items():
    _SAVED_MODULES[f"_mock_{mod_name}"] = sys.modules.get(mod_name)
    sys.modules[mod_name] = mod


def tearDownModule():
    """恢复原始模块引用，避免污染其他测试文件"""
    # 清理所有被注入的 mock 模块
    for mod_name in list(sys.modules.keys()):
        if any(mod_name.startswith(p) for p in ("nonebot", "pipeline.message_sender", "pipeline.message_context", "pipeline.parser", "pipeline.security")):
            sys.modules.pop(mod_name, None)
    if "nonebot" in sys.modules:
        sys.modules.pop("nonebot", None)
    for mod_name, saved_mod in _SAVED_MODULES.items():
        if saved_mod is not None:
            sys.modules[mod_name] = saved_mod

from core.config_view import ContextConfig

_MOCK_CTX_CFG = ContextConfig(
    max_message_length=4000,
    forward_threshold=0,
    enable_meme_decision=True,
    parse_cache_size=200,
    parse_cache_ttl=300,
    max_context_length=4000,
    reply_max_depth=3,
    enable_reply_context=True,
    enable_forward_context=False,
)

_MOCK_CTX_CFG_FORWARD = ContextConfig(
    max_message_length=4000,
    forward_threshold=100,
    enable_meme_decision=True,
    parse_cache_size=200,
    parse_cache_ttl=300,
    max_context_length=4000,
    reply_max_depth=3,
    enable_reply_context=True,
    enable_forward_context=False,
)

from pipeline.message_sender import MessageSender


def _make_sender():
    bot = MagicMock()
    bot.self_id = "123456"
    event = MagicMock()
    return MessageSender(
        bot=bot,
        event=event,
        is_group=True,
        group_id=111111,
        user_id=555555,
        message_id=999,
        bot_nickname="测试机器人",
    ), bot, event


class TestMessageSenderConstruction(unittest.TestCase):
    """测试构造与工厂方法"""

    def test_constructs_with_OneBotSendStrategy(self):
        bot = MagicMock()
        bot.self_id = "123456"
        event = MagicMock()
        sender = MessageSender(bot, event, True, 111, 555, 999, "测试机器人")
        from pipeline.message_sender import _OneBotSendStrategy
        self.assertIsInstance(sender._strategy, _OneBotSendStrategy)

    def test_from_base_constructs_with_ProtocolSendStrategy(self):
        bot_adapter = MagicMock()
        bot_adapter.self_id = "123456"
        sender = MessageSender.from_base(
            target_id="111", is_group=True, nickname="测试机器人",
            bot_adapter=bot_adapter, message_id=999,
        )
        from pipeline.message_sender import _ProtocolSendStrategy
        self.assertIsInstance(sender._strategy, _ProtocolSendStrategy)


class TestSendReplyParsing(unittest.IsolatedAsyncioTestCase):
    """测试 send_reply 的段解析逻辑"""

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_plain_text_reply(self, mock_log, mock_cfg):
        sender, _, _ = _make_sender()
        send_func = AsyncMock()

        await sender.send_reply("你好世界", send_func, current_active=1)

        send_func.assert_called_once()

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_empty_reply_skips(self, mock_log, mock_cfg):
        sender, _, _ = _make_sender()
        send_func = AsyncMock()

        await sender.send_reply("", send_func)
        send_func.assert_not_called()

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_whitespace_only_reply_skips(self, mock_log, mock_cfg):
        sender, _, _ = _make_sender()
        send_func = AsyncMock()

        await sender.send_reply("   \n  ", send_func)
        send_func.assert_not_called()


class TestSendReplyWithMeme(unittest.IsolatedAsyncioTestCase):
    """测试包含表情包标签的回复"""

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_meme_tag_resolved_to_image(self, mock_log, mock_cfg):
        sender, _, _ = _make_sender()
        send_func = AsyncMock()

        meme_service = MagicMock()
        meme_service.get_meme_by_tag_fuzzy = AsyncMock(return_value="/data/memes/happy.jpg")
        meme_service.increment_usage = AsyncMock()

        await sender.send_reply("好的[表情:开心]", send_func, meme_service=meme_service)

        meme_service.get_meme_by_tag_fuzzy.assert_called_once_with("开心")
        self.assertGreaterEqual(send_func.call_count, 1)

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_unresolved_meme_uses_emoji_fallback(self, mock_log, mock_cfg):
        sender, _, _ = _make_sender()
        send_func = AsyncMock()

        meme_service = MagicMock()
        meme_service.get_meme_by_tag_fuzzy = AsyncMock(return_value=None)
        meme_service.increment_usage = AsyncMock()

        await sender.send_reply("[表情:开心]", send_func, meme_service=meme_service)

        send_func.assert_called_once()

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_meme_usage_incremented(self, mock_log, mock_cfg):
        sender, _, _ = _make_sender()
        send_func = AsyncMock()

        meme_service = MagicMock()
        meme_service.get_meme_by_tag_fuzzy = AsyncMock(return_value="/data/memes/happy.jpg")
        meme_service.increment_usage = AsyncMock()

        await sender.send_reply("[表情:开心]", send_func, meme_service=meme_service)
        meme_service.increment_usage.assert_called_once_with("/data/memes/happy.jpg")


class TestSendReplyForward(unittest.IsolatedAsyncioTestCase):
    """测试合并转发模式"""

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG_FORWARD)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_forward_sent_for_long_text(self, mock_log, mock_cfg):
        sender, bot, event = _make_sender()
        send_func = AsyncMock()
        long_text = "很长" * 60

        await sender.send_reply(long_text, send_func)

        self.assertTrue(bot.send_forward_msg.called)

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG_FORWARD)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_forward_fallback_to_segments_on_failure(self, mock_log, mock_cfg):
        sender, bot, event = _make_sender()
        send_func = AsyncMock()
        bot.send_forward_msg.side_effect = Exception("API error")

        await sender.send_reply("测试消息" * 30, send_func)

        send_func.assert_called()

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_short_text_no_forward(self, mock_log, mock_cfg):
        sender, bot, event = _make_sender()
        send_func = AsyncMock()

        await sender.send_reply("短消息", send_func)

        self.assertFalse(bot.send_forward_msg.called)
        send_func.assert_called_once()


class TestSendSegments(unittest.IsolatedAsyncioTestCase):
    """测试分段发送的细节逻辑"""

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_adjacent_text_segments_merged(self, mock_log, mock_cfg):
        sender, _, _ = _make_sender()
        send_func = AsyncMock()

        resolved = [
            {"type": "text", "content": "第一段"},
            {"type": "text", "content": "第二段"},
        ]
        await sender._strategy.send_segments(resolved, send_func, is_parallel=False)

        send_func.assert_called_once()

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_send_with_rate_limit_retry(self, mock_log, mock_cfg):
        from nonebot.adapters.onebot.v11.exception import ActionFailed as _AF

        # ActionFailed's __str__ doesn't use .args, so we patch __str__
        rate_limit_error = _AF()
        orig_str, _AF.__str__ = _AF.__str__, lambda self: "每分钟限制"

        sender, _, _ = _make_sender()
        send_func = AsyncMock()

        send_func.side_effect = [rate_limit_error, rate_limit_error, None]

        await sender.send_reply("测试重试", send_func)

        _AF.__str__ = orig_str
        self.assertEqual(send_func.call_count, 3)


class TestSendReplyEdgeCases(unittest.IsolatedAsyncioTestCase):
    """测试边界情况"""

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_newlines_handled_in_text(self, mock_log, mock_cfg):
        sender, _, _ = _make_sender()
        send_func = AsyncMock()

        await sender.send_reply("第一行\n第二行\n第三行", send_func)
        send_func.assert_called_once()

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_multi_segment_mixed_text_and_meme(self, mock_log, mock_cfg):
        sender, bot, _ = _make_sender()
        send_func = AsyncMock()

        meme_service = MagicMock()
        meme_service.get_meme_by_tag_fuzzy = AsyncMock(return_value="/data/memes/test.jpg")
        meme_service.increment_usage = AsyncMock()

        await sender.send_reply(
            "开头[表情:开心]中间[表情:点赞]结尾",
            send_func, meme_service=meme_service,
        )
        self.assertTrue(send_func.called or bot.send_forward_msg.called)



class TestSendMfaceFallback(unittest.IsolatedAsyncioTestCase):
    """测试 mface/表情段发送失败时跳过当前段，继续发送后续内容。"""

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_mface_failure_does_not_block_subsequent_segments(self, mock_log, mock_cfg):
        """mface 段 ActionFailed(非限流) → 跳过该段，后续 text 段正常发送。"""
        from nonebot.adapters.onebot.v11.exception import ActionFailed as _AF

        sender, _, _ = _make_sender()
        send_func = AsyncMock()

        mface_error = _AF()
        # 模拟非限流的 ActionFailed（str(af) 中不包含"每分钟"）
        orig_str, _AF.__str__ = _AF.__str__, lambda self: "mface 参数无效"

        # 两个段：[mface], [text]
        resolved = [
            {"type": "mface", "emoji_package_id": "999", "emoji_id": "999",
             "key": "invalid", "summary": "[无效表情]"},
            {"type": "text", "content": "后续文本"},
        ]
        send_func.side_effect = [mface_error, None]

        await sender._strategy.send_segments(resolved, send_func, is_parallel=False)

        _AF.__str__ = orig_str

        # mface 失败会 break 重试循环, 后续 text 段应正常调用 send_func
        self.assertEqual(send_func.call_count, 2,
                         "mface 段失败后 text 段仍应被发送")

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_mface_failure_rate_limit_still_retries(self, mock_log, mock_cfg):
        """mface 段限流错误应正常重试，不影响原有重试逻辑。"""
        from nonebot.adapters.onebot.v11.exception import ActionFailed as _AF

        sender, _, _ = _make_sender()
        send_func = AsyncMock()

        rate_limit_error = _AF()
        orig_str, _AF.__str__ = _AF.__str__, lambda self: "每分钟限制"

        resolved = [
            {"type": "mface", "emoji_package_id": "1", "emoji_id": "108",
             "key": "开心", "summary": "[开心]"},
        ]
        send_func.side_effect = [rate_limit_error, rate_limit_error, None]

        await sender._strategy.send_segments(resolved, send_func, is_parallel=False)

        _AF.__str__ = orig_str
        self.assertEqual(send_func.call_count, 3, "限流应重试 3 次")

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_face_failure_skips_segment(self, mock_log, mock_cfg):
        """face 段失败也应当跳过，不影响后续段。"""
        from nonebot.adapters.onebot.v11.exception import ActionFailed as _AF

        sender, _, _ = _make_sender()
        send_func = AsyncMock()

        face_error = _AF()
        orig_str, _AF.__str__ = _AF.__str__, lambda self: "face id 无效"

        resolved = [
            {"type": "face", "id": "99999"},
            {"type": "text", "content": "后面的文本"},
        ]
        send_func.side_effect = [face_error, None]

        await sender._strategy.send_segments(resolved, send_func, is_parallel=False)

        _AF.__str__ = orig_str
        self.assertEqual(send_func.call_count, 2,
                         "face 段失败后 text 段仍应被发送")

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_image_failure_skips_segment(self, mock_log, mock_cfg):
        """image 段失败也应当跳过，不影响后续段。"""
        import tempfile
        from pathlib import Path
        from nonebot.adapters.onebot.v11.exception import ActionFailed as _AF

        sender, _, _ = _make_sender()
        send_func = AsyncMock()

        img_error = _AF()
        orig_str, _AF.__str__ = _AF.__str__, lambda self: "图片上传失败"

        # 创建临时图片文件让 read_bytes 通过
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            img_path = f.name
            f.write(b"fake_png_data")
        try:
            resolved = [
                {"type": "image", "content": img_path, "host_path": img_path},
                {"type": "text", "content": "后面的文本"},
            ]
            send_func.side_effect = [img_error, None]

            await sender._strategy.send_segments(resolved, send_func, is_parallel=False)

            _AF.__str__ = orig_str
            self.assertEqual(send_func.call_count, 2,
                             "image 段失败后 text 段仍应被发送")
        finally:
            _AF.__str__ = orig_str
            Path(img_path).unlink(missing_ok=True)

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_all_segments_fail_does_not_crash(self, mock_log, mock_cfg):
        """所有段都失败也不应抛出异常到 handler。"""
        from nonebot.adapters.onebot.v11.exception import ActionFailed as _AF

        sender, _, _ = _make_sender()
        send_func = AsyncMock()

        error = _AF()
        orig_str, _AF.__str__ = _AF.__str__, lambda self: "发送错误"
        send_func.side_effect = error

        resolved = [
            {"type": "mface", "emoji_package_id": "1", "emoji_id": "108",
             "key": "开心", "summary": "[开心]"},
            {"type": "text", "content": "后续文本"},
        ]

        # 不应抛出异常
        try:
            await sender._strategy.send_segments(resolved, send_func, is_parallel=False)
        except Exception:
            self.fail("send_segments 不应向外抛出异常")

        _AF.__str__ = orig_str


class TestSendReplyMermaid(unittest.IsolatedAsyncioTestCase):
    """测试 Mermaid 图片发送（file:// URI + 容器路径映射）"""

    @patch("pipeline.message_sender.get_mermaid_image_path")
    @patch("pipeline.message_sender.get_container_path", side_effect=lambda p: p)
    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_mermaid_tag_resolved_to_image_segment(
        self, mock_log, mock_cfg, mock_container, mock_mermaid,
    ):
        """Mermaid 标签应解析为 image 段，content 为容器映射路径"""
        sender, _, _ = _make_sender()
        send_func = AsyncMock()

        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            img_path = f.name
            f.write(b"fake_png_data")
        try:
            mock_mermaid.return_value = img_path

            # send_reply 内部将 [mermaid:UUID] → [表情:mermaid:UUID]
            await sender.send_reply("图表如下[表情:mermaid:testuuid]", send_func)

            mock_mermaid.assert_called_once_with("testuuid")
            mock_container.assert_called_once()
            arg_path = mock_container.call_args[0][0]
            self.assertEqual(Path(arg_path), Path(img_path).absolute())
        finally:
            Path(img_path).unlink(missing_ok=True)

    @patch("pipeline.message_sender.get_mermaid_image_path")
    @patch("pipeline.message_sender.get_container_path", side_effect=lambda p: p)
    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_mermaid_segment_uses_file_uri(
        self, mock_log, mock_cfg, mock_container, mock_mermaid,
    ):
        """分段发送时 Mermaid 图片通过 send_func 发送"""
        sender, _, _ = _make_sender()
        send_func = AsyncMock()

        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            img_path = f.name
            f.write(b"fake_png_data")
        try:
            mock_mermaid.return_value = img_path

            await sender.send_reply("[表情:mermaid:testuuid]", send_func)

            # send_func 至少被调用一次（发送图片段）
            self.assertGreaterEqual(send_func.call_count, 1)
        finally:
            Path(img_path).unlink(missing_ok=True)

    @patch("pipeline.message_sender.get_mermaid_image_path")
    @patch("pipeline.message_sender.get_container_path", side_effect=lambda p: p)
    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG_FORWARD)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_mermaid_forward_uses_file_uri(
        self, mock_log, mock_cfg, mock_container, mock_mermaid,
    ):
        """合并转发时 Mermaid 图片通过合并转发发送"""
        sender, bot, _ = _make_sender()
        send_func = AsyncMock()

        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            img_path = f.name
            f.write(b"fake_png_data")
        try:
            mock_mermaid.return_value = img_path

            # 长文本触发合并转发 (forward_threshold=100)
            reply = "长文本" * 40 + "[表情:mermaid:testuuid]"
            await sender.send_reply(reply, send_func)

            # 验证合并转发被使用
            self.assertTrue(
                bot.send_forward_msg.called,
                "长文本+Mermaid图片应触发合并转发",
            )
        finally:
            Path(img_path).unlink(missing_ok=True)

    @patch("pipeline.message_sender.get_mermaid_image_path", return_value=None)
    @patch("pipeline.message_sender._find_mermaid_cache_file", return_value=None)
    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_mermaid_cache_miss_falls_back_to_text(
        self, mock_log, mock_cfg, mock_find, mock_mermaid,
    ):
        """Mermaid 缓存未命中 → 降级为文本占位"""
        sender, _, _ = _make_sender()
        send_func = AsyncMock()

        await sender.send_reply("[表情:mermaid:nonexistent]", send_func)

        send_func.assert_called_once()
        called_text = send_func.call_args[0][0]
        # 降级文本中包含 uuid 标识
        self.assertIn("nonexistent", str(called_text))

    @patch("pipeline.message_sender.get_mermaid_image_path")
    @patch("pipeline.message_sender.get_container_path", side_effect=lambda p: p)
    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG_FORWARD)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_mermaid_forward_fallback_to_segments(
        self, mock_log, mock_cfg, mock_container, mock_mermaid,
    ):
        """合并转发中 Mermaid 图片文件不存在应降级为分段发送"""
        sender, bot, _ = _make_sender()
        send_func = AsyncMock()

        # 返回值是一个不存在的路径
        mock_mermaid.return_value = "/nonexistent/path/test.png"

        reply = "长文本" * 40 + "[表情:mermaid:testuuid2]"
        await sender.send_reply(reply, send_func)

        # 图片文件不存在 → 合并转发 return False → 降级
        # 降级后文本内容仍应通过 send_func 发送
        self.assertFalse(
            bot.send_forward_msg.called,
            "图片文件不存在时应降级，不发送合并转发",
        )
        self.assertTrue(
            send_func.called,
            "降级后应走分段发送",
        )


if __name__ == "__main__":
    unittest.main()
