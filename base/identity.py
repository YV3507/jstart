# base/identity.py
"""
跨平台身份命名空间工具。

背景：
  OneBot（QQ）时代，业务层把 `user_id` 当成"QQ 号整数"：权限表、限流键、
  会话键、记忆归属、日志脱敏都直接使用（或 `int()` 强转）这个值。
  引入微信、官方 QQ Bot 后，openid / wxid 都是不透明字符串，且不同平台
  （乃至同一平台的不同 AppID）之间可能重号。因此业务层统一改用

      {platform}:{kind}:{raw}

  形式的字符串标识，数值解析只发生在适配器边界。

格式（全部小写，冒号分隔）：
  - ``{platform}:u:{raw_user}``            用户（私聊 / 全局用户视角）
  - ``{platform}:g:{raw_group}``           群组
  - ``{platform}:gu:{raw_group}:{raw_member}``
                                           群内成员（平台按群隔离用户时使用，
                                           例如官方 QQ Bot 的 member_openid）
  - ``{platform}:bot``                     机器人自身

已内置平台：
  - ``qq``    — OneBot V11（QQ 号）
  - ``wechat``— 微信桥接（wx_user_id）
  - ``qqbot`` — 官方 QQ Bot（openid，预留）

设计原则：
  - 纯函数、无副作用、无第三方依赖
  - 不校验"ID 是否真实存在"，只做格式归一层
  - 兼容历史数据：纯数字字符串 / int 会被规范化为 ``qq:u:`` 或 ``qq:g:``
"""

from __future__ import annotations

import re

PLATFORM_QQ = "qq"
"""OneBot V11（QQ 号）平台标识。"""

PLATFORM_WECHAT = "wechat"
"""微信桥接平台标识。"""

PLATFORM_QQBOT = "qqbot"
"""官方 QQ Bot 平台标识（openid，预留）。"""

SUPPORTED_PLATFORMS = frozenset({PLATFORM_QQ, PLATFORM_WECHAT, PLATFORM_QQBOT})
"""内置平台标识集合（仅用于文档/校验，解析时允许未来新平台）。"""

KIND_USER = "u"
KIND_GROUP = "g"
KIND_GROUP_MEMBER = "gu"
KIND_BOT = "bot"

ALL_AT_TARGET = "all"
"""@全体成员 的特殊目标值（不参与命名空间化）。"""

_NAMESPACED_RE = re.compile(
    r"^(?P<platform>[a-z][a-z0-9_]*):(?P<kind>u|gu|g|bot)(?::(?P<raw>.+))?$"
)


def make_user_id(platform: str, raw: object) -> str:
    """构造 ``{platform}:u:{raw}`` 形式的用户 ID。"""
    return f"{str(platform).lower()}:{KIND_USER}:{raw}"


def make_group_id(platform: str, raw: object) -> str:
    """构造 ``{platform}:g:{raw}`` 形式的群组 ID。"""
    return f"{str(platform).lower()}:{KIND_GROUP}:{raw}"


def make_group_member_id(platform: str, group_raw: object, member_raw: object) -> str:
    """构造 ``{platform}:gu:{group}:{member}`` 形式的群内成员 ID。"""
    return f"{str(platform).lower()}:{KIND_GROUP_MEMBER}:{group_raw}:{member_raw}"


def make_bot_id(platform: str) -> str:
    """构造 ``{platform}:bot`` 形式的机器人自身 ID。"""
    return f"{str(platform).lower()}:{KIND_BOT}"


def is_namespaced(value: object) -> bool:
    """判断值是否已经是 ``{platform}:{kind}:{raw}`` 命名空间格式。"""
    if value is None:
        return False
    return _NAMESPACED_RE.match(str(value)) is not None


def split_id(value: object) -> tuple[str, str, str]:
    """拆分命名空间 ID 为 ``(platform, kind, raw)``。

    Raises:
        ValueError: 值不是命名空间格式
    """
    matched = _NAMESPACED_RE.match(str(value))
    if matched is None:
        raise ValueError(f"不是命名空间 ID: {value!r}")
    return matched.group("platform"), matched.group("kind"), matched.group("raw") or ""


def platform_of(value: object, default: str | None = None) -> str | None:
    """提取 ID 的平台标识；非命名空间格式返回 ``default``。"""
    if not is_namespaced(value):
        return default
    return split_id(value)[0]


def raw_id(value: object) -> str:
    """去掉命名空间，返回平台原始 ID；非命名空间格式原样返回字符串。"""
    if value is None:
        return ""
    if is_namespaced(value):
        return split_id(value)[2]
    return str(value)


def normalize_user_id(value: object, platform: str = PLATFORM_QQ) -> str:
    """把任意用户 ID 规范化为命名空间字符串。

    - ``None`` / 空串 → ``""``
    - 已经是命名空间格式 → 原样返回
    - ``int`` / 纯数字字符串 → ``{platform}:u:{value}``（兼容历史 QQ 号数据）
    - 其他字符串 → ``{platform}:u:{value}``（如微信 wxid）
    """
    if value is None:
        return ""
    text = str(value).strip()
    if not text:
        return ""
    if is_namespaced(text):
        return text
    return make_user_id(platform, text)


def normalize_group_id(value: object, platform: str = PLATFORM_QQ) -> str:
    """把任意群组 ID 规范化为命名空间字符串（语义同 :func:`normalize_user_id`）。"""
    if value is None:
        return ""
    text = str(value).strip()
    if not text:
        return ""
    if is_namespaced(text):
        return text
    return make_group_id(platform, text)


def normalize_at_target(value: object, platform: str = PLATFORM_QQ) -> str:
    """规范化 @ 目标：``all`` 保持原样，其余按用户 ID 处理。"""
    text = str(value).strip() if value is not None else ""
    if text == ALL_AT_TARGET:
        return ALL_AT_TARGET
    return normalize_user_id(text, platform)


def make_conversation_id(user_id: object, group_id: object | None = None) -> str:
    """生成会话键：群聊 ``group_{group_id}``，私聊 ``private_{user_id}``。

    输入建议为已命名空间化的 ID；未命名空间化的值原样拼入（保持历史行为）。
    """
    if group_id:
        return f"group_{group_id}"
    return f"private_{user_id}"


def same_id(left: object, right: object, platform: str = PLATFORM_QQ) -> bool:
    """比较两个 ID 是否指向同一实体（两侧都先规范化）。"""
    return normalize_user_id(left, platform) == normalize_user_id(right, platform)


def same_group_id(left: object, right: object, platform: str = PLATFORM_QQ) -> bool:
    """比较两个群组 ID 是否相同（两侧都先规范化）。"""
    return normalize_group_id(left, platform) == normalize_group_id(right, platform)


def short_id(value: object, head: int = 6, tail: int = 4) -> str:
    """把（可能很长的）命名空间 ID 裁断为日志用短标识。

    裁断天然去掉大部分原始 ID 字节，可直接用于日志展示，不需要额外的
    脱敏处理。命名空间 ID 会保留 ``platform:kind:`` 前缀，只裁断 raw 部分。

    Args:
        value: 任意 ID（命名空间字符串、原始 openid/QQ 号等）。
        head: raw 部分保留的开头字符数。
        tail: raw 部分保留的结尾字符数。
    """
    text = str(value or "")
    if not text:
        return ""
    try:
        platform, kind, raw = split_id(text)
    except ValueError:
        return text if len(text) <= head + tail + 1 else f"{text[:head]}…{text[-tail:]}"
    if len(raw) <= head + tail + 1:
        return text
    return f"{platform}:{kind}:{raw[:head]}…{raw[-tail:]}"
