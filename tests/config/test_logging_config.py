# tests/config/test_logging_config.py
"""
日志过滤与级别配置测试
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.logging_config import notice_event_log_filter


class TestNoticeEventLogFilter:
    """nonebot notice 事件日志降噪 filter"""

    def test_notice_event_downgraded_to_debug(self):
        record = {
            "name": "nonebot",
            "message": "[notice.group_decrease.kick]: {'time': 1786575461, 'user_id': 123456789}",
        }
        assert notice_event_log_filter(record) == "DEBUG"

    def test_notice_event_with_other_types_downgraded(self):
        record = {
            "name": "nonebot",
            "message": "[notice.group_increase.approve]: {'time': 1786551771}",
        }
        assert notice_event_log_filter(record) == "DEBUG"

    def test_message_event_not_affected(self):
        record = {
            "name": "nonebot",
            "message": "[message.group.normal]: Message 123456789 from 123456789@[群:123456789] '我知道'",
        }
        assert notice_event_log_filter(record) is True

    def test_non_nonebot_logger_not_affected(self):
        record = {"name": "jstart", "message": "[notice.group_decrease.kick]: 不相关的 jstart 日志"}
        assert notice_event_log_filter(record) is True

    def test_empty_record_safe(self):
        assert notice_event_log_filter({}) is True
