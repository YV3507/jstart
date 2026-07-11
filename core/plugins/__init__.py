# core/plugins/__init__.py
"""
Agent 插件系统 — 轻量级运行时钩子框架。

设计原则：
  - 零依赖核心：插件框架不依赖 AgentService 或任何业务服务
  - 一个插件一个目录：复制目录=添加插件，删除目录=卸载插件
  - 目录发现：插件通过放在 data/plugins/（可配置）自动被发现
  - 异常隔离：单个插件崩溃不会影响 Agent 主流程

使用方式（推荐 — 包格式）：
    1. 在 data/plugins/ 下创建目录 my_plugin/
    2. 创建 my_plugin/__init__.py，继承 AgentPlugin 并实现钩子方法
    3. 重启后插件自动生效

兼容格式（单文件）：
    极简插件可直接以 .py 文件放入 data/plugins/，
    但包格式优先（同名目录和文件并存时，目录胜出）。

钩子执行顺序（在 _run_loop 中的位置）：
    on_after_compaction  →  压缩完成后
    on_before_llm        →  LLM 调用前（可修改消息序列）
    on_before_tool       →  工具执行前（可修改参数）
    on_after_tool        →  工具执行后（可修改结果）
    on_before_output     →  最终输出前（可整改回复）
"""

from core.plugins.base import AgentPlugin
from core.plugins.registry import PluginRegistry

__all__ = ["AgentPlugin", "PluginRegistry"]
