# core/services/kick_storm.py
"""
群踢人风暴检测（事件驱动观测）

背景：群成员被批量踢出时，QQNT 内核可能触发资源失控（CPU 100%、磁盘 IO
暴增、内存持续攀升），而 OneBot 侧收到的 kick 通知只是冰山一角
（非管理员仅收到部分通知）。系统资源监控的告警滞后于 kick 事件本身。

本模块在事件绑定层统计群踢人速率：同一群短时间内踢出人数超过阈值时
立即告警，为运维提供"踢人风暴已开始"的提前感知——早于资源监控的
系统级告警，且能精确到具体群。

设计：
  - 纯函数 + 模块级状态，不依赖 nonebot，可独立测试
  - 滑动窗口计数（默认 60s），超阈值触发告警
  - 同群告警带冷却期（默认 10 分钟），避免风暴持续期间刷屏
"""

import time

from utils.infra.logger import logger

# 统计窗口（秒）：窗口内踢出人数达到阈值即判定为风暴
KICK_STORM_WINDOW: float = 60.0
# 窗口内踢出人数阈值
KICK_STORM_THRESHOLD: int = 10
# 同一群重复告警的最小间隔（秒）
KICK_STORM_COOLDOWN: float = 600.0

# 模块级状态：group_id -> 窗口内事件时间戳列表（升序）
_kick_event_times: dict[int, list[float]] = {}
# group_id -> 上次告警时间戳（None 表示从未告警）
_kick_alerted_at: dict[int, float | None] = {}


def record_kick(group_id: int) -> None:
    """记录一次群踢人事件，达到风暴阈值时告警（带冷却去重）。

    Args:
        group_id: 发生踢人的群号
    """
    now = time.time()
    times = _kick_event_times.setdefault(group_id, [])
    times.append(now)

    # 裁剪窗口外的旧记录，防止列表随风暴持续无限增长
    cutoff = now - KICK_STORM_WINDOW
    while times and times[0] < cutoff:
        times.pop(0)

    if len(times) < KICK_STORM_THRESHOLD:
        return

    last_alert = _kick_alerted_at.get(group_id)
    # 首次告警不受冷却限制（last_alert 为 None）；仅对已告警过的群做冷却去重
    if last_alert is not None and now - last_alert < KICK_STORM_COOLDOWN:
        return

    logger.warning(
        f"检测到群踢人风暴: 群 {group_id} 最近 {KICK_STORM_WINDOW:.0f}s 内踢出 "
        f"{len(times)} 人（阈值 {KICK_STORM_THRESHOLD}），"
        f"请关注 QQNT 资源占用（可能触发上游内存/CPU 异常）"
    )
    _kick_alerted_at[group_id] = now


def reset() -> None:
    """清空统计与告警状态（测试用）。"""
    _kick_event_times.clear()
    _kick_alerted_at.clear()
