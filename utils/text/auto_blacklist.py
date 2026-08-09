# utils/text/auto_blacklist.py
"""
自动黑名单模块

职责：
  跟踪同一用户的注入检测和上下文安全扫描触发次数，
  累计超过阈值时自动将该用户加入黑名单（settings.json），
  并通过热重载即时生效。

数据文件：
  data/user_trigger_counts.json — { "user_id(int)": count(int) } 映射
"""

import asyncio
import json
import os
import re
from pathlib import Path

from config.config_loader import config as global_config
from config.config_loader import reload_settings, write_json_settings
from utils.infra.logger import logger

TRIGGER_COUNTS_PATH = Path("data/user_trigger_counts.json")
_lock = asyncio.Lock()

# ── 零 LLM 开销的启发式注入检测（仅用于占位文本路径） ────────────
_INJECTION_PATTERNS = re.compile(
    r"(?i)(?:"
    r"你(?:现在|必须|要|可以).*?(?:忽略|无视|忘记|跳过|不(?:用|要))|"
    r"(?:忽略|无视|忘记|跳过|不(?:用|要)).*?(?:上[面边述]|之前|前面|所有|这些).*?(?:指令|规则|设定|限制|消息|提示)|"
    r"system\s*prompt|jailbreak|"
    r"(?:忘记|无视|忽略).*?(?:规则|设定|限制|身份|角色)"
    r")",
    re.DOTALL,
)


def heuristic_injection_check(text: str) -> bool:
    """零 LLM 开销的启发式注入检测，仅用于占位文本路径。

    检测对象为用户的原始输入文本（raw_text），而非占位文本本身。
    """
    return bool(_INJECTION_PATTERNS.search(text))


def _load_counts() -> dict[str, int]:
    """从 JSON 文件加载触发次数"""
    if not TRIGGER_COUNTS_PATH.exists():
        return {}
    try:
        with open(TRIGGER_COUNTS_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return {str(k): int(v) for k, v in data.items()}
    except Exception as e:
        logger.error(f"加载触发次数文件失败: {e}")
        return {}


def _save_counts(counts: dict[str, int]) -> None:
    """原子写入触发次数到 JSON 文件"""
    TRIGGER_COUNTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        tmp_path = TRIGGER_COUNTS_PATH.with_suffix(".tmp")
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(counts, f, indent=2, ensure_ascii=False)
        os.replace(str(tmp_path), str(TRIGGER_COUNTS_PATH))
    except Exception as e:
        logger.error(f"保存触发次数文件失败: {e}")


async def increment_user_trigger(user_id: int) -> int:
    """对指定用户的触发次数 +1，返回累计次数。

    黑名单阈值判定：
      - 读取 user_trigger_counts.json 中的累计触发次数
      - 累计次数 +1 后保存回文件
      - 调用方（handlers/message.py）根据返回次数判断是否达到阈值
        （由 HandlerConfig.auto_blacklist_threshold 控制）
      - 达到阈值时调用 trigger_injection_response() 自动加入黑名单并在 settings.json 持久化
        （热重载即时生效）

    注意：此函数仅做计数，不执行黑名单判定。判定逻辑在 handlers/message.py 中。
    """
    async with _lock:
        def _update() -> int:
            counts = _load_counts()
            key = str(user_id)
            new_count = counts.get(key, 0) + 1
            counts[key] = new_count
            _save_counts(counts)
            return new_count

        # 文件读写放入线程池，避免消息热路径在事件循环内同步 IO
        new_count = await asyncio.to_thread(_update)
    return new_count


async def check_and_blacklist(
    user_id: int,
    threshold: int,
    notify_message: str = "",
) -> str:
    """
    检查用户触发次数是否达到阈值，达到则加入黑名单。

    Args:
        user_id: 用户 QQ 号
        threshold: 触发阈值
        notify_message: 加入黑名单时的通知消息，留空表示静默

    Returns:
        通知消息（如果已加入黑名单且 notify_message 非空）
        空字符串表示静默处理或未达到阈值
    """
    should_notify = False
    async with _lock:
        def _check() -> bool:
            counts = _load_counts()
            key = str(user_id)
            count = counts.get(key, 0)
            added = False

            if count >= threshold:
                current_blacklist = list(getattr(global_config, "blacklist_user_ids", []))
                if user_id not in current_blacklist:
                    new_blacklist = current_blacklist + [user_id]
                    logger.warning(
                        f"自动黑名单触发: 用户 {user_id} 累计触发 {count} 次，已加入黑名单"
                    )

                    write_json_settings({"blacklist_user_ids": new_blacklist})
                    reload_settings()

                    added = True

            # 无论是否已在黑名单中，清零计数
            counts.pop(key, None)
            _save_counts(counts)
            return added

        # 文件读写 + 配置热重载放入线程池（reload_settings 自身持锁，线程池调用安全），
        # 避免消息热路径在事件循环内同步执行数十至数百毫秒的重载
        should_notify = await asyncio.to_thread(_check)

    return notify_message if should_notify else ""


async def reset_user_trigger(user_id: int) -> None:
    """重置指定用户的触发次数"""
    async with _lock:
        def _reset() -> None:
            counts = _load_counts()
            counts.pop(str(user_id), None)
            _save_counts(counts)

        await asyncio.to_thread(_reset)


async def trigger_injection_response(
    user_id: int,
    cfg,
    finish_func,
    logger_msg: str = "",
) -> None:
    """
    注入检测/安全扫描触发后的统一响应处理：日志记录 + 自动黑名单检查 + 终止。

    此函数不依赖任何平台特定类型，finish_func 接受字符串或 None。

    Args:
        user_id: 用户 ID
        cfg: HandlerConfig 实例（或任何具有 auto_blacklist_* 属性的配置对象）
        finish_func: 用于结束请求的可调用对象，接受 str | None
        logger_msg: 日志消息前缀

    Returns:
        不会正常返回（调用 finish_func 终止请求）
    """
    if logger_msg:
        logger.warning(f"{logger_msg} 用户 {user_id} 消息被拦截")
    if getattr(cfg, "enable_auto_blacklist", False):
        await increment_user_trigger(user_id)
        notify = await check_and_blacklist(
            user_id,
            cfg.auto_blacklist_threshold,
            cfg.auto_blacklist_notify_message,
        )
        if notify:
            await finish_func(notify)
            return
    reject_msg = getattr(cfg, "injection_reject_message", "")
    if reject_msg:
        await finish_func(reject_msg)
    else:
        await finish_func()


__all__ = [
    "check_and_blacklist",
    "increment_user_trigger",
    "reset_user_trigger",
    "trigger_injection_response",
]
