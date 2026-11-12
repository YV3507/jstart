# core/plugins/__init__.py
"""
Agent 插件系统 — 轻量级运行时钩子框架。

设计原则：
  - 零依赖核心：插件框架不依赖 AgentService 或任何业务服务
  - 一个插件一个目录：复制目录=添加插件，删除目录=卸载插件
  - 唯一位置：插件放在 `core/plugins/builtin/<plugin_name>/`（仓库内代码）
  - 异常隔离：单个插件崩溃不会影响 Agent 主流程

为什么必须放在仓库内（而不是 data/ 下）：
  插件与主进程**同权**（importlib 直接加载，仅 5s 超时 + 异常吞掉，无沙箱），
  而 `data/*` 被 `.gitignore` 忽略（仅 `data/oni_rag/` 例外）——放在那里的代码
  不受版本控制、无法 review，却拥有与主进程相同的权限。需要"用户可热插拔、
  且不可信或重型"的代码请使用 Skills（`data/skills/`，子进程沙箱）。
  历史配置项 `PLUGIN_EXTERNAL_DIR`（data/plugins）与目录发现代码已移除。

使用方式：
    1. 创建 `core/plugins/builtin/my_plugin/__init__.py`
    2. 继承 AgentPlugin 并实现需要的钩子方法
    3. 重启后自动生效（可用 PLUGIN_ENABLE_LIST / PLUGIN_DISABLE_LIST 控制）

钩子执行顺序（在 _run_loop 中的位置）：
    on_after_compaction  →  每轮迭代开头（压缩/回收处理之后）
    on_before_llm        →  LLM 调用前（可修改消息序列）
    on_before_tool       →  工具执行前（可修改参数）
    on_after_tool        →  工具执行后（可修改结果）
    on_before_output     →  最终输出前（可整改回复）
"""

from core.plugins.base import AgentPlugin
from core.plugins.registry import PluginRegistry

__all__ = ["AgentPlugin", "PluginRegistry"]
