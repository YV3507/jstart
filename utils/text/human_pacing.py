# utils/text/human_pacing.py
"""拟人化回复延迟：只让「回复动作」慢下来，检索/思考/工具执行不延迟。

计算规则（详见 docs/TODO.md 一节）::

    delay = clamp(min_delay, len(text) / chars_per_sec, max_delay) * jitter(0.85~1.15)

设计要点：
  - 纯函数，便于测试；随机源可注入，单元测试可把 jitter 置 0。
  - 延迟发生在 ``send_reply`` 工具内部（``await asyncio.sleep``），
    Agent 循环被工具调用自然阻塞，不会引入额外并发。
  - 本模块不负责 sleep，调用方负责等待与可中断性。
"""

from __future__ import annotations

import random

DEFAULT_CHARS_PER_SEC = 10.0
DEFAULT_MIN_DELAY = 0.6
DEFAULT_MAX_DELAY = 6.0
DEFAULT_JITTER = 0.15


def compute_delay(
    text: str,
    *,
    chars_per_sec: float = DEFAULT_CHARS_PER_SEC,
    min_delay: float = DEFAULT_MIN_DELAY,
    max_delay: float = DEFAULT_MAX_DELAY,
    jitter: float = DEFAULT_JITTER,
    rng: random.Random | None = None,
) -> float:
    """计算一条回复的拟人延迟（秒）。

    Args:
        text: 即将发送的回复文本。
        chars_per_sec: 拟人打字速度（字符/秒），<=0 时退化为 min_delay。
        min_delay: 最小延迟（秒）。
        max_delay: 最大延迟（秒）。
        jitter: 抖动比例（0.15 表示 ±15%），<=0 表示不抖动。
        rng: 可选随机源，便于测试注入。

    Returns:
        非负延迟秒数，保留 3 位小数。
    """
    chars = len((text or "").strip())
    base = (
        float(min_delay)
        if chars_per_sec <= 0
        else chars / float(chars_per_sec)
    )

    lo = max(0.0, float(min_delay))
    hi = max(lo, float(max_delay))
    delay = min(hi, max(lo, base))

    if jitter > 0:
        source = rng or random
        delay *= 1.0 + source.uniform(-float(jitter), float(jitter))

    return max(0.0, round(delay, 3))
