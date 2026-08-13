#!/usr/bin/env python3
# scripts/mask_log.py
"""
智能脱敏脚本：针对 NoneBot 日志格式，精确替换敏感数字（QQ号、群号、消息ID等），
保留前三位和后三位，中间用星号填充，避免误伤其他数字（端口号、文件大小等）。

用法：
    python scripts/mask_log.py <日志文件或通配符模式> ...

示例：
    python scripts/mask_log.py logs/console.log.[0-9]* logs/console.error.log.[0-9]*  # 对轮转后的旧日志脱敏
"""

import glob
import re
import sys


def mask_number(num_str: str) -> str:
    """智能脱敏数字：长度≤6 全部替换为星号，否则保留前3后3中间星号"""
    length = len(num_str)
    if length <= 6:
        return "*" * length
    return num_str[:3] + "*" * (length - 6) + num_str[-3:]

def mask_log_file(file_path: str) -> None:
    """对单个日志文件进行脱敏处理"""
    try:
        with open(file_path, encoding="utf-8") as f:
            content = f.read()
    except Exception as e:
        print(f"读取文件失败 {file_path}: {e}", file=sys.stderr)
        return

    original_content = content

    # 定义需要脱敏的模式：(正则表达式, 替换函数)
    # 每个模式由 (前缀, 数字) 组成，替换时只替换数字部分，保留前缀和后缀
    patterns = [
        # OneBot V11 123456789 |
        (r"(OneBot V11 )(\d{5,11})( \|)", lambda m: m.group(1) + mask_number(m.group(2)) + m.group(3)),
        # Message 123456789 from
        (r"(Message )(\d{5,11})( from)", lambda m: m.group(1) + mask_number(m.group(2)) + m.group(3)),
        # from 123456789@
        (r"(from )(\d{5,11})(@)", lambda m: m.group(1) + mask_number(m.group(2)) + m.group(3)),
        # [群:987654321]
        (r"(\[群:)(\d{5,11})(\])", lambda m: m.group(1) + mask_number(m.group(2)) + m.group(3)),
        # [reply:id=123456789]
        (r"(\[reply:id=)(\d{5,11})(\])", lambda m: m.group(1) + mask_number(m.group(2)) + m.group(3)),
        # [at:qq=123456789]
        (r"(\[at:qq=)(\d{5,11})(\])", lambda m: m.group(1) + mask_number(m.group(2)) + m.group(3)),

        # JSON 格式的字段：匹配 key: value 形式，数字后面可以是 , } 或 ] 或结尾
        # 注意：只捕获前缀和数字，不捕获后缀，避免后缀匹配失败
        (r'(message_id["\']?\s*:\s*)(\d{5,11})', lambda m: m.group(1) + mask_number(m.group(2))),
        (r'(user_id["\']?\s*:\s*)(\d{5,11})', lambda m: m.group(1) + mask_number(m.group(2))),
        (r'(group_id["\']?\s*:\s*)(\d{5,11})', lambda m: m.group(1) + mask_number(m.group(2))),
        (r'(operator_id["\']?\s*:\s*)(\d{5,11})', lambda m: m.group(1) + mask_number(m.group(2))),
        (r'(self_id["\']?\s*:\s*)(\d{5,11})', lambda m: m.group(1) + mask_number(m.group(2))),
        (r'(target_id["\']?\s*:\s*)(\d{5,11})', lambda m: m.group(1) + mask_number(m.group(2))),
        (r'(operator_id["\']?\s*:\s*)(\d{5,11})', lambda m: m.group(1) + mask_number(m.group(2))),
    ]

    # 依次应用每个模式
    for pattern, repl in patterns:
        content = re.sub(pattern, repl, content)

    # 如果内容没有变化，则跳过写入
    if content == original_content:
        return

    try:
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(content)
        print(f"已脱敏: {file_path}")
    except Exception as e:
        print(f"写入文件失败 {file_path}: {e}", file=sys.stderr)

def main():
    """处理命令行传入的所有文件，支持通配符"""
    files = []
    for pattern in sys.argv[1:]:
        for f in glob.glob(pattern):
            if not f.endswith(".gz"):   # 跳过压缩文件
                files.append(f)
    if not files:
        print("没有找到需要处理的文件", file=sys.stderr)
        return
    for file_path in files:
        mask_log_file(file_path)

if __name__ == "__main__":
    main()

#附带logrotate 配置文件示例
"""
# /etc/logrotate.d/jstart
/home/ecs-user/jstart/logs/console.log
/home/ecs-user/jstart/logs/console.error.log {
    su ecs-user ecs-user
    daily
    rotate 7
    compress
    delaycompress
    missingok
    notifempty
    create 644 ecs-user ecs-user
    sharedscripts
    postrotate
        # 调用 Python 脚本对轮转后的旧日志进行脱敏
        /usr/bin/python3 /home/ecs-user/jstart/scripts/mask_log.py /home/ecs-user/jstart/logs/console.log.[0-9]* /home/ecs-user/jstart/logs/console.error.log.[0-9]* 2>/dev/null || true
        # 重启服务以重新打开日志文件
        systemctl restart jstart.service > /dev/null 2>&1 || true
    endscript
}
"""
