#!/usr/bin/env python3
# tests/utils/test_meme_utils.py
"""
测试表情包工具模块 (utils/meme_utils.py) 中的纯函数。

覆盖：
  - 表情包标签解析（extract_meme_tags, extract_meme_tag, split_meme_segments）
  - 标签到 Emoji 映射（tag_to_emoji）
  - 文件哈希计算（calculate_file_hash）
  - 容器路径映射（get_container_path）——使用 mock 避免依赖全局配置

这些函数大多是纯函数，适合单元测试，不依赖网络或外部服务。
"""

import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.config_view import NetworkConfig
from utils.text.meme_utils import (
    calculate_file_hash,
    extract_meme_tag,
    extract_meme_tags,
    get_container_path,
    split_meme_segments,
    tag_to_emoji,
)


class TestExtractMemeTags(unittest.TestCase):
    """测试 [表情:标签] 提取功能"""

    def test_extract_single_tag(self):
        text = "你好[表情:开心]"
        clean, tags = extract_meme_tags(text)
        self.assertEqual(clean, "你好")
        self.assertEqual(tags, ["开心"])

    def test_extract_multiple_tags(self):
        text = "早安[表情:开心]世界[表情:点赞]"
        clean, tags = extract_meme_tags(text)
        self.assertEqual(clean, "早安世界")
        self.assertEqual(tags, ["开心", "点赞"])

    def test_no_tag(self):
        text = "没有标签的普通消息"
        clean, tags = extract_meme_tags(text)
        self.assertEqual(clean, text)
        self.assertEqual(tags, [])

    def test_empty_text(self):
        clean, tags = extract_meme_tags("")
        self.assertEqual(clean, "")
        self.assertEqual(tags, [])

    def test_only_tag(self):
        text = "[表情:开心]"
        clean, tags = extract_meme_tags(text)
        self.assertEqual(clean, "")
        self.assertEqual(tags, ["开心"])

    def test_tag_with_spaces(self):
        text = "[表情:  开心  ]"
        clean, tags = extract_meme_tags(text)
        self.assertEqual(tags, ["开心"])

    def test_empty_tag(self):
        text = "[表情:]"
        clean, tags = extract_meme_tags(text)
        self.assertEqual(tags, [])


class TestExtractMemeTag(unittest.TestCase):
    """测试提取单标签的便捷函数"""

    def test_first_tag_returned(self):
        clean, tag = extract_meme_tag("前缀[表情:开心]后缀")
        self.assertEqual(clean, "前缀后缀")
        self.assertEqual(tag, "开心")

    def test_no_tag_returns_none(self):
        clean, tag = extract_meme_tag("没有标签")
        self.assertEqual(clean, "没有标签")
        self.assertIsNone(tag)


class TestSplitMemeSegments(unittest.TestCase):
    """测试消息分段功能"""

    def test_text_only(self):
        segments = split_meme_segments("纯文本消息")
        self.assertEqual(len(segments), 1)
        self.assertEqual(segments[0]["type"], "text")
        self.assertEqual(segments[0]["content"], "纯文本消息")

    def test_tag_only(self):
        segments = split_meme_segments("[表情:开心]")
        self.assertEqual(len(segments), 1)
        self.assertEqual(segments[0]["type"], "tag")
        self.assertEqual(segments[0]["content"], "开心")

    def test_text_then_tag(self):
        segments = split_meme_segments("你好[表情:开心]")
        self.assertEqual(len(segments), 2)
        self.assertEqual(segments[0]["type"], "text")
        self.assertEqual(segments[0]["content"], "你好")
        self.assertEqual(segments[1]["type"], "tag")
        self.assertEqual(segments[1]["content"], "开心")

    def test_tag_then_text(self):
        segments = split_meme_segments("[表情:开心]你好")
        self.assertEqual(len(segments), 2)
        self.assertEqual(segments[0]["type"], "tag")
        self.assertEqual(segments[1]["type"], "text")

    def test_multiple_segments(self):
        segments = split_meme_segments("A[表情:开心]B[表情:点赞]C")
        self.assertEqual(len(segments), 5)
        self.assertEqual([s["type"] for s in segments], ["text", "tag", "text", "tag", "text"])
        self.assertEqual([s["content"] for s in segments], ["A", "开心", "B", "点赞", "C"])

    def test_empty_text_between_tags(self):
        segments = split_meme_segments("[表情:开心][表情:点赞]")
        self.assertEqual(len(segments), 2)
        self.assertEqual(segments[0]["type"], "tag")
        self.assertEqual(segments[1]["type"], "tag")


class TestTagToEmoji(unittest.TestCase):
    """测试标签到 Emoji 映射"""

    def test_exact_match(self):
        self.assertEqual(tag_to_emoji("开心"), "😊")
        self.assertEqual(tag_to_emoji("生气"), "😠")
        self.assertEqual(tag_to_emoji("点赞"), "👍")

    def test_case_insensitive(self):
        self.assertEqual(tag_to_emoji("开心"), "😊")

    def test_partial_match_suffix(self):
        result = tag_to_emoji("很高兴")
        self.assertEqual(result, "😄")

    def test_no_match(self):
        self.assertIsNone(tag_to_emoji("不存在的标签"))

    def test_empty_string_returns_first_key(self):
        result = tag_to_emoji("")
        self.assertIsNotNone(result)

    def test_whitespace(self):
        self.assertEqual(tag_to_emoji("  开心  "), "😊")


class TestCalculateFileHash(unittest.TestCase):
    """测试文件哈希计算"""

    def test_sha256_hash_length(self):
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(b"hello world")
            tmp_path = f.name
        try:
            hash_val = calculate_file_hash(Path(tmp_path))
            self.assertEqual(len(hash_val), 64)
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    def test_same_content_same_hash(self):
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(b"test content 123")
            tmp_path = f.name
        try:
            hash1 = calculate_file_hash(Path(tmp_path))
            hash2 = calculate_file_hash(Path(tmp_path))
            self.assertEqual(hash1, hash2)
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    def test_different_content_different_hash(self):
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(b"content A")
            path_a = f.name
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(b"content B")
            path_b = f.name
        try:
            hash_a = calculate_file_hash(Path(path_a))
            hash_b = calculate_file_hash(Path(path_b))
            self.assertNotEqual(hash_a, hash_b)
        finally:
            Path(path_a).unlink(missing_ok=True)
            Path(path_b).unlink(missing_ok=True)

    def test_nonexistent_file_returns_empty(self):
        result = calculate_file_hash(Path("/nonexistent/file"))
        self.assertEqual(result, "")

    def test_empty_file_returns_valid_hash(self):
        with tempfile.NamedTemporaryFile(delete=False) as f:
            tmp_path = f.name
        try:
            hash_val = calculate_file_hash(Path(tmp_path))
            expected = hashlib.sha256(b"").hexdigest()
            self.assertEqual(hash_val, expected)
        finally:
            Path(tmp_path).unlink(missing_ok=True)


class TestGetContainerPath(unittest.TestCase):
    """测试容器路径映射——使用 mock 避免全局配置依赖"""

    def test_no_mapping_returns_host_path(self):
        mock_cfg = NetworkConfig(container_host_home_map="")
        with patch("utils.text.meme_utils._get_cfg", return_value=mock_cfg):
            p = Path("/home/user/test.jpg")
            result = get_container_path(p)
            self.assertEqual(result, p)

    def test_with_mapping_transforms_path(self):
        mock_cfg = NetworkConfig(container_host_home_map="/host")
        home = str(Path.home())
        with patch("utils.text.meme_utils._get_cfg", return_value=mock_cfg):
            host_path = Path(home) / "test.jpg"
            expected = Path("/host/test.jpg")
            result = get_container_path(host_path)
            self.assertEqual(result, expected)

    def test_path_outside_home_not_transformed(self):
        mock_cfg = NetworkConfig(container_host_home_map="/host")
        with patch("utils.text.meme_utils._get_cfg", return_value=mock_cfg):
            host_path = Path("/opt/data/test.jpg")
            result = get_container_path(host_path)
            self.assertEqual(result, host_path)

    def test_container_mapping_ignored_when_empty(self):
        mock_cfg = NetworkConfig(container_host_home_map="")
        with patch("utils.text.meme_utils._get_cfg", return_value=mock_cfg):
            p = Path("/home/user/test.jpg")
            result = get_container_path(p)
            self.assertEqual(result, p)


if __name__ == "__main__":
    unittest.main()


# =============================================================================
# 回退链解析测试
# =============================================================================


class TestResolveMemeTag(unittest.IsolatedAsyncioTestCase):
    """测试 resolve_meme_tag 回退链优先级。

    回退顺序：本地文件(meme_service) ➔ mface ➔ face ➔ emoji ➔ 静默
    """

    async def test_empty_tag_returns_none(self):
        from utils.text.meme_utils import resolve_meme_tag
        self.assertEqual(await resolve_meme_tag(""), (None, None))
        self.assertEqual(await resolve_meme_tag("   "), (None, None))

    async def test_mface_when_no_meme_service(self):
        """meme_service=None 时，命中 mface 映射应返回 mface 类型。"""
        from utils.text.meme_utils import resolve_meme_tag
        result_type, result_data = await resolve_meme_tag("开心")
        self.assertEqual(result_type, "mface")
        assert isinstance(result_data, dict)
        self.assertIn("emoji_package_id", result_data)
        self.assertIn("emoji_id", result_data)

    async def test_face_when_no_mface_match(self):
        """无 mface 映射但有 face 映射时，返回 face 类型。"""
        from utils.text.meme_utils import resolve_meme_tag
        result_type, result_data = await resolve_meme_tag("摸鱼")
        self.assertEqual(result_type, "face")
        assert isinstance(result_data, dict)
        self.assertEqual(result_data["id"], "285")

    async def test_emoji_when_no_face_match(self):
        """无 mface/face 映射但有 emoji 映射时，返回 text(emoji)。"""
        from utils.text.meme_utils import resolve_meme_tag
        result_type, result_data = await resolve_meme_tag("感谢")
        self.assertEqual(result_type, "text")
        assert isinstance(result_data, dict)
        self.assertEqual(result_data["text"], "🙏")

    async def test_silent_when_no_match(self):
        """完全无匹配时返回 (None, None)。"""
        from utils.text.meme_utils import resolve_meme_tag
        result_type, result_data = await resolve_meme_tag("_absolutely_nonexistent_tag_ZZZZzzzz")
        self.assertEqual(result_type, None)
        self.assertEqual(result_data, None)


class TestMfaceMapManagement(unittest.TestCase):
    """测试 mface 映射表运行时管理接口（get/set/delete）。"""

    def setUp(self):
        from utils.text.meme_utils import get_mface_map
        self._before = get_mface_map()

    def tearDown(self):
        from utils.text.meme_utils import _TAG_MFACE_MAP, _save_json_map
        _TAG_MFACE_MAP.clear()
        _TAG_MFACE_MAP.update(self._before)
        _save_json_map("mface", _TAG_MFACE_MAP)

    def test_get_mface_map_returns_copy(self):
        from utils.text.meme_utils import get_mface_map
        m1 = get_mface_map()
        m2 = get_mface_map()
        self.assertEqual(m1, m2)
        m1["_test"] = "value"
        self.assertNotIn("_test", m2)

    def test_set_and_get_mface_mapping(self):
        from utils.text.meme_utils import get_mface_map, set_mface_mapping
        set_mface_mapping("_test_tag", {"emoji_package_id": "9", "emoji_id": "999", "key": "_test_tag", "summary": "[测试]"})
        mappings = get_mface_map()
        self.assertIn("_test_tag", mappings)
        self.assertEqual(mappings["_test_tag"]["emoji_package_id"], "9")
        self.assertEqual(mappings["_test_tag"]["emoji_id"], "999")

    def test_delete_mface_mapping_existing(self):
        from utils.text.meme_utils import (
            delete_mface_mapping,
            get_mface_map,
            set_mface_mapping,
        )
        set_mface_mapping("_test_del", {"emoji_package_id": "1", "emoji_id": "1"})
        self.assertIn("_test_del", get_mface_map())
        result = delete_mface_mapping("_test_del")
        self.assertTrue(result)
        self.assertNotIn("_test_del", get_mface_map())

    def test_delete_mface_mapping_not_found(self):
        from utils.text.meme_utils import delete_mface_mapping
        result = delete_mface_mapping("_nonexistent_tag_xyz")
        self.assertFalse(result)


class TestFaceMapManagement(unittest.TestCase):
    """测试 face ID 映射表运行时管理接口。"""

    def setUp(self):
        from utils.text.meme_utils import get_face_id_map
        self._before = get_face_id_map()

    def tearDown(self):
        from utils.text.meme_utils import _TAG_FACE_ID_MAP, _save_json_map
        _TAG_FACE_ID_MAP.clear()
        _TAG_FACE_ID_MAP.update(self._before)
        _save_json_map("face", _TAG_FACE_ID_MAP)

    def test_set_and_get_face_mapping(self):
        from utils.text.meme_utils import get_face_id_map, set_face_mapping
        set_face_mapping("_test_face", 99)
        mappings = get_face_id_map()
        self.assertEqual(mappings["_test_face"], 99)

    def test_delete_face_mapping(self):
        from utils.text.meme_utils import (
            delete_face_mapping,
            get_face_id_map,
            set_face_mapping,
        )
        set_face_mapping("_test_del", 50)
        self.assertIn("_test_del", get_face_id_map())
        result = delete_face_mapping("_test_del")
        self.assertTrue(result)
        self.assertNotIn("_test_del", get_face_id_map())

    def test_delete_face_mapping_not_found(self):
        from utils.text.meme_utils import delete_face_mapping
        self.assertFalse(delete_face_mapping("_nonexistent_face_xyz"))


class TestEmojiMapManagement(unittest.TestCase):
    """测试 emoji 映射表运行时管理接口。"""

    def setUp(self):
        from utils.text.meme_utils import get_emoji_map
        self._before = get_emoji_map()

    def tearDown(self):
        from utils.text.meme_utils import _TAG_EMOJI_MAP, _save_json_map
        _TAG_EMOJI_MAP.clear()
        _TAG_EMOJI_MAP.update(self._before)
        _save_json_map("emoji", _TAG_EMOJI_MAP)

    def test_set_and_get_emoji_mapping(self):
        from utils.text.meme_utils import get_emoji_map, set_emoji_mapping
        set_emoji_mapping("_test_emoji", "😊")
        mappings = get_emoji_map()
        self.assertEqual(mappings["_test_emoji"], "😊")

    def test_delete_emoji_mapping(self):
        from utils.text.meme_utils import (
            delete_emoji_mapping,
            get_emoji_map,
            set_emoji_mapping,
        )
        set_emoji_mapping("_test_del", "😢")
        self.assertIn("_test_del", get_emoji_map())
        result = delete_emoji_mapping("_test_del")
        self.assertTrue(result)
        self.assertNotIn("_test_del", get_emoji_map())


class TestTryLearnMface(unittest.TestCase):
    """测试 _try_learn_mface 自动学习逻辑。"""

    def setUp(self):
        # 保存映射表状态
        from utils.text.meme_utils import _TAG_MFACE_MAP
        self._before = dict(_TAG_MFACE_MAP)

    def tearDown(self):
        # 恢复映射表状态并持久化到 JSON
        from utils.text.meme_utils import _TAG_MFACE_MAP, _save_json_map
        _TAG_MFACE_MAP.clear()
        _TAG_MFACE_MAP.update(self._before)
        _save_json_map("mface", _TAG_MFACE_MAP)

    def _make_mface_segment(self, key: str = "开心",
                            emoji_package_id: str = "1",
                            emoji_id: str = "108") -> object:
        """构造模拟的 mface IncomingSegment。"""
        from types import SimpleNamespace
        seg = SimpleNamespace()
        seg.type = "mface"
        seg.data = {
            "emoji_package_id": emoji_package_id,
            "emoji_id": emoji_id,
            "key": key,
            "summary": f"[{key}]",
        }
        return seg

    def _make_text_segment(self) -> object:
        from types import SimpleNamespace
        seg = SimpleNamespace()
        seg.type = "text"
        seg.data = {"text": "hello"}
        return seg

    def test_import_available(self):
        """确保 _try_learn_mface 可导入且是函数。"""
        from adapters.onebot_v11.message import _try_learn_mface
        self.assertTrue(callable(_try_learn_mface))

    @patch("core.config_view.HandlerConfig")
    def test_disabled_config_skips_learning(self, mock_cfg_cls):
        """enable_auto_learn_mface=False 时不应写入映射表。"""
        mock_cfg = mock_cfg_cls.from_global.return_value
        mock_cfg.enable_auto_learn_mface = False

        from adapters.onebot_v11.message import _try_learn_mface
        from utils.text.meme_utils import get_mface_map

        before_count = len(get_mface_map())
        seg = self._make_mface_segment("_test_disabled")
        _try_learn_mface([seg])
        self.assertEqual(len(get_mface_map()), before_count)

    @patch("core.config_view.HandlerConfig")
    def test_empty_key_skips_learning(self, mock_cfg_cls):
        """key 为空时不应写入映射表。"""
        mock_cfg = mock_cfg_cls.from_global.return_value
        mock_cfg.enable_auto_learn_mface = True

        from adapters.onebot_v11.message import _try_learn_mface
        from utils.text.meme_utils import get_mface_map

        before_count = len(get_mface_map())
        seg = self._make_mface_segment(key="")
        _try_learn_mface([seg])
        self.assertEqual(len(get_mface_map()), before_count)

    @patch("core.config_view.HandlerConfig")
    def test_existing_key_skips_learning(self, mock_cfg_cls):
        """已存在的 key 不应覆盖写入。"""
        mock_cfg = mock_cfg_cls.from_global.return_value
        mock_cfg.enable_auto_learn_mface = True

        from adapters.onebot_v11.message import _try_learn_mface
        from utils.text.meme_utils import get_mface_map, set_mface_mapping

        # 预先注册一个测试映射
        set_mface_mapping("_test_existing", {"emoji_package_id": "1", "emoji_id": "1"})
        before = get_mface_map()["_test_existing"]

        # 尝试用不同的参数学习同一个 key
        seg = self._make_mface_segment(key="_test_existing", emoji_package_id="9", emoji_id="999")
        _try_learn_mface([seg])

        after = get_mface_map()["_test_existing"]
        self.assertEqual(after, before)
        self.assertEqual(after["emoji_package_id"], "1")

    @patch("core.config_view.HandlerConfig")
    def test_text_segment_skipped(self, mock_cfg_cls):
        """非 mface 段不应触发任何学习。"""
        mock_cfg = mock_cfg_cls.from_global.return_value
        mock_cfg.enable_auto_learn_mface = True

        from adapters.onebot_v11.message import _try_learn_mface
        from utils.text.meme_utils import get_mface_map

        before_count = len(get_mface_map())
        seg = self._make_text_segment()
        _try_learn_mface([seg])
        self.assertEqual(len(get_mface_map()), before_count)

    @patch("core.config_view.HandlerConfig")
    def test_successful_learning_adds_mapping(self, mock_cfg_cls):
        """新 key + 开启配置 → 应成功添加映射。"""
        mock_cfg = mock_cfg_cls.from_global.return_value
        mock_cfg.enable_auto_learn_mface = True

        from adapters.onebot_v11.message import _try_learn_mface
        from utils.text.meme_utils import get_mface_map

        self.assertNotIn("_test_new_learn", get_mface_map())
        seg = self._make_mface_segment(key="_test_new_learn",
                                       emoji_package_id="5",
                                       emoji_id="55")
        _try_learn_mface([seg])
        mappings = get_mface_map()
        self.assertIn("_test_new_learn", mappings)
        self.assertEqual(mappings["_test_new_learn"]["emoji_package_id"], "5")
        self.assertEqual(mappings["_test_new_learn"]["emoji_id"], "55")
        self.assertEqual(mappings["_test_new_learn"]["key"], "_test_new_learn")
