# utils/infra/permissions.py
"""
名单判定纯函数（无 nonebot 依赖，可独立导入/测试）。

名单规则此前在三处各自实现（decorators.check_whitelist / pipeline.steps.permission /
handlers.poke），收敛到本模块后保证群白名单与私聊名单模式判定完全一致：
  - is_group_allowed():       群号是否在允许群列表内
  - is_private_chat_allowed(): 私聊是否放行（whitelist / blacklist 两种模式）

本模块不导入 nonebot，handlers/poke.py 等纯函数模块可安全引用。
"""

from __future__ import annotations


def is_group_allowed(group_id: int | None, allowed_group_ids: set[int]) -> bool:
    """群号是否在允许群列表内（group_id 为空时拒绝）。"""
    return group_id is not None and group_id in allowed_group_ids


def is_private_chat_allowed(
    user_id: int, allowed_friend_ids: set[int], mode: str
) -> bool:
    """私聊是否放行。

    - mode == "whitelist": 仅好友列表内的用户可交互
    - mode == "blacklist": 好友列表内的用户被禁止，其他用户可交互
    """
    in_list = user_id in allowed_friend_ids
    if mode == "blacklist":
        return not in_list
    return in_list
