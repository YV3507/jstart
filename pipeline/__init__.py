# pipeline/__init__.py
"""
消息处理管线包。

对外导出 MessageAggregator（消息聚集）与 MessageContext（消息处理上下文）；
管线公共编排入口见 pipeline/runner.py，各步骤实现见 pipeline/steps/。
"""

from .message_aggregator import MessageAggregator
from .message_context import MessageContext
from .security import is_context_safe

__all__ = [
    "MessageAggregator",
    "MessageContext",
    "is_context_safe",
]
