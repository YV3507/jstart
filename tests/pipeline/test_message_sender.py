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
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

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
    parse_cache_size=200,
    parse_cache_ttl=300,
    max_context_length=4000,
    reply_max_depth=3,
    enable_reply_context=True,
    enable_forward_context=False,
)

# 替换全局发送限流器为无操作函数，避免每个发送前阻塞 10 秒导致总超时
# 注意：必须使用普通 async 函数而非 AsyncMock，否则 conftest 的 _clean_nonebot_cache
# 会在每个测试前扫描到模块 vars 中的 Mock 类型值，将 pipeline.message_sender 从
# sys.modules 中驱逐，导致 @patch("pipeline.message_sender.*") 无法作用于真实模块。
import pipeline.message_sender as _pms_mod
from pipeline.message_sender import MessageSender


async def _noop_wait_for_send_capacity(): pass
_pms_mod.wait_for_send_capacity = _noop_wait_for_send_capacity


def _make_sender():
    bot_adapter = MagicMock()
    bot_adapter.self_id = "123456"
    bot_adapter.send_message = AsyncMock()
    bot_adapter.send_forward = AsyncMock()
    bot_adapter.get_self_info = AsyncMock()
    return MessageSender(
        bot_adapter=bot_adapter,
        is_group=True,
        group_id=111111,
        user_id=555555,
        message_id=999,
        bot_nickname="测试机器人",
    ), bot_adapter


class TestMessageSenderConstruction(unittest.TestCase):
    """测试构造与工厂方法"""

    def test_from_base_constructs_with_ProtocolSendStrategy(self):
        bot_adapter = MagicMock()
        bot_adapter.self_id = "123456"
        sender = MessageSender.from_base(
            target_id="111", is_group=True, nickname="测试机器人",
            bot_adapter=bot_adapter, message_id=999,
        )
        # 注意：conftest.py 的 _clean_nonebot_cache 自动 fixture 会在每个测试前
        # 将 pipeline.message_sender 从 sys.modules 驱逐（因为模块属性中包含
        # AsyncMock），因此不能通过重新 import 或 sys.modules 获取类引用。
        # 改用类名断言验证策略类型。
        self.assertEqual(
            type(sender._strategy).__name__, "_ProtocolSendStrategy",
            "from_base 应构造 _ProtocolSendStrategy 策略",
        )


class TestSendReplyParsing(unittest.IsolatedAsyncioTestCase):
    """测试 send_reply 的段解析逻辑"""

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_plain_text_reply(self, mock_log, mock_cfg):
        sender, bot_adapter = _make_sender()
        send_func = AsyncMock()

        await sender.send_reply("你好世界", send_func, current_active=1)

        bot_adapter.send_message.assert_called_once()

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_empty_reply_skips(self, mock_log, mock_cfg):
        sender, _ = _make_sender()
        send_func = AsyncMock()

        await sender.send_reply("", send_func)
        send_func.assert_not_called()

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_whitespace_only_reply_skips(self, mock_log, mock_cfg):
        sender, _ = _make_sender()
        send_func = AsyncMock()

        await sender.send_reply("   \n  ", send_func)
        send_func.assert_not_called()


class TestSendReplyWithMeme(unittest.IsolatedAsyncioTestCase):

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_meme_tag_resolved_to_image(self, mock_log, mock_cfg):
        sender, bot_adapter = _make_sender()
        send_func = AsyncMock()

        meme_service = MagicMock()
        meme_service.get_meme_by_tag_fuzzy = AsyncMock(return_value="/data/memes/happy.jpg")
        meme_service.increment_usage = AsyncMock()

        await sender.send_reply("好的[表情:开心]", send_func, meme_service=meme_service)

        meme_service.get_meme_by_tag_fuzzy.assert_called_once_with("开心")
        self.assertGreaterEqual(bot_adapter.send_message.call_count, 1)

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_unresolved_meme_uses_emoji_fallback(self, mock_log, mock_cfg):
        sender, bot_adapter = _make_sender()
        send_func = AsyncMock()

        meme_service = MagicMock()
        meme_service.get_meme_by_tag_fuzzy = AsyncMock(return_value=None)
        meme_service.increment_usage = AsyncMock()

        await sender.send_reply("[表情:开心]", send_func, meme_service=meme_service)

        bot_adapter.send_message.assert_called_once()

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_meme_usage_incremented(self, mock_log, mock_cfg):
        sender, _ = _make_sender()
        send_func = AsyncMock()

        meme_service = MagicMock()
        meme_service.get_meme_by_tag_fuzzy = AsyncMock(return_value="/data/memes/happy.jpg")
        meme_service.increment_usage = AsyncMock()

        await sender.send_reply("[表情:开心]", send_func, meme_service=meme_service)
        meme_service.increment_usage.assert_called_once_with("/data/memes/happy.jpg")


class TestSendReplyForward(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        self._sleep_patcher = patch("asyncio.sleep", AsyncMock())
        self._sleep_patcher.start()

    def tearDown(self):
        self._sleep_patcher.stop()

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG_FORWARD)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_forward_sent_for_long_text(self, mock_log, mock_cfg):
        sender, bot_adapter = _make_sender()
        send_func = AsyncMock()
        long_text = "很长" * 60

        await sender.send_reply(long_text, send_func)

        self.assertTrue(bot_adapter.send_forward.called)

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG_FORWARD)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_forward_fallback_to_segments_on_failure(self, mock_log, mock_cfg):
        sender, bot_adapter = _make_sender()
        send_func = AsyncMock()
        bot_adapter.send_forward.side_effect = Exception("API error")

        await sender.send_reply("测试消息" * 30, send_func)

        bot_adapter.send_message.assert_called()

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG_FORWARD)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_forward_skipped_when_protocol_has_no_capability(
        self, mock_log, mock_cfg,
    ):
        """协议未声明 CAP_SEND_FORWARD 时不尝试合并转发，直接分段。"""
        from base.bot_protocol import CAP_SEND_TEXT

        sender, bot_adapter = _make_sender()
        bot_adapter.capabilities = frozenset({CAP_SEND_TEXT})
        send_func = AsyncMock()

        await sender.send_reply("很长" * 60, send_func)

        bot_adapter.send_forward.assert_not_called()
        bot_adapter.send_message.assert_called()

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_short_text_no_forward(self, mock_log, mock_cfg):
        sender, bot_adapter = _make_sender()
        send_func = AsyncMock()

        await sender.send_reply("短消息", send_func)

        self.assertFalse(bot_adapter.send_forward.called)
        bot_adapter.send_message.assert_called_once()


class TestSendSegments(unittest.IsolatedAsyncioTestCase):
    """测试分段发送的细节逻辑"""

    def setUp(self):
        self._sleep_patcher = patch("asyncio.sleep", AsyncMock())
        self._sleep_patcher.start()

    def tearDown(self):
        self._sleep_patcher.stop()

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_adjacent_text_segments_merged(self, mock_log, mock_cfg):
        sender, bot_adapter = _make_sender()
        send_func = AsyncMock()

        resolved = [
            {"type": "text", "content": "第一段"},
            {"type": "text", "content": "第二段"},
        ]
        await sender._strategy.send_segments(resolved, send_func, is_parallel=False)

        bot_adapter.send_message.assert_called_once()

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_send_with_rate_limit_retry(self, mock_log, mock_cfg):
        """协议模式：发送失败时自动重试 3 次，异常不向外传播。"""
        sender, bot_adapter = _make_sender()
        send_func = AsyncMock()

        bot_adapter.send_message.side_effect = Exception("每分钟限制")

        await sender.send_reply("测试重试", send_func)

        # 新行为：_send_with_retry 重试 3 次后放弃，异常不向外传播
        self.assertEqual(bot_adapter.send_message.call_count, 3,
                         "发送失败应重试 3 次")


class TestSendReplyEdgeCases(unittest.IsolatedAsyncioTestCase):
    """测试边界情况"""

    def setUp(self):
        self._sleep_patcher = patch("asyncio.sleep", AsyncMock())
        self._sleep_patcher.start()

    def tearDown(self):
        self._sleep_patcher.stop()

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_newlines_handled_in_text(self, mock_log, mock_cfg):
        sender, bot_adapter = _make_sender()
        send_func = AsyncMock()

        await sender.send_reply("第一行\n第二行\n第三行", send_func)
        bot_adapter.send_message.assert_called_once()

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_multi_segment_mixed_text_and_meme(self, mock_log, mock_cfg):
        sender, bot_adapter = _make_sender()
        send_func = AsyncMock()

        meme_service = MagicMock()
        meme_service.get_meme_by_tag_fuzzy = AsyncMock(return_value="/data/memes/test.jpg")
        meme_service.increment_usage = AsyncMock()

        await sender.send_reply(
            "开头[表情:开心]中间[表情:点赞]结尾",
            send_func, meme_service=meme_service,
        )
        self.assertTrue(bot_adapter.send_message.called)



class TestSendMfaceFallback(unittest.IsolatedAsyncioTestCase):
    """测试 mface/表情段发送失败时跳过当前段，继续发送后续内容。"""

    def setUp(self):
        """Mock asyncio.sleep 使退避延迟瞬发，避免测试卡住。"""
        self._sleep_patcher = patch("asyncio.sleep", AsyncMock())
        self._sleep_patcher.start()

    def tearDown(self):
        self._sleep_patcher.stop()

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_mface_failure_does_not_block_subsequent_segments(self, mock_log, mock_cfg):
        """mface 段发送异常 → 重试后跳过该段，后续 text 段正常发送。"""
        sender, bot_adapter = _make_sender()
        send_func = AsyncMock()

        # mface: 第1次失败, 第2次成功(非None); text: 第1次成功(非None)
        bot_adapter.send_message.side_effect = [
            Exception("mface 参数无效"), "1", "1",
        ]

        # 两个段：[mface], [text]
        resolved = [
            {"type": "mface", "emoji_package_id": "999", "emoji_id": "999",
             "key": "invalid", "summary": "[无效表情]"},
            {"type": "text", "content": "后续文本"},
        ]

        await sender._strategy.send_segments(resolved, send_func, is_parallel=False)

        # mface 重试1次后成功(2次), text 成功(1次) → 共3次
        self.assertEqual(bot_adapter.send_message.call_count, 3,
                         "mface 段重试1次后成功，text 段仍应被发送")

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_mface_failure_is_skipped_silently(self, mock_log, mock_cfg):
        """mface 段重试 3 次仍失败 → 静默跳过，不降级成“[表情]”文本。"""
        sender, bot_adapter = _make_sender()
        send_func = AsyncMock()

        resolved = [
            {"type": "mface", "emoji_package_id": "1", "emoji_id": "108",
             "key": "开心", "summary": "[开心]"},
        ]
        bot_adapter.send_message.side_effect = Exception("err")

        # 不应抛出异常，且全段视为已处理（装饰性内容失败不计整条回复失败）
        ok = await sender._strategy.send_segments(resolved, send_func, is_parallel=False)

        self.assertTrue(ok)
        # 只重试 mface 本体 3 次，不再补发文本
        self.assertEqual(bot_adapter.send_message.call_count, 3,
                         "mface 重试 3 次失败后应静默跳过，不应补发文本")
        last_message = bot_adapter.send_message.call_args.args[1]
        self.assertEqual(
            [seg.type for seg in last_message.segments], ["mface"],
            "最后一次发送不应是文本补发",
        )

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_face_failure_skips_segment(self, mock_log, mock_cfg):
        """face 段失败重试后跳过，不影响后续段。"""
        sender, bot_adapter = _make_sender()
        send_func = AsyncMock()

        # face: 第1次失败, 第2次成功(非None); text: 第1次成功(非None)
        bot_adapter.send_message.side_effect = [
            Exception("face id 无效"), "1", "1",
        ]

        resolved = [
            {"type": "face", "id": "99999"},
            {"type": "text", "content": "后面的文本"},
        ]

        await sender._strategy.send_segments(resolved, send_func, is_parallel=False)

        self.assertEqual(bot_adapter.send_message.call_count, 3,
                         "face 段重试1次后成功，text 段仍应被发送")

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_image_failure_skips_segment(self, mock_log, mock_cfg):
        """image 段失败重试后跳过，不影响后续段。"""
        sender, bot_adapter = _make_sender()
        send_func = AsyncMock()

        # image: 第1次失败, 第2次成功(非None); text: 第1次成功(非None)
        bot_adapter.send_message.side_effect = [
            Exception("图片上传失败"), "1", "1",
        ]

        resolved = [
            {"type": "image", "content": "/fake/path.png", "host_path": "/fake/path.png"},
            {"type": "text", "content": "后面的文本"},
        ]

        await sender._strategy.send_segments(resolved, send_func, is_parallel=False)

        self.assertEqual(bot_adapter.send_message.call_count, 3,
                         "image 段重试1次后成功，text 段仍应被发送")

    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_all_segments_fail_does_not_crash(self, mock_log, mock_cfg):
        """所有段都失败也不应抛出异常到 handler。"""
        sender, bot_adapter = _make_sender()
        send_func = AsyncMock()

        bot_adapter.send_message.side_effect = Exception("发送错误")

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


class TestSendReplyMermaid(unittest.IsolatedAsyncioTestCase):
    """测试 Mermaid 图片发送（file:// URI + 容器路径映射）"""

    def setUp(self):
        """Mock asyncio.sleep 使退避延迟瞬发，避免测试卡住。"""
        self._sleep_patcher = patch("asyncio.sleep", AsyncMock())
        self._sleep_patcher.start()

    def tearDown(self):
        self._sleep_patcher.stop()

    @patch("pipeline.message_sender.get_mermaid_image_path")
    @patch("pipeline.message_sender.get_container_path", side_effect=lambda p: p)
    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_mermaid_tag_resolved_to_image_segment(
        self, mock_log, mock_cfg, mock_container, mock_mermaid,
    ):
        """Mermaid 标签应解析为 image 段，content 为容器映射路径"""
        sender, bot_adapter = _make_sender()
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
        sender, bot_adapter = _make_sender()
        send_func = AsyncMock()

        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            img_path = f.name
            f.write(b"fake_png_data")
        try:
            mock_mermaid.return_value = img_path

            await sender.send_reply("[表情:mermaid:testuuid]", send_func)

            # send_func 至少被调用一次（发送图片段）
            self.assertGreaterEqual(bot_adapter.send_message.call_count, 1)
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
        sender, bot_adapter = _make_sender()
        send_func = AsyncMock()

        # 长文本触发合并转发 (forward_threshold=100)
        reply = "长文本" * 40 + "[表情:mermaid:testuuid]"
        await sender.send_reply(reply, send_func)

        # 验证合并转发被使用
        self.assertTrue(
            bot_adapter.send_forward.called,
            "长文本+Mermaid图片应触发合并转发",
        )

    @patch("utils.text.mermaid_renderer.wait_mermaid_image",
           new_callable=AsyncMock, return_value=None)
    @patch("pipeline.message_sender.get_mermaid_image_path", return_value=None)
    @patch("pipeline.message_sender._find_mermaid_cache_file", return_value=None)
    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_mermaid_cache_miss_skips_silently(
        self, mock_log, mock_cfg, mock_find, mock_mermaid, mock_wait,
    ):
        """Mermaid 渲染失败/缓存缺失 → 静默跳过，不发 “[Mermaid: uuid]” 文本。"""
        sender, bot_adapter = _make_sender()
        send_func = AsyncMock()

        ok = await sender.send_reply("[表情:mermaid:nonexistent]", send_func)

        self.assertFalse(ok)
        bot_adapter.send_message.assert_not_called()
        mock_wait.assert_awaited_once()
        # 发送侧等待需覆盖后台渲染的第二次尝试（> 单次渲染超时）
        self.assertGreaterEqual(mock_wait.await_args.kwargs["timeout"], 16)

    @patch("pipeline.message_sender.get_mermaid_image_path")
    @patch("pipeline.message_sender.get_container_path", side_effect=lambda p: p)
    @patch("pipeline.message_sender._get_cfg", return_value=_MOCK_CTX_CFG_FORWARD)
    @patch("pipeline.message_sender.log_sent_message")
    async def test_mermaid_forward_fallback_to_segments(
        self, mock_log, mock_cfg, mock_container, mock_mermaid,
    ):
        """合并转发中 Mermaid 图片路径不存在时转发本身仍被发送（协议模式不检查文件存在性）"""
        sender, bot_adapter = _make_sender()
        send_func = AsyncMock()

        # 返回值是一个不存在的路径
        mock_mermaid.return_value = "/nonexistent/path/test.png"

        reply = "长文本" * 40 + "[表情:mermaid:testuuid2]"
        await sender.send_reply(reply, send_func)

        # 协议模式 _do_send_forward 不检查文件存在性，直接发送
        self.assertTrue(
            bot_adapter.send_forward.called,
            "协议模式应发送合并转发",
        )


class TestTextCardFallback(unittest.IsolatedAsyncioTestCase):
    """协议不支持合并转发时，长回复降级为「文字卡片」图片（避免刷屏）。"""

    def setUp(self):
        self._sleep_patcher = patch("asyncio.sleep", AsyncMock())
        self._sleep_patcher.start()
        self.tmpdir = Path(tempfile.mkdtemp())
        self.card_path = self.tmpdir / "card.png"
        self.card_path.write_bytes(b"\x89PNG\r\n\x1a\nfake")
        self.cfg = ContextConfig(
            max_message_length=4000,
            forward_threshold=100,
            parse_cache_size=200,
            parse_cache_ttl=300,
            max_context_length=4000,
            reply_max_depth=3,
            enable_reply_context=True,
            enable_forward_context=False,
            text_image_fallback=True,
            text_image_width=720,
            text_image_font_path="",
            text_image_cache_dir=str(self.tmpdir / "cards"),
        )

    def tearDown(self):
        self._sleep_patcher.stop()

    def _make_no_forward_adapter(self):
        from base.bot_protocol import CAP_SEND_MEDIA, CAP_SEND_TEXT

        sender, bot_adapter = _make_sender()
        bot_adapter.capabilities = frozenset({CAP_SEND_TEXT, CAP_SEND_MEDIA})
        return sender, bot_adapter

    @patch("utils.text.text_card.save_card")
    @patch("utils.text.text_card.render_text_card", return_value=b"\x89PNG\r\n\x1a\ncard")
    @patch("pipeline.message_sender._get_cfg")
    @patch("pipeline.message_sender.log_sent_message")
    async def test_long_reply_sent_as_single_text_card(
        self, mock_log, mock_cfg, mock_render, mock_save,
    ):
        """无合并转发能力 + 有媒体能力 + 超过阈值 → 只发一条图片，不分段。"""
        mock_cfg.return_value = self.cfg
        mock_save.return_value = self.card_path
        sender, bot_adapter = self._make_no_forward_adapter()
        send_func = AsyncMock()

        ok = await sender.send_reply("长文本" * 60, send_func)

        self.assertTrue(ok)
        mock_render.assert_called_once()
        bot_adapter.send_forward.assert_not_called()
        bot_adapter.send_message.assert_awaited_once()
        message = bot_adapter.send_message.await_args.args[1]
        self.assertEqual(message.segments[0].type, "image")

    @patch("utils.text.text_card.save_card")
    @patch("utils.text.text_card.render_text_card", return_value=b"\x89PNG\r\n\x1a\ncard")
    @patch("pipeline.message_sender._get_cfg")
    @patch("pipeline.message_sender.log_sent_message")
    async def test_card_triggers_at_forward_threshold(
        self, mock_log, mock_cfg, mock_render, mock_save,
    ):
        """卡片与合并转发共用阈值：刚超过 forward_threshold 即触发卡片。"""
        mock_cfg.return_value = ContextConfig(
            max_message_length=4000,
            forward_threshold=100,
            parse_cache_size=200,
            parse_cache_ttl=300,
            max_context_length=4000,
            reply_max_depth=3,
            enable_reply_context=True,
            enable_forward_context=False,
            text_image_fallback=True,
        )
        mock_save.return_value = self.card_path
        sender, bot_adapter = self._make_no_forward_adapter()

        await sender.send_reply("字" * 120, AsyncMock())

        mock_render.assert_called_once()
        bot_adapter.send_message.assert_awaited_once()
        message = bot_adapter.send_message.await_args.args[1]
        self.assertEqual(message.segments[0].type, "image")

    @patch("utils.text.text_card.render_text_card")
    @patch("pipeline.message_sender._get_cfg")
    @patch("pipeline.message_sender.log_sent_message")
    async def test_short_reply_skips_text_card(self, mock_log, mock_cfg, mock_render):
        """未超过阈值 → 不渲染卡片，走普通分段发送。"""
        mock_cfg.return_value = ContextConfig(
            max_message_length=4000,
            forward_threshold=150,
            parse_cache_size=200,
            parse_cache_ttl=300,
            max_context_length=4000,
            reply_max_depth=3,
            enable_reply_context=True,
            enable_forward_context=False,
            text_image_fallback=True,
        )
        sender, bot_adapter = self._make_no_forward_adapter()
        send_func = AsyncMock()

        await sender.send_reply("短消息" * 5, send_func)

        mock_render.assert_not_called()
        bot_adapter.send_message.assert_awaited_once()

    @patch("utils.text.text_card.render_text_card")
    @patch("pipeline.message_sender._get_cfg")
    @patch("pipeline.message_sender.log_sent_message")
    async def test_no_media_capability_falls_back_to_segments(
        self, mock_log, mock_cfg, mock_render,
    ):
        """协议没有媒体能力 → 不使用文字卡片，按分段文本发送。"""
        from base.bot_protocol import CAP_SEND_TEXT

        mock_cfg.return_value = self.cfg
        sender, bot_adapter = _make_sender()
        bot_adapter.capabilities = frozenset({CAP_SEND_TEXT})
        send_func = AsyncMock()

        await sender.send_reply("长文本" * 60, send_func)

        mock_render.assert_not_called()
        bot_adapter.send_message.assert_awaited()

    @patch("utils.text.text_card.save_card", return_value=None)
    @patch("utils.text.text_card.render_text_card", return_value=b"\x89PNG\r\n\x1a\ncard")
    @patch("pipeline.message_sender._get_cfg")
    @patch("pipeline.message_sender.log_sent_message")
    async def test_card_save_failure_falls_back_to_segments(
        self, mock_log, mock_cfg, mock_render, mock_save,
    ):
        """卡片落盘失败 → 静默回退到普通分段发送。"""
        mock_cfg.return_value = self.cfg
        sender, bot_adapter = self._make_no_forward_adapter()
        send_func = AsyncMock()

        ok = await sender.send_reply("长文本" * 60, send_func)

        self.assertTrue(ok)
        mock_render.assert_called_once()
        bot_adapter.send_message.assert_awaited()
        first_message = bot_adapter.send_message.await_args_list[0].args[1]
        self.assertEqual(first_message.segments[0].type, "text")


if __name__ == "__main__":
    unittest.main()
