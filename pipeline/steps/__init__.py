# pipeline/steps/__init__.py
"""
消息管线步骤函数注册表。

导出 MessageContext 调用的 10 个管线步骤函数，对应架构文档 A.2 节的
步骤 2、4-10 与步骤 12（共 9 个编号步骤；retrieve_memories 为
generate_reply 的子步骤，作为额外导出项）。
步骤 1 (initialize)、步骤 3 (wait_rate_limit) 和步骤 11 (send_reply) 分别在
message_context.py 和 message_sender.py 中。
"""

from .audit import audit_input, audit_output
from .image_processing import build_final_text, extract_images, process_images
from .memory_steps import retrieve_memories, store_memories
from .permission import check_permission
from .reply_generation import generate_reply
from .routing import route

__all__ = [
    "audit_input",
    "audit_output",
    "build_final_text",
    "check_permission",
    "extract_images",
    "generate_reply",
    "process_images",
    "retrieve_memories",
    "route",
    "store_memories",
]
