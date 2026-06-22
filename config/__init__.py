# config/__init__.py
"""
Jstart 全局默认配置文件
所有运行参数均在此定义，可通过同级 `.env` 文件或 WebUI 进行覆盖。

配置分组一览：
 1. 服务基础配置           — config/fields/core.py
 2. 容器路径映射           — config/fields/core.py
 3. 管理员与白名单         — config/fields/core.py
 4. 关键词触发             — config/fields/core.py
 5. OneBot 适配器          — config/fields/core.py
 6. LLM 连接与模型         — config/fields/llm.py
 7. 消息处理               — config/fields/message.py
 8. 短期上下文             — config/fields/message.py
 9. OCR 配置               — config/fields/llm.py
10. 内容审核与 PII         — config/fields/message.py
11. 智能路由与注入检测     — config/fields/llm.py
12. 长期记忆与 RAG         — config/fields/memory.py
13. 上下文安全扫描         — config/fields/message.py
14. 互动与表情             — config/fields/message.py
15. 限流策略               — config/fields/message.py
16. Agent 与工具           — config/fields/llm.py
17. 图像描述与并发         — config/fields/llm.py
18. 其他                   — config/fields/core.py
19. WebUI 配置             — config/fields/webui.py
20. 微信桥接               — config/fields/core.py
"""

from config.fields.core import *
from config.fields.llm import *
from config.fields.memory import *
from config.fields.message import *
from config.fields.webui import *
