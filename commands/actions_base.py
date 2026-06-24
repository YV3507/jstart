# commands/actions_base.py
"""
动作命令业务逻辑层（协议无关）

提取自 commands/actions.py 的核心解析逻辑，便于单元测试。
不含任何 OneBot 或 NoneBot 特定依赖，可在纯 Python 环境中运行。

提供的函数：
  - parse_poke_targets() — 解析 /戳 命令的目标用户列表
  - _strip_command_prefix() — 去除命令前缀
  - _extract_number_targets() — 提取参数中的数字 QQ
  - _has_invalid_token() — 参数校验
"""

from typing import List, Tuple, Set


def parse_poke_targets(
    plain_text: str,
    at_targets: List[int],
    self_id: int,
    sender_id: int,
    command_starts: Tuple[str, ...],
) -> Tuple[List[int], str]:
    """
    解析 /戳 命令的目标 QQ 列表。

    Args:
        plain_text: 去除命令前缀后的纯文本
        at_targets: 从消息中解析出的 @ 目标列表
        self_id: 机器人自身的 QQ
        sender_id: 发送者的 QQ
        command_starts: 命令前缀集合

    Returns:
        (合并去重后的目标列表, 操作结果消息)
        结果消息为空字符串表示无需额外说明，为空字符串但列表为空时需要结束处理
    """
    param_text = _strip_command_prefix(plain_text, "戳", command_starts)

    number_targets = _extract_number_targets(param_text)

    if _has_invalid_token(param_text) and not at_targets and not number_targets:
        return [], "QQ号必须为数字，或直接 @ 要戳的人"

    all_targets = at_targets + number_targets
    target_ids = list(dict.fromkeys(all_targets))

    has_self = self_id in target_ids
    target_ids = [uid for uid in target_ids if uid != self_id]

    msg_parts = []
    if has_self:
        msg_parts.append("不能戳自己哦")

    if not target_ids and not has_self and not at_targets and not number_targets:
        target_ids.append(sender_id)

    return target_ids, " ".join(msg_parts)


def _strip_command_prefix(text: str, command_name: str, prefixes: Tuple[str, ...]) -> str:
    """去除命令前缀，提取参数文本。

    处理逻辑：
      1. 遍历所有命令前缀（如 /、#），找到匹配的前缀后移除
      2. 再移除命令名（如 "戳"），返回剩余参数文本
      3. 如果没有匹配的前缀但以命令名开头，直接移除命令名

    Args:
        text: 原始消息文本
        command_name: 命令名（如 "戳"）
        prefixes: 命令前缀集合（如 ("/", "#")）

    Returns:
        去除前缀和命令名后的参数文本，无参数时返回空字符串
    """
    for prefix in prefixes:
        if text.startswith(prefix):
            after = text[len(prefix):].lstrip()
            if after.startswith(command_name):
                return after[len(command_name):].lstrip()
            return after
    if text.startswith(command_name):
        return text[len(command_name):].lstrip()
    return text


def _extract_number_targets(param_text: str) -> List[int]:
    """从参数文本中提取数字 QQ。

    遍历空格分隔的 token，尝试将每个 token 转为 int。
    非数字 token 静默跳过（由 _has_invalid_token 承担校验职责）。

    注意：此函数不会校验 token 是否为有效 QQ 号（如 10000 等短号），
    仅做类型转换。有效性校验在调用方（parse_poke_targets）统一处理。
    """
    if not param_text:
        return []
    targets = []
    for token in param_text.split():
        try:
            targets.append(int(token))
        except ValueError:
            continue
    return targets


def _has_invalid_token(param_text: str) -> bool:
    """检查参数中是否有非数字 token"""
    if not param_text:
        return False
    for token in param_text.split():
        try:
            int(token)
        except ValueError:
            return True
    return False
