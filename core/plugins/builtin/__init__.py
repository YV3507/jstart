# core/plugins/builtin/__init__.py
"""
内置插件包 —— **插件唯一放置位置**。

规则（2026-09 架构决定）：
  - 插件是**仓库内代码**，必须放在本包下：`core/plugins/builtin/<plugin_name>/`。
    这样它随版本发布与回滚、可 code review、被 CI/测试/pyright/ruff 覆盖。
  - 插件与主进程**同权**（`agent_hook_mixin` 直接 importlib 加载，仅 5s 超时 +
    异常吞掉，无沙箱），因此**不接受**放在 `data/` 下的代码：`data/*` 在
    `.gitignore` 中被忽略（仅 `data/oni_rag/` 例外），那里的代码不受版本控制、
    无法 review，却拥有与主进程相同的权限。
  - 需要"用户可随时投放/修改、且不可信或重型"的代码，请使用 Skills：
    `data/skills/`（独立 worker 进程 + AST 白名单 + 资源上限，见 `skills/`）。

为什么不再有"外部插件目录"：
  历史上插件从 `data/plugins/`（可配置 `PLUGIN_EXTERNAL_DIR`）发现，该路径未进版本库、
  与沙箱化的 Skills 形成安全等级倒挂；且配置为空串时 `Path("")` 会退化为扫描当前工作
  目录。现已收敛为单轨：本包是唯一位置，`PLUGIN_EXTERNAL_DIR` 与目录发现代码一并删除。

新增插件：
  1. 建目录 `core/plugins/builtin/<name>/`，写 `__init__.py` 继承 `AgentPlugin`；
  2. 可选在 `PLUGIN_ENABLE_LIST` / `PLUGIN_DISABLE_LIST` 中控制启用；
  3. `python scripts/test_plugin.py core/plugins/builtin/<name>/` 可离线验证钩子行为。

本包可以保持为空（无插件 = 框架空转，不影响主流程）；发现逻辑见
`core/plugins/registry.py::PluginRegistry.discover_builtin`。
"""

__all__: list[str] = []
