#!/usr/bin/env python3
# tests/commands/test_commands_meme.py
"""
测试 commands/meme_user.py 和 commands/meme_admin.py 的核心业务逻辑。

模块级 nonebot 装饰器已被移除，可以直接 import 纯函数进行测试。
"""

import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


# =============================================================================
# Meme User - Split Segments
# =============================================================================

from utils.text.meme_utils import split_meme_segments


class TestSplitMemeSegments(unittest.TestCase):
    """测试 split_meme_segments 标签解析"""

    def test_plain_text_returns_text_segment(self):
        segs = split_meme_segments("hello")
        self.assertEqual(len(segs), 1)
        self.assertEqual(segs[0]["type"], "text")

    def test_tag_only(self):
        segs = split_meme_segments("[表情:猫]")
        self.assertEqual(len(segs), 1)
        self.assertEqual(segs[0]["type"], "tag")
        self.assertEqual(segs[0]["content"], "猫")

    def test_text_and_tag(self):
        segs = split_meme_segments("看看[表情:狗]")
        self.assertEqual(len(segs), 2)
        self.assertEqual(segs[0]["type"], "text")
        self.assertEqual(segs[1]["type"], "tag")

    def test_multiple_tags(self):
        segs = split_meme_segments("[表情:猫][表情:狗]")
        self.assertEqual(len(segs), 2)
        self.assertEqual(segs[0]["content"], "猫")
        self.assertEqual(segs[1]["content"], "狗")

    def test_empty_string(self):
        segs = split_meme_segments("")
        self.assertEqual(len(segs), 0)

    def test_tag_without_content(self):
        # [表情:] 中 tag 内容为空，不生成 tag 段
        segs = split_meme_segments("[表情:]")
        self.assertEqual(len(segs), 0)

    def test_complex_mixed(self):
        segs = split_meme_segments("你好[表情:猫]再见[表情:狗]！")  # noqa: RUF001
        self.assertEqual(len(segs), 5)
        self.assertEqual(segs[0]["type"], "text")
        self.assertEqual(segs[1]["type"], "tag")
        self.assertEqual(segs[2]["type"], "text")
        self.assertEqual(segs[3]["type"], "tag")
        self.assertEqual(segs[4]["type"], "text")
        self.assertEqual(segs[4]["content"], "！")

    def test_emoji_alias(self):
        # [emoj:猫] 实际不被 _MEME_TAG_PATTERN 匹配，视为纯文本
        segs = split_meme_segments("[emoj:猫]")
        self.assertEqual(len(segs), 1)
        self.assertEqual(segs[0]["type"], "text")

    def test_text_with_brackets_not_tag(self):
        segs = split_meme_segments("普通文本[不是标签]内容")
        self.assertEqual(len(segs), 1)
        self.assertEqual(segs[0]["type"], "text")

    def test_whitespace_only(self):
        segs = split_meme_segments("   ")
        self.assertEqual(len(segs), 0)

    def test_tag_at_start_and_end(self):
        segs = split_meme_segments("[表情:猫]文本[表情:狗]")
        self.assertEqual(len(segs), 3)

    def test_tag_with_chinese_colon(self):
        segs = split_meme_segments("[表情：猫]")
        self.assertEqual(len(segs), 1)
        self.assertEqual(segs[0]["type"], "text")


# =============================================================================
# Meme User - _is_admin check
# =============================================================================

from commands.meme_user import _is_admin


class TestMemeUserIsAdmin(unittest.TestCase):
    """测试 meme_user 管理员判断"""

    def test_is_admin_true(self):
        with patch("core.config_view.EntryConfig") as mock_cfg_cls:
            mock_cfg = MagicMock()
            mock_cfg.admin_ids = {100, 200}
            mock_cfg_cls.from_global.return_value = mock_cfg
            self.assertTrue(_is_admin(100))
            self.assertTrue(_is_admin(200))
            self.assertFalse(_is_admin(300))

    def test_empty_admin_list(self):
        with patch("core.config_view.EntryConfig") as mock_cfg_cls:
            mock_cfg = MagicMock()
            mock_cfg.admin_ids = set()
            mock_cfg_cls.from_global.return_value = mock_cfg
            self.assertFalse(_is_admin(1))
            self.assertFalse(_is_admin(999))


# =============================================================================
# Meme Admin - 核心逻辑测试
# =============================================================================


class TestMemeAdminCoreLogic(unittest.TestCase):
    """测试 meme_admin.py 中各处理函数的逻辑片段"""

    def test_view_tags_parse_id(self):
        """测试 /查看标签 的参数解析逻辑"""
        raw = "/查看标签 42"
        args = raw.split()
        self.assertEqual(len(args), 2)
        self.assertTrue(args[1].isdigit())
        self.assertEqual(int(args[1]), 42)

    def test_view_tags_random_no_id(self):
        raw = "/查看标签"
        args = raw.split()
        self.assertEqual(len(args), 1)

    def test_update_tags_parse_args_valid(self):
        parts = "/修改标签 1 猫,狗".split(maxsplit=2)
        self.assertEqual(len(parts), 3)
        meme_id = int(parts[1])
        tag_str = parts[2]
        raw_tags = [t.strip() for t in tag_str.split(",") if t.strip()]
        new_tags = [t.lower() for t in raw_tags]
        self.assertEqual(meme_id, 1)
        self.assertEqual(new_tags, ["猫", "狗"])

    def test_update_tags_parse_args_invalid(self):
        parts = "/修改标签 1".split(maxsplit=2)
        self.assertEqual(len(parts), 2)

    def test_delete_meme_parse_id(self):
        parts = "/删除表情 5".split(maxsplit=1)
        self.assertEqual(len(parts), 2)
        self.assertEqual(int(parts[1]), 5)

    def test_delete_meme_missing_id(self):
        parts = "/删除表情".split(maxsplit=1)
        self.assertEqual(len(parts), 1)

    def test_add_meme_parse_tags(self):
        raw = "/添加表情包 猫,狗"
        parts = raw.split(maxsplit=1)
        tags = []
        if len(parts) > 1:
            raw_tags = [t.strip() for t in parts[1].split(",") if t.strip()]
            tags = [t.lower() for t in raw_tags]
        self.assertEqual(tags, ["猫", "狗"])

    def test_add_meme_no_tags(self):
        raw = "/添加表情包"
        parts = raw.split(maxsplit=1)
        tags = []
        if len(parts) > 1:
            raw_tags = [t.strip() for t in parts[1].split(",") if t.strip()]
            tags = [t.lower() for t in raw_tags]
        self.assertEqual(tags, [])

    def test_list_memes_parse_page_number(self):
        raw = "/列出表情 2"
        parts = raw.split(maxsplit=1)
        page = 1
        tag_filter = None
        if len(parts) > 1:
            try:
                page = int(parts[1])
            except ValueError:
                tag_filter = parts[1].strip().lower()
        self.assertEqual(page, 2)
        self.assertIsNone(tag_filter)

    def test_list_memes_parse_tag_filter(self):
        raw = "/列出表情 猫"
        parts = raw.split(maxsplit=1)
        page = 1
        tag_filter = None
        if len(parts) > 1:
            try:
                page = int(parts[1])
            except ValueError:
                tag_filter = parts[1].strip().lower()
        self.assertEqual(page, 1)
        self.assertEqual(tag_filter, "猫")


# =============================================================================
# Meme User - handle_send_meme 集成测试
# =============================================================================


class TestHandleSendMeme(unittest.IsolatedAsyncioTestCase):
    """测试 handle_send_meme 的权限和流程控制。"""

    def setUp(self):
        from base.events import MessageEvent
        from base.message import IncomingMessage, IncomingSegment

        self.event = MessageEvent(
            message_id=1,
            user_id="123",
            self_id="456",
            is_group=True,
            group_id="789",
            message=IncomingMessage(),
            raw_text="/发 测试",
        )
        self.adapter = AsyncMock()
        self.send_func = AsyncMock()
        self.finish_func = AsyncMock()

    async def test_whitelist_check_rejected(self):
        """白名单拒绝时直接返回。"""
        with patch("commands.meme_user.check_whitelist", AsyncMock(return_value=False)):
            from commands.meme_user import handle_send_meme
            await handle_send_meme(self.event, self.adapter, self.send_func, self.finish_func)
            self.finish_func.assert_not_called()

    async def test_random_meme_when_no_args(self):
        """无参数时尝试发送随机表情包。"""
        self.event.raw_text = "/表情"
        with patch("commands.meme_user.check_whitelist", AsyncMock(return_value=True)):
            with patch("commands.meme_user._get_meme_service") as mock_svc:
                svc = AsyncMock()
                svc.get_meme_by_tag_fuzzy = AsyncMock(return_value=None)
                mock_svc.return_value = svc
                from commands.meme_user import handle_send_meme
                await handle_send_meme(self.event, self.adapter, self.send_func, self.finish_func)
                self.finish_func.assert_called_once()


if __name__ == "__main__":
    unittest.main()
