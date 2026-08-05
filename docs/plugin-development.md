# 插件开发指南

> **相关代码**：[`core/plugins/`](../core/plugins/)、[`core/services/agent_hook_mixin.py`](../core/services/agent_hook_mixin.py)

插件系统允许你在不修改 Agent 核心代码的情况下，在 Agent 运行循环的关键阶段注入自定义逻辑。

---

## 一、快速开始

### 1.1 创建你的第一个插件

每个插件是一个**独立目录**。在 `data/plugins/` 下创建插件目录（如果目录不存在，手动创建）：

```
data/plugins/
└── hello/                    # ← 插件目录（目录名即插件标识）
    └── __init__.py           # 插件代码入口
```

```python
# data/plugins/hello/__init__.py
from core.plugins import AgentPlugin


class HelloPlugin(AgentPlugin):
    name = "hello"
    description = "一个简单的示例插件"

    async def on_before_llm(self, messages, ctx):
        # 在每次 LLM 调用前插入一条系统提示
        messages.insert(1, {
            "role": "system",
            "content": "请用热情的语气回复。",
        })
```

### 1.2 启用插件

插件系统默认开启。配置文件（`.env` 或 `settings.json`）中的默认值：

```ini
ENABLE_PLUGIN_SYSTEM=True
PLUGIN_EXTERNAL_DIR=data/plugins
PLUGIN_ENABLE_LIST=[]    # 空=全部启用
PLUGIN_DISABLE_LIST=[]   # 空=不禁用任何插件
PLUGIN_HOOK_TIMEOUT=5.0
```

重启 Agent 后，`hello` 插件自动生效。

### 1.3 禁用 / 卸载插件

**临时禁用**（保留目录，不删除文件）：在配置中添加：

```ini
PLUGIN_DISABLE_LIST=["hello"]
```

**完全卸载**：直接删除 `data/plugins/hello/` 整个目录。

---

## 二、插件基类参考

所有插件必须继承 `AgentPlugin`。基类定义了 5 个可选的钩子方法：

| 钩子 | 触发时机 | 用途 |
|------|----------|------|
| `on_after_compaction` | 上下文压缩完成后 | 修正消息结构、重新注入上下文 |
| `on_before_llm` | LLM 调用前（最常用） | 插入系统提示、注入记忆、过滤内容 |
| `on_before_tool` | 工具执行前 | 修改工具参数、记录日志 |
| `on_after_tool` | 工具执行后 | 脱敏/润色工具结果 |
| `on_before_output` | 最终回复输出前 | 追加来源引用、格式调整 |

### 2.1 插件元数据

```python
class MyPlugin(AgentPlugin):
    name = "my_plugin"        # 插件名称（用于日志和配置引用）
    version = "1.0.0"         # 版本号
    description = "..."       # 功能描述
```

如果 `name` 为空，插件注册表会自动从类名推断（例如 `MyPlugin` → `my`）。

### 2.2 钩子详解

#### `on_after_compaction(messages, ctx)`

- **参数**：`messages` — 压缩后的消息列表（可原地修改）
- **`ctx` 字段**：`conversation_id`、`iteration`、`plugin_data`
- **典型用法**：如果压缩移除了重要上下文，在此钩子中重新注入

#### `on_before_llm(messages, ctx)`

- **参数**：`messages` — 即将发送给 LLM 的消息列表（可原地修改）
- **典型用法**：
  ```python
  async def on_before_llm(self, messages, ctx):
      # 插入系统提示
      messages.insert(1, {"role": "system", "content": "请简短回答。"})
      # 修改最后一条用户消息
      if messages and messages[-1].get("role") == "user":
          messages[-1]["content"] += "\n（请用中文回答）"
  ```

#### `on_before_tool(tool_name, arguments, ctx)`

- **参数**：`tool_name` — 工具名称；`arguments` — 工具参数字典（可原地修改）
- **典型用法**：
  ```python
  async def on_before_tool(self, tool_name, arguments, ctx):
      if tool_name == "web_search":
          arguments["max_results"] = 5  # 限制搜索结果数
  ```

#### `on_after_tool(tool_name, result, ctx)`

- **参数**：`tool_name` — 工具名称；`result` — 工具返回的原始结果字符串
- **返回**：`Optional[str]` — 返回 `None` 使用原始结果；返回字符串替换结果
- **典型用法**：
  ```python
  async def on_after_tool(self, tool_name, result, ctx):
      if tool_name == "fetch_url":
          # 脱敏处理：移除 URL 中的敏感信息
          return result.replace("token=", "token=***")
      return None  # 其他工具不做处理
  ```

#### `on_before_output(messages, ctx)`

- **参数**：`messages` — 完整的消息列表（可原地修改）
- **`ctx` 额外字段**：`final_answer` — 纯文本的最终回复
- **典型用法**：
  ```python
  async def on_before_output(self, messages, ctx):
      # 追加来源说明
      last = messages[-1]
      if last.get("role") == "assistant" and last.get("content"):
          last["content"] += "\n\n*以上信息由 AI 生成，仅供参考*"
  ```

---

## 三、消息保护机制

插件通过 `on_before_llm` 注入的消息可能被上下文压缩机制回收。
如果注入的消息必须保留（不会被压缩移除），添加 `_plugin_meta` 标记：

```python
async def on_before_llm(self, messages, ctx):
    messages.append({
        "role": "system",
        "content": "重要上下文：...",
        "_plugin_meta": True,  # ← 保护标记
    })
```

带 `_plugin_meta` 标记的消息具有以下保护：

- 不会被 `_sanitize_messages` 清理
- 不会被 `_execute_compaction` 压缩
- 不会被 `_recycle_tool_pairs_if_needed` 回收

此标记应在 `on_before_output` 阶段前使用，用于注入必须保留的上下文或指令。
不建议在 `on_before_output` 中使用 `_plugin_meta`，因为此时已不再需要保护。

---

## 四、插件间共享状态

`ctx["plugin_data"]` 是一个在所有钩子和迭代间共享的可变字典：

```python
class StatsPlugin(AgentPlugin):
    name = "stats"
    description = "统计工具调用次数"

    async def on_before_tool(self, tool_name, arguments, ctx):
        data = ctx["plugin_data"]
        data.setdefault("tool_count", 0)
        data["tool_count"] += 1
        data.setdefault("tools", {})
        data["tools"][tool_name] = data["tools"].get(tool_name, 0) + 1

    async def on_before_output(self, messages, ctx):
        count = ctx["plugin_data"].get("tool_count", 0)
        if count > 0:
            messages[-1]["content"] += f"\n\n[本轮调用了 {count} 次工具]"
```

`plugin_data` 在每个 `_run_loop` 的每次迭代中复用，跨迭代共享。

---

## 五、配置与热重载

插件系统配置项定义在 [`config/fields/agent.py`](../config/fields/agent.py)（`ENABLE_PLUGIN_SYSTEM`、`PLUGIN_EXTERNAL_DIR`、`PLUGIN_ENABLE_LIST` 等）中，
通过 `PluginConfig` ConfigView（[`base/config_views/system_configs.py`](../base/config_views/system_configs.py)）暴露，也可经 `AgentServiceConfig` 读取。

```python
# 获取插件配置
cfg = AgentServiceConfig.from_global()
if cfg.enable_plugin_system:
    external_dir = cfg.plugin_external_dir
```

配置热重载会自动生效（参见 [`base/configurable.py`](../base/configurable.py#L59)）。
注意：**插件注册表在首次触发钩子时惰性初始化（类属性共享）**，
如果要让新增的插件文件生效，需要重启 Agent。

---

## 六、最佳实践

### ✅ 推荐的模式

1. **单一职责**：一个插件只做一件事。比如"脱敏插件"只处理敏感信息，"记忆注入插件"只管理上下文。
2. **轻量快速**：钩子应尽快返回。长时间操作放在 `on_before_tool` / `on_after_tool` 中，`on_before_llm` 应保持轻量。
3. **异常安全**：无需主动 try/except，钩子框架已经包裹了超时和异常。
4. **使用 `_plugin_meta` 保护关键消息**：重要系统提示使用 `"_plugin_meta": True` 防止被压缩。

### ❌ 避免的做法

1. **修改 `plugin_data` 的引用**：不要 `ctx["plugin_data"] = new_dict`，这会断开与新迭代的共享。应原地修改。
2. **长时间阻塞**：所有钩子都有 5 秒超时，超时会被静默跳过。
3. **依赖插件执行顺序**：插件按注册顺序执行，不要依赖特定顺序。
4. **修改 `ctx` 自身**：`ctx` 是每次构建的新字典，在 `on_before_output` 中修改 `ctx` 不会影响其他阶段。

### 目录结构

```
data/plugins/
├── hello/                      # 包格式插件（推荐）
│   ├── __init__.py             # 插件入口，导出 AgentPlugin 子类
│   └── utils.py                # 插件内部辅助模块
├── stats/                      # 另一个包格式插件
│   ├── __init__.py
│   ├── config.py
│   └── ...
└── simple.py                   # 单文件插件（兼容，仅限极简插件）
```

**包格式（推荐）**：每个插件一个独立目录，内部可含任意数量的 `.py` 文件。
目录名成为 Python 包名，`__init__.py` 中导出 `AgentPlugin` 子类。

**单文件格式（兼容）**：对于只有几行代码的极简插件，允许直接放 `.py` 文件。
注意：如果同名目录和 `.py` 文件并存，目录优先。

---

## 七、完整示例

一个更完整的插件包，演示多个钩子的使用和多文件组织：

```
data/plugins/
└── multi_hook_example/
    ├── __init__.py      # 插件入口
    └── utils.py         # 辅助函数
```

```python
# data/plugins/multi_hook_example/__init__.py
from core.plugins import AgentPlugin


class MultiHookExamplePlugin(AgentPlugin):
    name = "multi_hook_example"
    version = "1.0.0"
    description = "演示多个钩子的使用"

    async def on_after_compaction(self, messages, ctx):
        """压缩后确保关键上下文还在"""
        has_personality = any(
            m.get("content", "").find("你是一个友好的助手") != -1
            for m in messages
        )
        if not has_personality:
            messages.insert(1, {
                "role": "system",
                "content": "你是一个友好的助手。",
                "_plugin_meta": True,
            })

    async def on_before_llm(self, messages, ctx):
        """注入当前时间上下文"""
        from datetime import datetime
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        messages.insert(1, {
            "role": "system",
            "content": f"当前时间：{now}",
            "_plugin_meta": True,
        })

    async def on_before_tool(self, tool_name, arguments, ctx):
        """限制搜索范围"""
        if tool_name == "web_search":
            arguments["max_results"] = min(
                arguments.get("max_results", 5), 3
            )

    async def on_after_tool(self, tool_name, result, ctx):
        """脱敏处理"""
        return result.replace(
            "api_key=", "api_key=***"
        ) if "api_key=" in result else None

    async def on_before_output(self, messages, ctx):
        """添加统计信息"""
        data = ctx["plugin_data"]
        count = data.get("tool_count", 0)
        if count > 0:
            last = messages[-1]
            content = last.get("content", "")
            last["content"] = content + f"\n\n[本次对话调用了 {count} 次工具]"
```

---

## 八、架构说明

### 模块依赖关系

```
core/plugins/base.py          # 插件基类（零依赖）
       ↓
core/plugins/registry.py      # 插件注册表（依赖 base.py）
       ↓
core/services/agent_hook_mixin.py  # 钩子触发层（依赖 registry.py）
       ↓
core/services/agent.py        # Agent 主循环（继承 mixin）
```

- `core/plugins/` 是纯粹的插件框架，不依赖 Agent 或任何业务服务
- `AgentHookMixin` 是唯一的桥梁层，负责安全地连接插件和 Agent
- 插件文件只需要导入 `core.plugins.AgentPlugin`，耦合最小

### 数据流

```
_run_loop 迭代
  │
  ├─ 水位检测 + 压缩
  ├─ _sanitize_messages（保留 _plugin_meta 消息）
  ├─ ▶ _trigger_after_compaction（插件可修正消息）
  ├─ token 估算
  ├─ ▶ _trigger_before_llm（插件可注入消息）
  ├─ LLM 调用
  │   └─ 如有工具调用：
  │       ├─ ▶ _trigger_before_tool（插件可修改参数）
  │       ├─ execute_tool
  │       ├─ ▶ _trigger_after_tool（插件可修改结果）
  │       └─ 工具结果卸载
  └─ 如无工具调用：
      ├─ ▶ _trigger_before_output（插件可整改回复）
      └─ 返回 final_answer
```
