# pipeline/steps/__init__.py
"""
消息管线步骤函数注册表。

导出 MessageContext 调用的 9 个管线步骤函数，对应架构文档 A.2 节的步骤 2-11。
步骤 1 (initialize) 和 12 (send_reply) 分别在 message_context.py 和 message_sender.py 中。
"""

from .permission import check_permission
from .image_processing import extract_images, process_images, build_final_text
from .audit import audit_input, audit_output
from .routing import route
from .memory_steps import retrieve_memories, store_memories
from .reply_generation import generate_reply

__all__ = [
    "check_permission",
    "extract_images",
    "process_images",
    "build_final_text",
    "audit_input",
    "audit_output",
    "route",
    "retrieve_memories",
    "store_memories",
    "generate_reply",
]
