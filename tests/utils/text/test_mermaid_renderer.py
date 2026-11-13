#!/usr/bin/env python3
# tests/utils/test_mermaid_renderer.py
"""
测试Mermaid 渲染模块纯函数模块
"""

import re

import pytest

from utils.text.mermaid_renderer import (
    _MERMAID_BLOCK_RE,
    _MERMAID_TAG_RE,
    _build_mermaid_ink_url,
    _cache,
    _mermaid_code_to_uuid,
    _render_and_cache,
    get_mermaid_image_path,
    mermaid_tags_to_code,
    process_mermaid_blocks,
    wait_mermaid_image,
)


class TestMermaidCodeToUuid:
    def test_same_code_same_uuid(self):
        code1 = "graph LR; A-->B;"
        code2 = "graph LR; A-->B;"
        assert _mermaid_code_to_uuid(code1) == _mermaid_code_to_uuid(code2)

    def test_different_code_different_uuid(self):
        code1 = "graph LR; A-->B;"
        code2 = "graph LR; A-->C;"
        assert _mermaid_code_to_uuid(code1) != _mermaid_code_to_uuid(code2)

    def test_uuid_length(self):
        code = "sequenceDiagram; A->>B: Hello;"
        uuid = _mermaid_code_to_uuid(code)
        assert len(uuid) == 16  # SHA256 前缀


class TestBuildMermaidInkUrl:
    def test_basic_url(self):
        code = "graph LR; A-->B;"
        url = _build_mermaid_ink_url(code, "https://mermaid.ink/img")
        assert url.startswith("https://mermaid.ink/img/")
        assert url != "https://mermaid.ink/img/"

    def test_trailing_slash_stripped(self):
        code = "graph TD; A[Start]-->B[End];"
        url = _build_mermaid_ink_url(code, "https://mermaid.ink/img/")
        assert "//img//" not in url


class TestProcessMermaidBlocks:
    @pytest.mark.asyncio
    async def test_no_mermaid_block(self):
        text = "Hello, world!"
        result = await process_mermaid_blocks(text, enabled=True)
        assert result == "Hello, world!"

    @pytest.mark.asyncio
    async def test_disabled_removes_block(self):
        text = "Before\n```mermaid\ngraph LR; A-->B;\n```\nAfter"
        result = await process_mermaid_blocks(text, enabled=False)
        assert "```mermaid" not in result
        assert "[Mermaid 图表]" in result
        assert "graph LR; A-->B;" in result
        assert "[/Mermaid]" in result
        assert "Before" in result
        assert "After" in result

    @pytest.mark.asyncio
    async def test_disabled_empty_result(self):
        text = "```mermaid\ngraph LR; A-->B;\n```"
        result = await process_mermaid_blocks(text, enabled=False)
        assert result == "[Mermaid 图表]\ngraph LR; A-->B;\n[/Mermaid]"

    @pytest.mark.asyncio
    async def test_enabled_creates_tag_when_cache_exists(self, tmp_path):
        """模拟缓存命中场景：写入虚假缓存的图片文件。"""
        _cache.clear()
        code = "graph LR; A-->B;"
        text = f"Before\n```mermaid\n{code}\n```\nAfter"
        uuid = _mermaid_code_to_uuid(code)

        # 创建虚假缓存文件
        cache_dir = tmp_path / "mermaid_cache"
        cache_dir.mkdir(parents=True)
        fake_img = cache_dir / f"{uuid}.png"
        fake_img.write_bytes(b"fake_png_data")

        result = await process_mermaid_blocks(
            text, enabled=True,
            cache_dir=str(cache_dir),
        )

        assert f"[mermaid:{uuid}]" in result
        assert "Before" in result
        assert "After" in result
        assert "graph LR" not in result
        assert get_mermaid_image_path(uuid) == str(fake_img.absolute())

    @pytest.mark.asyncio
    async def test_enabled_without_cache_immediate_tag(self):
        """无缓存 → 立即标记为 [mermaid:UUID]（后台异步渲染，不阻塞）。"""
        _cache.clear()
        code = "graph LR; A-->B;"
        text = f"```mermaid\n{code}\n```"

        result = await process_mermaid_blocks(
            text, enabled=True,
            render_service="http://localhost:1/nonexistent",
            timeout=1,
        )

        # 新行为：立即返回 [mermaid:UUID] 占位符，后台异步渲染
        assert re.search(r"\[mermaid:[a-f0-9]{16}\]", result), (
            f"应为 [mermaid:UUID] 占位符，实际: {result}"
        )
        # 代码不应出现在最终结果中（已被占位符替换）
        assert code not in result

    @pytest.mark.asyncio
    async def test_pending_render_not_registered_until_file_exists(self):
        """缓存未命中时不能提前登记 _cache，否则发送侧会误判“文件不可读”。"""
        _cache.clear()
        code = "graph LR; P-->Q;"
        result = await process_mermaid_blocks(
            f"```mermaid\n{code}\n```",
            enabled=True,
            render_service="http://localhost:1/nonexistent",
            timeout=1,
        )
        uuid = _mermaid_code_to_uuid(code)
        assert f"[mermaid:{uuid}]" in result
        assert get_mermaid_image_path(uuid) is None

    @pytest.mark.asyncio
    async def test_wait_mermaid_image_returns_none_when_render_fails(self):
        _cache.clear()
        code = "graph LR; R-->S;"
        await process_mermaid_blocks(
            f"```mermaid\n{code}\n```",
            enabled=True,
            render_service="http://localhost:1/nonexistent",
            timeout=1,
        )
        uuid = _mermaid_code_to_uuid(code)
        assert await wait_mermaid_image(uuid, timeout=3) is None
        assert get_mermaid_image_path(uuid) is None

    @pytest.mark.asyncio
    async def test_multiple_blocks_disabled(self):
        code1 = "graph LR; A-->B;"
        code2 = "sequenceDiagram; A->>B: Hello;"
        text = (
            f"A\n```mermaid\n{code1}\n```\n"
            f"B\n```mermaid\n{code2}\n```\nC"
        )
        result = await process_mermaid_blocks(text, enabled=False)
        assert "[Mermaid 图表]" in result
        assert code1 in result
        assert code2 in result
        assert "A" in result
        assert "B" in result
        assert "C" in result

    @pytest.mark.asyncio
    async def test_multiple_blocks_enabled_cache_hit(self, tmp_path):
        _cache.clear()
        code1 = "graph LR; A-->B;"
        code2 = "sequenceDiagram; A->>B: Hi;"
        text = (
            f"Start\n```mermaid\n{code1}\n```\n"
            f"Mid\n```mermaid\n{code2}\n```\nEnd"
        )
        uuid1 = _mermaid_code_to_uuid(code1)
        uuid2 = _mermaid_code_to_uuid(code2)

        cache_dir = tmp_path / "mermaid_cache2"
        cache_dir.mkdir(parents=True)
        (cache_dir / f"{uuid1}.png").write_bytes(b"img1")
        (cache_dir / f"{uuid2}.png").write_bytes(b"img2")

        result = await process_mermaid_blocks(
            text, enabled=True, cache_dir=str(cache_dir),
        )

        assert f"[mermaid:{uuid1}]" in result
        assert f"[mermaid:{uuid2}]" in result
        assert "Start" in result
        assert "Mid" in result
        assert "End" in result

    @pytest.mark.asyncio
    async def test_disabled_tag_block_normalized(self):
        """禁用时 [Mermaid 图表] 标签块保留为纯文本，短闭合 [/M图表] 归一化为 [/Mermaid]。"""
        text = "说明\n[Mermaid 图表]\nflowchart LR\n    A --> B\n[/M图表]\n结束"
        result = await process_mermaid_blocks(text, enabled=False)
        assert "[Mermaid 图表]" in result
        assert "flowchart LR" in result
        assert "A --> B" in result
        assert "[/Mermaid]" in result
        assert "[/M图表]" not in result
        assert "说明" in result
        assert "结束" in result

    @pytest.mark.asyncio
    async def test_enabled_tag_block_creates_tag_when_cache_exists(self, tmp_path):
        """启用时 [Mermaid 图表] 标签块同样替换为 [mermaid:UUID]。"""
        _cache.clear()
        code = "flowchart LR\n    A --> B"
        text = f"Before\n[Mermaid 图表]\n{code}\n[/Mermaid]\nAfter"
        uuid = _mermaid_code_to_uuid(code)

        cache_dir = tmp_path / "mermaid_cache"
        cache_dir.mkdir(parents=True)
        (cache_dir / f"{uuid}.png").write_bytes(b"fake_png_data")

        result = await process_mermaid_blocks(
            text, enabled=True, cache_dir=str(cache_dir),
        )

        assert f"[mermaid:{uuid}]" in result
        assert "flowchart LR" not in result
        assert "Before" in result
        assert "After" in result

    @pytest.mark.asyncio
    async def test_enabled_mixed_formats(self, tmp_path):
        """两种格式共存时均被识别。"""
        _cache.clear()
        code1 = "graph LR; A-->B;"
        code2 = "graph TD; X-->Y;"
        text = (
            f"```mermaid\n{code1}\n```\n"
            f"[Mermaid 图表]\n{code2}\n[/Mermaid]"
        )
        uuid1 = _mermaid_code_to_uuid(code1)
        uuid2 = _mermaid_code_to_uuid(code2)

        cache_dir = tmp_path / "mermaid_cache3"
        cache_dir.mkdir(parents=True)
        (cache_dir / f"{uuid1}.png").write_bytes(b"img1")
        (cache_dir / f"{uuid2}.png").write_bytes(b"img2")

        result = await process_mermaid_blocks(
            text, enabled=True, cache_dir=str(cache_dir),
        )

        assert f"[mermaid:{uuid1}]" in result
        assert f"[mermaid:{uuid2}]" in result


class TestMermaidTagsToCode:
    def test_unknown_uuid_removed(self):
        from utils.text.mermaid_renderer import _code_cache
        _code_cache.clear()
        text = "Hello [mermaid:aaaaaaaaaaaaaaaa] World"
        result = mermaid_tags_to_code(text)
        assert "[mermaid:" not in result
        assert "Hello" in result and "World" in result

    def test_known_uuid_replaced(self):
        from utils.text.mermaid_renderer import _code_cache
        _code_cache.clear()
        _code_cache["aaaaaaaaaaaaaaaa"] = "graph LR; A-->B;"
        text = "Before [mermaid:aaaaaaaaaaaaaaaa] After"
        result = mermaid_tags_to_code(text)
        assert "[Mermaid 图表]" in result
        assert "graph LR; A-->B;" in result
        assert "[/Mermaid]" in result
        assert "Before" in result
        assert "After" in result

    def test_multiple_tags(self):
        from utils.text.mermaid_renderer import _code_cache
        _code_cache.clear()
        _code_cache["aaaa111111111111"] = "graph LR; A;"
        _code_cache["bbbb222222222222"] = "sequenceDiagram; A->>B;"
        text = "A [mermaid:aaaa111111111111] B [mermaid:bbbb222222222222] C"
        result = mermaid_tags_to_code(text)
        assert "graph LR; A;" in result
        assert "sequenceDiagram; A->>B;" in result

    def test_no_tags_unchanged(self):
        text = "Hello World"
        result = mermaid_tags_to_code(text)
        assert result == "Hello World"

    def test_mixed_known_and_unknown(self):
        from utils.text.mermaid_renderer import _code_cache
        _code_cache.clear()
        _code_cache["aaaa000000000000"] = "graph TD; X;"
        text = "[mermaid:aaaa000000000000] [mermaid:bbbb000000000000]"
        result = mermaid_tags_to_code(text)
        assert "graph TD; X;" in result
        assert "bbbb000000000000" not in result


class TestRegexPatterns:
    def test_mermaid_block_re_matches_correctly(self):
        text = "```mermaid\ngraph LR; A-->B;\n```"
        match = _MERMAID_BLOCK_RE.search(text)
        assert match is not None
        assert match.group(1).strip() == "graph LR; A-->B;"

    def test_mermaid_block_re_non_mermaid_fence(self):
        text = "```python\nprint('hello')\n```"
        match = _MERMAID_BLOCK_RE.search(text)
        assert match is None

    def test_mermaid_block_re_multiline(self):
        text = "```mermaid\nsequenceDiagram\n    A->>B: Hello\n    B-->>A: World\n```"
        match = _MERMAID_BLOCK_RE.search(text)
        assert match is not None
        assert "sequenceDiagram" in match.group(1)

    def test_mermaid_block_re_tag_format(self):
        text = "[Mermaid 图表]\nflowchart LR\n    J((J)) --> A1[与门1]\n[/Mermaid]"
        match = _MERMAID_BLOCK_RE.search(text)
        assert match is not None
        assert match.group(1).strip() == "flowchart LR\n    J((J)) --> A1[与门1]"

    def test_mermaid_block_re_tag_format_short_close(self):
        text = "[Mermaid 图表]\ngraph TD\n    A --> B\n[/M图表]"
        match = _MERMAID_BLOCK_RE.search(text)
        assert match is not None
        assert match.group(1).strip() == "graph TD\n    A --> B"

    def test_mermaid_block_re_tag_format_indented(self):
        text = "说明\n[Mermaid 图表]\nflowchart LR\n    A --> B\n [/Mermaid]\n结束"
        match = _MERMAID_BLOCK_RE.search(text)
        assert match is not None
        assert "flowchart LR" in match.group(1)
        assert "A --> B" in match.group(1)

    def test_mermaid_tag_re_simple(self):
        text = "Before [mermaid:abc123def4567890] After"
        match = _MERMAID_TAG_RE.search(text)
        assert match is not None
        assert match.group(1) == "abc123def4567890"

    def test_mermaid_tag_re_no_match(self):
        text = "No mermaid tag here"
        match = _MERMAID_TAG_RE.search(text)
        assert match is None

    def test_mermaid_tag_re_wrong_length(self):
        text = "[mermaid:tooshort]"
        match = _MERMAID_TAG_RE.search(text)
        assert match is None


class TestRenderAndCacheRetry:
    @pytest.mark.asyncio
    async def test_retries_once_after_timeout(self, tmp_path, monkeypatch):
        """首次 ReadTimeout/失败后重试一次（mermaid.ink 偶发抖动）。"""
        from utils.text import mermaid_renderer as renderer

        calls = {"count": 0}

        async def fake_render(code, service_url, timeout):
            calls["count"] += 1
            if calls["count"] == 1:
                raise TimeoutError("read timeout")
            return b"PNG_DATA"

        monkeypatch.setattr(renderer, "_render_mermaid", fake_render)
        cache_dir = tmp_path / "mermaid_cache"
        cache_dir.mkdir()
        target = cache_dir / "abc123.png"

        await _render_and_cache(
            "abc123", "code", target, "https://x/img", 5
        )

        assert calls["count"] == 2
        assert target.read_bytes() == b"PNG_DATA"
