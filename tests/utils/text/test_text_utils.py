#!/usr/bin/env python3
# tests/utils/test_text_utils.py
"""
测试文本工具纯函数模块
"""

from utils.text.text_utils import (
    markdown_to_text,
    mask_qq,
    truncate_msg,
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
        lines = [line.strip() for line in result.split("\n") if line.strip()]
        assert any("Item one" in line for line in lines)
        assert any("Item two" in line for line in lines)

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

    # ── Mermaid 块保护测试 ──────────────────────────────────

    def test_mermaid_block_preserved_in_output(self):
        """mermaid 块应保留不被 markdown_to_text 剥离。"""
        text = "说明\n```mermaid\ngraph LR; A-->B;\n```\n结束"
        result = markdown_to_text(text)
        assert "```mermaid" in result
        assert "graph LR; A-->B;" in result
        assert "说明" in result
        assert "结束" in result

    def test_mermaid_block_with_surrounding_markdown(self):
        """mermaid 块在 MD 格式文本中应保留。"""
        text = (
            "# 图表\n\n"
            "这是一个 **流程图**：\n\n"
            "```mermaid\n"
            "graph TD\n"
            "    A[开始] --> B[结束]\n"
            "```\n\n"
            "> 说明完毕"
        )
        result = markdown_to_text(text)
        assert "```mermaid" in result
        assert "graph TD" in result
        assert "A[开始] --> B[结束]" in result
        assert "流程图" in result
        assert "#" not in result
        assert "**" not in result
        assert "说明完毕" in result

    def test_mermaid_block_with_emoji_tag(self):
        """mermaid 块和 [表情:XX] 共存时应两全。"""
        text = "A\n```mermaid\ngraph LR; A-->B;\n```\nB [表情:开心]"
        result = markdown_to_text(text)
        assert "```mermaid" in result
        assert "graph LR; A-->B;" in result
        assert "[表情:开心]" in result

    def test_non_mermaid_code_block_still_stripped(self):
        """普通代码块仍应被剥离。"""
        text = "A\n```python\nx = 1\n```\n```mermaid\ngraph LR; A;\n```\nB"
        result = markdown_to_text(text)
        assert "```mermaid" in result
        assert "graph LR; A;" in result
        assert "x = 1" in result  # 代码内容保留
        assert "```python" not in result  # fence 移除

    def test_mermaid_tag_block_preserved_in_output(self):
        """[Mermaid 图表]...[/Mermaid] 块应保留不被 markdown_to_text 剥离。"""
        text = "说明\n[Mermaid 图表]\nflowchart LR\n    A --> B\n[/Mermaid]\n结束"
        result = markdown_to_text(text)
        assert "[Mermaid 图表]" in result
        assert "flowchart LR" in result
        assert "A --> B" in result
        assert "[/Mermaid]" in result
        assert "说明" in result
        assert "结束" in result

    def test_mermaid_tag_block_short_close_preserved(self):
        """[Mermaid 图表]...[/M图表] 短闭合块应保留。"""
        text = "A\n[Mermaid 图表]\ngraph TD\n    X --> Y\n[/M图表]\nB"
        result = markdown_to_text(text)
        assert "[Mermaid 图表]" in result
        assert "graph TD" in result
        assert "X --> Y" in result
        assert "[/M图表]" in result
        assert "A" in result
        assert "B" in result

    def test_mermaid_tag_block_content_not_mangled_by_markdown(self):
        """标签块内疑似 Markdown 的内容（如 * 号）不应被清理。"""
        text = "[Mermaid 图表]\nflowchart LR\n    A[值 *1] --> B[值 *2]\n[/Mermaid]"
        result = markdown_to_text(text)
        assert "[Mermaid 图表]" in result
        assert "A[值 *1] --> B[值 *2]" in result
        assert "[/Mermaid]" in result
