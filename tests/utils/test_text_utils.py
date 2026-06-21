# tests/utils/test_text_utils.py
"""文本工具纯函数测试"""

import pytest
from utils.text.text_utils import (
    mask_qq,
    truncate_msg,
    markdown_to_text,
)


class TestMaskQQ:
    def test_short_qq_all_masked(self):
        assert mask_qq(12345) == "*****"
        assert mask_qq("123456") == "******"

    def test_long_qq_masked_middle(self):
        assert mask_qq(12345678901) == "123*****901"
        assert mask_qq("1234567890123") == "123*******123"

    def test_string_input(self):
        result = mask_qq("114514")
        assert len(result) == 6
        assert result == "******"


class TestTruncateMsg:
    def test_empty_string(self):
        assert truncate_msg("") == ""

    def test_none_or_falsy(self):
        assert truncate_msg("") == ""

    def test_short_message_no_truncation(self):
        msg = "Hello, world!"
        assert truncate_msg(msg) == msg

    def test_long_message_truncated(self):
        msg = "a" * 150
        result = truncate_msg(msg, max_len=100)
        assert len(result) == 103
        assert result.endswith("...")

    def test_newlines_replaced(self):
        msg = "line1\nline2\rline3"
        result = truncate_msg(msg)
        assert " " in result
        assert "\n" not in result
        assert "\r" not in result

    def test_custom_max_len(self):
        msg = "abcdefghij"
        assert truncate_msg(msg, max_len=5) == "abcde..."


class TestMarkdownToText:
    def test_plain_text_unchanged(self):
        text = "Hello, world! 这是一段纯文本。"
        assert markdown_to_text(text) == text

    def test_empty_string(self):
        assert markdown_to_text("") == ""

    def test_inline_code(self):
        text = "使用 `pip install` 安装"
        result = markdown_to_text(text)
        assert "`" not in result
        assert "pip install" in result

    def test_code_block(self):
        text = "```python\nprint('hello')\n```"
        result = markdown_to_text(text)
        assert "```" not in result
        assert "print('hello')" in result

    def test_heading(self):
        text = "# Title\n## Subtitle\nBody"
        result = markdown_to_text(text)
        assert "#" not in result
        assert "Title" in result
        assert "Subtitle" in result

    def test_bold(self):
        text = "This is **bold** text"
        result = markdown_to_text(text)
        assert "**" not in result
        assert "bold" in result

    def test_italic(self):
        text = "This is *italic* text"
        result = markdown_to_text(text)
        assert result == "This is italic text"

    def test_bold_italic(self):
        text = "This is ***bold italic*** text"
        result = markdown_to_text(text)
        assert "***" not in result
        assert "bold italic" in result

    def test_strikethrough(self):
        text = "This is ~~strikethrough~~ text"
        result = markdown_to_text(text)
        assert "~~" not in result
        assert "strikethrough" in result

    def test_link(self):
        text = "Click [here](https://example.com) for more"
        result = markdown_to_text(text)
        assert "here" in result
        assert "https://example.com" in result

    def test_image_alt_text(self):
        text = "![alt text](image.png)"
        result = markdown_to_text(text)
        assert "alt text" in result

    def test_blockquote(self):
        text = "> This is a quote"
        result = markdown_to_text(text)
        assert ">" not in result
        assert "This is a quote" in result

    def test_unordered_list(self):
        text = "- item1\n- item2"
        result = markdown_to_text(text)
        assert "item1" in result
        assert "item2" in result

    def test_ordered_list(self):
        text = "1. first\n2. second"
        result = markdown_to_text(text)
        assert "first" in result
        assert "second" in result

    def test_horizontal_rule(self):
        text = "Before\n---\nAfter"
        result = markdown_to_text(text)
        assert "Before" in result
        assert "After" in result
        assert "---" not in result

    def test_meme_tag_preserved(self):
        text = "Hello [表情:大笑] world"
        result = markdown_to_text(text)
        assert "[表情:大笑]" in result

    def test_meme_tag_with_markdown(self):
        text = "**Bold** [表情:哭] *italic*"
        result = markdown_to_text(text)
        assert "[表情:哭]" in result
        assert "Bold" in result
        assert "italic" in result
        assert "**" not in result

    def test_ordered_list_marker(self):
        text = "1. Item one\n2. Item two"
        result = markdown_to_text(text)
        lines = [l.strip() for l in result.split("\n") if l.strip()]
        assert any("Item one" in l for l in lines)
        assert any("Item two" in l for l in lines)

    def test_mixed_formatting(self):
        text = (
            "# Document\n\n"
            "This is a **document** with *various* ~~formatting~~.\n\n"
            "- [表情:微笑] point one\n"
            "- `code` point two\n\n"
            "> A wise quote\n\n"
            "Final line."
        )
        result = markdown_to_text(text)
        assert "Document" in result
        assert "document" in result
        assert "various" in result
        assert "formatting" in result
        assert "[表情:微笑]" in result
        assert "code" in result
        assert "A wise quote" in result
        assert "Final line" in result
        assert "#" not in result
        assert "**" not in result
        assert "~~" not in result
