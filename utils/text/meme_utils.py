# utils/text/meme_utils.py
"""
表情包与通用文件工具模块

从 utils/media/media 拆分而来，职责：
  - 表情包标签解析 [表情:标签]
  - 表情包路径映射与存储初始化
  - 文件哈希计算
  - 标签→表情资源的回退链解析（本地文件 ➔ mface 商城表情 ➔ QQ 小黄豆 ➔ emoji ➔ 静默）
  - 三张映射表（emoji / face / mface）由 JSON 文件驱动，WebUI 可运行时修改
"""

import hashlib
import json
import re
from pathlib import Path

from base.config_view_base import get_config_view
from core.config_view import NetworkConfig
from utils.infra.cache_registry import register_cache_cleaner
from utils.infra.logger import logger


def _get_cfg() -> NetworkConfig:
    return get_config_view(NetworkConfig)


# ==================== 容器路径映射 ====================

def get_container_path(host_path: Path) -> Path:
    """将宿主机路径映射为容器内路径（配置了 container_host_home_map 时生效）。"""
    host_path_str = str(host_path.absolute())
    home = str(Path.home())
    if host_path_str.startswith(home) and _get_cfg().container_host_home_map:
        return Path(_get_cfg().container_host_home_map + host_path_str[len(home):])
    return host_path


def init_meme_storage() -> Path:
    """确保表情包存储目录存在并返回其绝对路径。"""
    storage_path = Path(_get_cfg().meme_storage_path).absolute()
    storage_path.mkdir(parents=True, exist_ok=True)
    return storage_path


def calculate_file_hash(file_path: Path) -> str:
    """分块计算文件的 SHA256 哈希；读取失败时返回空字符串。"""
    try:
        sha256 = hashlib.sha256()
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(4096), b""):
                sha256.update(chunk)
        return sha256.hexdigest()
    except Exception as e:
        logger.error(f"计算文件哈希异常 {file_path}: {e}")
        return ""


# ==================== 表情包标签解析 ====================

_MEME_TAG_PATTERN = re.compile(r"\[表情:(.*?)\]")


# =============================================================================
# 三张映射表：代码内默认值（首次运行时写入 JSON，之后由 JSON 驱动）
# =============================================================================

_MAPS_DIR = Path(__file__).parent.parent.parent / "data" / "memes"

_DEFAULT_EMOJI_MAP: dict[str, str] = {
    "开心": "😊", "高兴": "😄", "大笑": "😂", "笑": "😆",
    "生气": "😠", "愤怒": "😡", "伤心": "😢", "哭泣": "😭",
    "惊讶": "😲", "震惊": "😱", "疑惑": "🤔", "点赞": "👍",
    "ok": "👌", "胜利": "✌️", "爱心": "❤️", "心": "❤️",
    "玫瑰": "🌹", "再见": "👋", "晚安": "🌙", "早安": "🌅",
    "加油": "💪", "感谢": "🙏", "谢谢": "🙏", "鼓掌": "👏",
    "无语": "😅", "汗": "😅", "困": "😴", "摸头": "🤗", "拥抱": "🤗",
}

_DEFAULT_FACE_ID_MAP: dict[str, int] = {
    "开心": 14, "高兴": 14, "大笑": 13, "爆笑": 182, "笑": 13,
    "微笑": 14, "憨笑": 28, "呲牙": 13, "可爱": 21, "害羞": 6,
    "亲亲": 109, "飞吻": 85, "撒娇": 20, "调皮": 12, "吐舌": 19,
    "得意": 4, "傲慢": 23, "生气": 326, "愤怒": 11, "发怒": 11,
    "怒火": 11, "咒骂": 31, "鄙视": 22, "无语": 10, "晕": 34,
    "晕倒": 34, "汗": 278, "尴尬": 10, "吓": 26, "惊恐": 26,
    "恐惧": 26, "大哭": 9, "流泪": 5, "哭泣": 5, "伤心": 15,
    "委屈": 106, "难过": 15, "泪": 5, "叹息": 15, "叹气": 15,
    "惊讶": 0, "震惊": 0, "吃惊": 0, "疑问": 32, "困惑": 32,
    "发呆": 3, "睡觉": 8, "睡": 8, "困": 25, "再见": 39, "拜": 39,
    "晚安": 75, "握手": 78, "抱拳": 118, "加油": 315, "奋斗": 30,
    "强": 76, "点赞": 201, "赞": 76, "弱": 77, "抱": 222, "拥抱": 49,
    "爱心": 66, "心": 66, "心碎": 67, "玫瑰": 63, "凋谢": 64,
    "礼物": 66, "蛋糕": 53, "庆祝": 320, "鼓掌": 99, "鞭炮": 38,
    "烟花": 38, "菜刀": 56, "西瓜": 89, "咖啡": 60, "茶": 171,
    "啤酒": 60, "干杯": 124, "音乐": 30, "胜利": 79, "便便": 59,
    "月亮": 75, "太阳": 74, "星星": 74, "猪头": 46, "幽灵": 37,
    "骷髅": 37, "闪电": 29, "下雨": 38, "雪": 38,
    "求": 122, "拜托": 122, "OK": 124, "ok": 124, "NO": 123, "不": 123,
    "转圈": 125, "投降": 125, "糗大了": 100, "坏笑": 101,
    "左哼哼": 102, "右哼哼": 103, "哈欠": 104, "可怜": 111,
    "小丑": 111, "阴险": 11, "惊叹": 0, "咦": 32,
    "捂脸": 264, "笑哭": 182, "比心": 319, "无奈": 174,
    "暗中观察": 269, "酸了": 273, "摸鱼": 285,
}

_DEFAULT_MFACE_MAP: dict[str, dict[str, str]] = {
    "开心": {"emoji_package_id": "1", "emoji_id": "108", "key": "开心", "summary": "[开心]"},
    "大笑": {"emoji_package_id": "1", "emoji_id": "101", "key": "大笑", "summary": "[大笑]"},
    "心": {"emoji_package_id": "1", "emoji_id": "109", "key": "心", "summary": "[心]"},
    "点赞": {"emoji_package_id": "1", "emoji_id": "115", "key": "点赞", "summary": "[点赞]"},
    "惊讶": {"emoji_package_id": "1", "emoji_id": "148", "key": "惊讶", "summary": "[惊讶]"},
    "哭泣": {"emoji_package_id": "1", "emoji_id": "114", "key": "哭泣", "summary": "[哭泣]"},
    "生气": {"emoji_package_id": "1", "emoji_id": "106", "key": "生气", "summary": "[生气]"},
    "爱你": {"emoji_package_id": "1", "emoji_id": "150", "key": "爱你", "summary": "[爱你]"},
    "晚安": {"emoji_package_id": "1", "emoji_id": "143", "key": "晚安", "summary": "[晚安]"},
    "摸头": {"emoji_package_id": "1", "emoji_id": "146", "key": "摸头", "summary": "[摸头]"},
    "抱抱": {"emoji_package_id": "1", "emoji_id": "151", "key": "抱抱", "summary": "[抱抱]"},
    "飞吻": {"emoji_package_id": "1", "emoji_id": "158", "key": "飞吻", "summary": "[飞吻]"},
    "亲亲": {"emoji_package_id": "1", "emoji_id": "159", "key": "亲亲", "summary": "[亲亲]"},
    "可爱": {"emoji_package_id": "1", "emoji_id": "155", "key": "可爱", "summary": "[可爱]"},
    "调皮": {"emoji_package_id": "1", "emoji_id": "104", "key": "调皮", "summary": "[调皮]"},
    "疑问": {"emoji_package_id": "1", "emoji_id": "107", "key": "疑问", "summary": "[疑问]"},
    "再见": {"emoji_package_id": "1", "emoji_id": "113", "key": "再见", "summary": "[再见]"},
    "加油": {"emoji_package_id": "1", "emoji_id": "116", "key": "加油", "summary": "[加油]"},
    "拜托": {"emoji_package_id": "1", "emoji_id": "147", "key": "拜托", "summary": "[拜托]"},
    "庆祝": {"emoji_package_id": "1", "emoji_id": "144", "key": "庆祝", "summary": "[庆祝]"},
    "干杯": {"emoji_package_id": "1", "emoji_id": "145", "key": "干杯", "summary": "[干杯]"},
    "无语": {"emoji_package_id": "1", "emoji_id": "149", "key": "无语", "summary": "[无语]"},
    "尴尬": {"emoji_package_id": "1", "emoji_id": "141", "key": "尴尬", "summary": "[尴尬]"},
    "发呆": {"emoji_package_id": "1", "emoji_id": "142", "key": "发呆", "summary": "[发呆]"},
    "睡觉": {"emoji_package_id": "1", "emoji_id": "110", "key": "睡觉", "summary": "[睡觉]"},
    "恐惧": {"emoji_package_id": "1", "emoji_id": "112", "key": "恐惧", "summary": "[恐惧]"},
    "伤心": {"emoji_package_id": "1", "emoji_id": "114", "key": "伤心", "summary": "[伤心]"},
}


# =============================================================================
# JSON 加载/保存工具
# =============================================================================

_MAP_FILES: dict[str, str] = {
    "emoji": "emoji_map.json",
    "face": "face_map.json",
    "mface": "mface_map.json",
}


def _map_path(name: str) -> Path:
    return _MAPS_DIR / _MAP_FILES[name]


def _load_json_map(name: str, default: dict) -> dict:
    """从 JSON 加载映射表；文件不存在时以默认值创建。"""
    path = _map_path(name)
    if path.exists():
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            logger.debug(f"表情映射 {name}: 从 {path} 加载了 {len(data)} 条")
            return data
        except Exception as e:
            logger.warning(f"加载 {path} 失败 ({e})，使用默认值")
    _MAPS_DIR.mkdir(parents=True, exist_ok=True)
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(default, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.warning(f"写入 {path} 失败 ({e})")
    return dict(default)


def _save_json_map(name: str, data: dict) -> None:
    """将映射表持久化到 JSON。"""
    path = _map_path(name)
    try:
        _MAPS_DIR.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.warning(f"持久化 {path} 失败 ({e})")


# 模块加载时初始化——从 JSON 加载，缺失则写入默认值
_TAG_EMOJI_MAP: dict[str, str] = _load_json_map("emoji", _DEFAULT_EMOJI_MAP)
_TAG_FACE_ID_MAP: dict[str, int] = _load_json_map("face", {k: int(v) for k, v in _DEFAULT_FACE_ID_MAP.items()})
_TAG_MFACE_MAP: dict[str, dict[str, str]] = _load_json_map("mface", _DEFAULT_MFACE_MAP)


def reload_meme_maps() -> None:
    """从磁盘 JSON 重新加载三张表情映射表（热重载时调用）。

    映射表以 data/memes/*.json 为持久化源（WebUI 编辑实时写入），
    因此清理语义是"重载"而非清空——保留 WebUI 运行时编辑，
    同时拾取对 JSON 文件的外部修改。
    """
    _TAG_EMOJI_MAP.clear()
    _TAG_EMOJI_MAP.update(_load_json_map("emoji", _DEFAULT_EMOJI_MAP))
    _TAG_FACE_ID_MAP.clear()
    _TAG_FACE_ID_MAP.update(
        _load_json_map("face", {k: int(v) for k, v in _DEFAULT_FACE_ID_MAP.items()})
    )
    _TAG_MFACE_MAP.clear()
    _TAG_MFACE_MAP.update(_load_json_map("mface", _DEFAULT_MFACE_MAP))


register_cache_cleaner(reload_meme_maps)


# =============================================================================
# 标签解析函数（依赖 _TAG_EMOJI_MAP）
# =============================================================================


def extract_meme_tags(text: str) -> tuple[str, list[str]]:
    """提取文本中所有 [表情:标签]，返回 (去除标签后的文本, 标签列表)。"""
    tags = []
    for m in _MEME_TAG_PATTERN.finditer(text):
        tag = m.group(1).strip()
        if tag:
            tags.append(tag)
    clean_text = _MEME_TAG_PATTERN.sub("", text).strip()
    return clean_text, tags


def extract_meme_tag(text: str) -> tuple[str, str | None]:
    """提取文本中的第一个 [表情:标签]，无标签时返回 (原文, None)。"""
    clean_text, tags = extract_meme_tags(text)
    return clean_text, tags[0] if tags else None


def split_meme_segments(text: str) -> list[dict]:
    """按 [表情:标签] 切分文本为有序片段列表。

    片段格式：{"type": "text", "content": str} 或 {"type": "tag", "content": 标签}。
    """
    segments = []
    last_end = 0
    for m in _MEME_TAG_PATTERN.finditer(text):
        start, end = m.span()
        tag = m.group(1).strip()
        if start > last_end:
            text_before = text[last_end:start].strip()
            if text_before:
                segments.append({"type": "text", "content": text_before})
        if tag:
            segments.append({"type": "tag", "content": tag})
        last_end = end
    if last_end < len(text):
        remaining = text[last_end:].strip()
        if remaining:
            segments.append({"type": "text", "content": remaining})
    return segments


def tag_to_emoji(tag: str) -> str | None:
    """标签 → emoji 字符：先精确匹配（小写），再子串包含模糊匹配。"""
    tag_lower = tag.strip().lower()
    if tag_lower in _TAG_EMOJI_MAP:
        return _TAG_EMOJI_MAP[tag_lower]
    for key, emoji in _TAG_EMOJI_MAP.items():
        if key in tag_lower or tag_lower in key:
            return emoji
    return None


# =============================================================================
# 回退链解析：标签 → 最佳可用表情资源
# =============================================================================

MemeResolution = tuple[str | None, dict | None]


async def resolve_meme_tag(tag: str, meme_service=None) -> MemeResolution:
    """按回退链解析标签到可用表情资源。

    回退顺序：本地表情包文件 ➔ mface 商城表情 ➔ QQ 小黄豆 face_id ➔ emoji ➔ 静默。

    Args:
        tag: 表情标签（如 "开心"）
        meme_service: 可选的表情包服务；查询失败时继续回退到本地映射

    Returns:
        (资源类型, 载荷)：类型为 "image"/"mface"/"face"/"text" 或 None（无资源）。
    """
    tag_lower = tag.strip().lower()
    if not tag_lower:
        return None, None

    if meme_service is not None:
        try:
            meme_path = await meme_service.get_meme_by_tag_fuzzy(tag)
            if meme_path:
                abs_path = Path(meme_path).absolute()
                return "image", {
                    "file": str(get_container_path(abs_path)),
                    "host_path": str(abs_path),
                    "original_path": meme_path,
                }
        except Exception as e:
            logger.debug(f"表情包标签解析失败，回退到本地映射（tag={tag}）: {e}")

    mface_params = _resolve_tag_fuzzy(tag_lower, _TAG_MFACE_MAP)
    if mface_params is not None:
        return "mface", dict(mface_params)

    face_id = _resolve_tag_fuzzy_int(tag_lower, _TAG_FACE_ID_MAP)
    if face_id is not None:
        return "face", {"id": str(face_id)}

    emoji_char = tag_to_emoji(tag)
    if emoji_char is not None:
        return "text", {"text": emoji_char}

    return None, None


def _resolve_tag_fuzzy(tag_lower: str, mapping: dict) -> dict | None:
    """映射表模糊匹配：精确命中优先，否则按子串包含匹配返回首个条目。"""
    if tag_lower in mapping:
        return mapping[tag_lower]
    for key, value in mapping.items():
        if key in tag_lower or tag_lower in key:
            return value
    return None


def _resolve_tag_fuzzy_int(tag_lower: str, mapping: dict) -> int | None:
    """整数值映射表的模糊匹配（逻辑同 _resolve_tag_fuzzy，值类型为 int）。"""
    if tag_lower in mapping:
        return mapping[tag_lower]
    for key, value in mapping.items():
        if key in tag_lower or tag_lower in key:
            return value
    return None


# =============================================================================
# WebUI 可调用的运行时修改接口
# =============================================================================

def get_emoji_map() -> dict:
    """返回 emoji 映射表的副本（WebUI 展示用）。"""
    return dict(_TAG_EMOJI_MAP)


def set_emoji_mapping(tag: str, emoji_char: str) -> None:
    """新增/更新 emoji 映射并持久化到 JSON。"""
    _TAG_EMOJI_MAP[tag] = emoji_char
    _save_json_map("emoji", _TAG_EMOJI_MAP)


def delete_emoji_mapping(tag: str) -> bool:
    """删除 emoji 映射并持久化；不存在时返回 False。"""
    result = _TAG_EMOJI_MAP.pop(tag, None)
    if result is not None:
        _save_json_map("emoji", _TAG_EMOJI_MAP)
        return True
    return False


def get_mface_map() -> dict:
    """返回 mface 商城表情映射表的副本（WebUI 展示用）。"""
    return dict(_TAG_MFACE_MAP)


def set_mface_mapping(tag: str, params: dict) -> None:
    """新增/更新 mface 映射并持久化到 JSON。"""
    _TAG_MFACE_MAP[tag] = {k: str(v) for k, v in params.items()}
    _save_json_map("mface", _TAG_MFACE_MAP)


def delete_mface_mapping(tag: str) -> bool:
    """删除 mface 映射并持久化；不存在时返回 False。"""
    result = _TAG_MFACE_MAP.pop(tag, None)
    if result is not None:
        _save_json_map("mface", _TAG_MFACE_MAP)
        return True
    return False


def get_face_id_map() -> dict:
    """返回 face_id 映射表的副本（WebUI 展示用）。"""
    return dict(_TAG_FACE_ID_MAP)


def get_face_preview_url(face_id: int) -> str:
    """获取 QQ 小黄豆表情的预览图片 URL。

    注意：QQ 官方未提供公开的 CDN 接口。返回空字符串表示无可用预览图。
    前端可改用表情 ID 或标签名作为文本占位。
    https://qq-face.vercel.app/ 等第三方 CDN 在部分地区不可达，不推荐使用。
    """
    return ""
    # 若需自建代理，格式参考：
    # 静态 png: https://qq-face.vercel.app/static/s{face_id}.png
    # 动态 gif: https://qq-face.vercel.app/gif/s{face_id}.gif


def set_face_mapping(tag: str, face_id: int) -> None:
    """新增/更新 face_id 映射并持久化到 JSON。"""
    _TAG_FACE_ID_MAP[tag] = face_id
    _save_json_map("face", _TAG_FACE_ID_MAP)


def delete_face_mapping(tag: str) -> bool:
    """删除 face_id 映射并持久化；不存在时返回 False。"""
    result = _TAG_FACE_ID_MAP.pop(tag, None)
    if result is not None:
        _save_json_map("face", _TAG_FACE_ID_MAP)
        return True
    return False
