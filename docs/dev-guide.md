# 二次开发指南

扩展 Jstart 的功能涉及以下能力：添加新服务、新 Agent 工具、新命令、新协议适配器、管理全局缓存。

---

## 一、添加新服务

1. **定义 ConfigView** — 在 `base/config_views/service_configs.py` 或 `system_configs.py` 中定义专用 ConfigView，继承 `ConfigViewBase`（`from_global()` 自动映射，无需手写映射代码）。
2. **定义接口** — 在 `base/interfaces.py` 中定义 Protocol。
3. **实现服务** — 在 `core/services/` 下创建文件，继承 `Configurable` 混入类以获取统一 `_get_cfg()` 方法。
4. **注册服务** — 在 `core/init_modules.py` 的 `init_services()` 中添加注册逻辑。
5. **添加枚举** — 在 `base/service_registry.py` 的 `Services` 类中添加名称常量。

```python
# 1. base/config_views/service_configs.py — 定义 ConfigView
from base.config_view_base import ConfigViewBase

class MyServiceConfig(ConfigViewBase):
    """设置 _FIELD_NAMES，from_global() 自动映射"""
    _FIELD_NAMES = ["api_key", "timeout", "enable_feature"]
```

# 2. base/interfaces.py — 定义接口
from typing import Protocol

class MyServiceInterface(Protocol):
    async def process(self, text: str) -> str: ...

# 3. core/services/my_service.py — 实现
from base.config_views.service_configs import MyServiceConfig
from base.configurable import Configurable

class MyService(Configurable):
    _config_cls = MyServiceConfig

    def __init__(self, cfg: MyServiceConfig = None):
        super().__init__(cfg)  # Configurable 接管 _get_cfg()

    async def process(self, text: str) -> str:
        cfg = self._get_cfg()  # 自动从全局配置读取
        ...
        return result

# 4. core/init_modules.py — 注册服务
from .services.my_service import MyService
from base.service_registry import registry, Services

registry.register(Services.MY_SERVICE, MyService())
```

**单测优势**：通过 `Configurable.__init__(cfg=...)` 注入 Mock 配置，无需依赖全局配置：

```python
def test_my_service():
    cfg = MyServiceConfig(api_key="test-key", timeout=5)
    service = MyService(cfg=cfg)
    result = await service.process("hello")
    assert result == ...
```

### 1.1 Mermaid 图表渲染扩展

`utils/text/mermaid_renderer.py` 提供了 Mermaid 图表渲染能力，流程如下：

1. **回复生成** (`reply_generation.py`): `markdown_to_text()` 保护 ` ```mermaid ` 块不被剥离，然后 `process_mermaid_blocks()` 渲染每个块为 PNG
2. **渲染服务**：默认使用 `mermaid.ink` API（零依赖），可通过 `MERMAID_RENDER_SERVICE` 切换到自建服务
3. **缓存机制**：渲染结果按 SHA256 哈希缓存到 `data/mermaid_cache/`，相同代码不重复请求
4. **消息发送** (`message_sender.py`): `[mermaid:UUID]` 标签在 `send_reply()` 中被自动转换为图片段发送
5. **故障回退**：渲染失败时保留 Mermaid 代码作为纯文本，不阻塞回复流程

### 图片发送协议

发送 Mermaid 渲染后的 PNG 图片时，采用 `file://` URI 方案而非 `base64://` 内嵌：

- **分段发送** (`_OneBotSendStrategy._do_send_segment`): 使用 `Path(seg["content"]).as_uri()` 构造 `file://` URI 传给 `MessageSegment.image(file=...)`
- **合并转发** (`_OneBotSendStrategy._do_send_forward`): 同理使用 `file://` URI 构造转发节点

**选择原因**：部分 OneBot 实现（如 NapCat、go-cqhttp）在合并转发节点中对 `base64://` 图片渲染支持不佳，导致图片静默丢失。`file://` URI 方案让 OneBot 后端直接从磁盘读取文件，绕过了 base64 解码的兼容性问题。

### Docker 部署适配

当 Jstart 在宿主机运行而 OneBot 实现（如 NapCat）在 Docker 容器中运行时，`file://` URI 指向的宿主路径在容器内不可达。解决方案：

1. **挂载缓存目录**：将 Mermaid 缓存目录挂载到容器内相同路径：
   ```yaml
   # docker-compose.yml
   services:
     napcat:
       volumes:
         - /path/to/jstart/data/mermaid_cache:/path/to/jstart/data/mermaid_cache
   ```
2. **容器路径映射**：如果宿主机与容器路径不一致，配置 `container_host_home_map`（NetworkConfig）：
   ```yaml
   container_host_home_map: /data/jstart  # 容器内的家目录路径
   ```
   当宿主机路径以 `$HOME` 开头时，`get_container_path()` (见 `meme_utils.py`) 自动将宿主机路径替换为容器内路径，确保 `file://` URI 在容器中可读。

### Mermaid 渲染故障隔离

Mermaid 渲染的整个流程（API 调用、文件写入、路径映射）均被异常保护覆盖：

- 渲染 API 超时或返回非 2xx → 保留 Mermaid 代码为纯文本
- 缓存文件写入失败 → 降级为纯文本
- 发送时图片文件不存在 → 合并转发降级为分段发送，分段发送跳过该段
- 容器路径映射后文件仍不可达 → 降级为文本占位 `[Mermaid: UUID]`

### URL 编码格式

mermaid.ink 的 `/img/` 端点使用 URL-safe base64 编码 mermaid 定义（无 padding），格式为：

```
https://mermaid.ink/img/{urlsafe_base64_no_pad(mermaid_code)}
```

代码中的 `_build_mermaid_ink_url()` 实现：
1. 将 mermaid 源码以 UTF-8 编码为字节
2. 对字节做 URL-safe base64 编码（`base64.urlsafe_b64encode`，`+` → `-`，`/` → `_`）
3. 移除尾部 `=` padding

如需自建渲染服务，需实现相同的解码逻辑，或自行替换 `mermaid_renderer._render_mermaid()` 函数接入其他渲染引擎（如 Puppeteer）。

---

## 二、添加新 Agent 工具

继承 `BaseTool`，实现必需属性，然后在 `agent.py` 的 `_tool_registry` 中注册。

```python
from core.tools.base import BaseTool

class MyTool(BaseTool):
    name = "my_tool"
    description = "我的工具描述"
    parameters = {
        "type": "object",
        "properties": {
            "arg": {"type": "string", "description": "输入参数"}
        },
        "required": ["arg"]
    }

    async def execute(self, arg: str) -> str:
        return f"结果: {arg}"
```

**注册步骤**：

1. 在 `core/tools/` 下新建文件，继承 `BaseTool`
2. 在 `core/tools/__init__.py` 中导出
3. 在 `core/services/agent.py` 的 `_tool_registry` 中 `register`

**内置工具参考**（当前共 7 个）：

| 工具 | 文件名 | 功能 | 启用 RTK |
|------|--------|------|----------|
| `search_memory` | `search_memory.py` | 长期记忆检索 | ✅ |
| `web_search` | `web_search.py` | 联网搜索（阿里云 IQS） | ✅ |
| `query_oni_wiki` | `oni_wiki.py` | 《缺氧》Wiki 查询（持久缓存 + 懒更新，优先本地数据） | ✅ |
| `oni_rag_search` | `oni_rag.py` | 《缺氧》本地 RAG 知识库搜索（URL 不可靠且时效性欠佳） | ✅ |
| `fetch_url` | `fetch_url.py` | URL 原始 HTML 获取 | ❌（原始 HTML 不适合 RTK） |
| `system_time` | `system_time.py` | 服务器系统时间查询 | ✅ |
| `rtk_filter` | `rtk_filter.py` | RTK 实时冗余裁剪（工具而非注册工具） | — |

**可选特性**：

| 特性 | 如何启用 |
|------|----------|
| RTK 输出过滤 | 覆写 `output_filter()` 方法 |
| 缓存预热 | 设置 `warm_cache_chars_threshold` 阈值 |
| 会话 ID 注入 | 设置 `requires_conversation_id=True` |

---

## 三、添加新命令

在 `commands/` 下新建纯函数文件，无需任何 NoneBot 依赖。然后在 `core/event_bindings.py` 中注册到 dispatcher。

### 3.1 创建 handler 函数

```python
# commands/mycmd.py — 纯函数，零 nonebot 依赖
from __future__ import annotations

from typing import TYPE_CHECKING, Callable, Awaitable

from base.message import OutgoingMessage

if TYPE_CHECKING:
    from base.events import MessageEvent
    from base.bot_protocol import BotProtocol

from utils.infra.decorators import check_admin


async def handle_mycmd(
    event: "MessageEvent",
    adapter: "BotProtocol",
    send_func: Callable[..., Awaitable[None]],
    finish_func: Callable[..., Awaitable[None]],
) -> None:
    """我的自定义命令。"""

    # 权限检查（纯函数，无需装饰器）
    if not await check_admin(int(event.user_id), send_func=send_func):
        return

    # 业务逻辑
    await finish_func("Hello from my command!")
```

**Handler 签名**：所有 handler 统一接收四个参数：

| 参数 | 类型 | 说明 |
|------|------|------|
| `event` | `MessageEvent` | 协议无关的消息事件（`base.events.MessageEvent`）|
| `adapter` | `BotProtocol` | 协议适配器（发送消息、调用 API）|
| `send_func` | `Callable` | 发送消息并继续处理 |
| `finish_func` | `Callable` | 发送消息并终止当前 handler |

### 3.2 注册到 dispatcher

```python
# core/event_bindings.py — 在注册区添加一行
dispatcher.register_command("我的命令", handle_mycmd,
                            aliases={"别名1", "别名2"}, priority=10, block=True)
```

`register_command` 参数：

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `name` | — | 命令名称（不含前缀，如 `"测试"`）|
| `handler` | — | 纯函数 handler |
| `aliases` | `set()` | 命令别名集合 |
| `priority` | `10` | 优先级（越小越优先）|
| `block` | `True` | 是否阻断后续匹配 |

### 3.3 添加消息处理器（非命令）

对于非命令的消息监听（如自动收集、自动回复），使用 `register_message_handler`：

```python
# core/event_bindings.py
dispatcher.register_message_handler(handle_my_collector,
                                     priority=99, block=False)
```

### 3.4 添加通知处理器

```python
# core/event_bindings.py
dispatcher.register_notice_handler(handle_my_notice,
                                    notice_type="poke")
```

### 3.5 可用权限工具

| 工具 | 用途 |
|------|------|
| `check_admin(user_id, send_func=None) → bool` | 检查是否为管理员 |
| `check_whitelist(user_id, group_id, is_group, send_func=None) → bool` | 检查白名单/黑名单（支持 `require_group`、`require_friend` 细粒度控制）|

**私聊名单模式**由 `private_chat_list_mode` 配置项决定：

| 模式 | 行为 |
|------|------|
| `whitelist` | 仅 `allowed_friend_ids` 中用户可用 |
| `blacklist` | 禁止 `allowed_friend_ids` 中用户 |

### 3.6 测试新命令

由于 handler 是纯函数，可以直接 import 测试，无需 mock NoneBot：

```python
# tests/test_mycmd.py
from unittest.mock import AsyncMock
from base.events import MessageEvent
from base.message import IncomingMessage
from commands.mycmd import handle_mycmd

async def test_mycmd():
    event = MessageEvent(
        user_id="123", self_id="456", is_group=True, group_id="789",
        message=IncomingMessage(), raw_text="/我的命令",
    )
    finish_func = AsyncMock()
    await handle_mycmd(event, AsyncMock(), AsyncMock(), finish_func)
    finish_func.assert_called_once_with("Hello from my command!")
```

---

## 四、添加新协议适配器

1. 在 `adapters/` 下新建目录（如 `adapters/telegram/`）
2. 实现消息转换（`message.py`）：平台原生消息 ↔ `base.message.IncomingMessage` / `OutgoingMessage`
3. 实现事件转换（`event.py`）：平台原生事件 → `base.events.MessageEvent`
4. 实现 Bot 适配器（`bot.py`）：继承 `BotProtocol`，实现 `send_message()`、`get_self_info()` 等
5. 在 `bot.py` 入口处将平台事件转为协议抽象后送入 MessageContext

所有业务代码无需修改——MessageContext 对所有协议透明。

---

## 五、管理缓存与热重载

如果新模块包含全局可变状态（字典、TTLCache、deque 等），有两种方式确保热重载后状态被清理：

### 注册清理函数

模块内部管理全局状态时，需向 `utils/infra/cache_registry` 注册清理函数：

```python
from utils.infra.cache_registry import register_cache_cleaner

_my_cache = {}
def _clear(): _my_cache.clear()
register_cache_cleaner(_clear)
```

对于新的服务类，推荐将状态放到独立的 `utils/state/` 子模块中管理。

---

## 六、提示词扩展

系统提示词通过 `config/prompts.py` 的 `PromptRegistry` 管理，采用**静态/动态分离**设计：

- **静态部分**：身份、行为规则等进程级缓存，最大化 Provider 前缀缓存命中
- **动态部分**：记忆、安全等实时渲染，每次调用时重新生成

新增提示词只需在 `PromptRegistry` 中注册新模板：

```python
# config/prompts.py
registry.register("my_feature", "你是一个{role}，请{action}。")
```

在服务中获取：

```python
prompt = PROMPT_REGISTRY.render("my_feature", role="助手", action="回答问题")
```

---

## 七、外部服务集成规范

### 7.1 LLM API（兼容 OpenAI 接口）

| 项目 | 值 |
|------|-----|
| 基础 URL | `{llm_api_base}`（默认 `https://api.deepseek.com/v1`） |
| 认证 | `Authorization: Bearer {llm_api_key}` |
| 超时 | `llm_timeout`（默认 60s） |

**对话请求结构**：
```
messages = [
  {"role": "system", "content": "角色设定..."},
  {"role": "assistant", "name": "historical_context", "content": "【历史背景参考】\n记忆内容"},
  {"role": "assistant", "name": "persona_context", "content": "【长期记忆人格参考】\n用户事实"},
  {"role": "user", "name": "用户昵称", "content": "用户消息"}
]
tools = [{"type": "function", "function": {"name": "...", "description": "...", "parameters": {...}}}]
```

当 `enable_vision=True` 时，user 消息的 `content` 变为数组：`[{"type": "text", "text": "..."}, {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,..."}}]`

**工具调用响应格式**：
```json
{"role": "tool", "tool_call_id": "call_abc123", "content": "工具结果"}
```

**错误码映射**：
- 401 → API Key 无效
- 429 → `RateLimitExceeded`
- 5xx → 重试（最多 3 次，指数退避）

### 7.2 百度云 OCR

| 项目 | 值 |
|------|-----|
| 端点 | `https://aip.baidubce.com/rest/2.0/ocr/v1/general_basic` |
| 认证 | OAuth 2.0 Client Credentials |
| 请求格式 | `application/x-www-form-urlencoded` |
| 超时 | 5s |

Token 获取：`GET https://aip.baidubce.com/oauth/2.0/token?grant_type=client_credentials&client_id={api_key}&client_secret={secret_key}`

OCR 请求：`POST {endpoint}?access_token={token}`，body: `image={base64}`

**错误码分类**：
- TOKEN（110/111/100）：刷新后重试
- RATE_LIMIT（4/17/18/19）：等待后重试
- PERMISSION（6）：检查控制台
- INVALID_IMAGE（216200-216202/SDK100）：跳过

### 7.3 百度云内容审核

| 项目 | 值 |
|------|-----|
| 端点 | `https://aip.baidubce.com/rest/2.0/solution/v1/text_censor/v2/user_defined` |
| 认证 | 与 OCR 共享 `BaiduTokenManager` |

响应中 `conclusionType`: 1=合规, 2=不合规, 3=疑似。

### 7.4 DashScope Rerank

| 项目 | 值 |
|------|-----|
| 端点 | `https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank` |
| 认证 | `Authorization: Bearer {rerank_api_key}` |
| 超时 | 10s |

请求体示例：
```json
{"model": "gte-rerank-v2", "input": {"query": "...", "documents": [...]}, "parameters": {"top_n": 5}}
```

### 7.5 阿里云 IQS（联网搜索）

| 项目 | 值 |
|------|-----|
| 端点 | `https://cloud-iqs.aliyuncs.com/search/unified` |
| 认证 | `Authorization: Bearer {aliyun_iqs_api_key}` |
| 超时 | `web_search_request_timeout`（默认 10s） |

---

## 八、核心 API 速查

### 8.1 协议抽象层

**BotProtocol** (`base/bot_protocol.py`) 是所有平台适配器必须实现的接口：
- `async send_message(target, message: OutgoingMessage) → bool`
- `async get_self_info() → BotSelfInfo`

**消息模型** (`base/message.py`)：
- `IncomingMessage`: `segments`, `get_plaintext()`, `get_images()`, `get_at_targets()`
- `OutgoingMessage`: `segments`, 工厂方法 `text()`, `image()`, `at()`, `face()`, `mface()`

**事件模型** (`base/events.py`)：
- `MessageEvent`: `message_id`, `user_id`, `group_id`, `is_group`, `message`

### 8.2 核心编排器 MessageContext

`pipeline/message_context.py` 的 12 步管线（完整状态机见 [architecture.md 附 A](architecture.md#附-a启动生命周期与状态机)）：

| 方法 | 说明 |
|------|------|
| `initialize()` | 获取 Bot 昵称，解析引用/转发 |
| `check_permission()` | 黑白名单/@/关键词检查 |
| `check_rate_limit()` | 用户级限流 |
| `extract_images()` | 下载图片 |
| `process_images()` | OCR + 图像描述 |
| `build_final_text()` | 组装 LLM 文本 |
| `audit_input()` | 输入审核 |
| `route()` | 自适应路由 |
| `generate_reply(use_agent, complexity)` | LLM 回复生成 |
| `audit_output(reply)` | 输出审核 |
| `store_memories(reply)` | 存储记忆 |
| `send_reply(reply, send_func)` | 发送回复 |
| `commit_agent_history()` | 提交 Agent 历史 |

### 8.3 记忆后端 FileMemoryBackend

`memory/file_backend.py` 公共方法：

| 方法 | 说明 |
|------|------|
| `add(conv, role, content, metadata)` | 写入 JSONL + FTS5 |
| `search(conv, query, top_k)` | FTS5 搜索 + 排序 |
| `search_adaptive(conv, query, complexity)` | 按复杂度选择 top_k |
| `get_personality_text(user_id)` | 获取人格文本 |
| `list_memories(conv, page, page_size)` | 分页查询 |
| `delete_memory(id)` / `update_memory(id, content)` | 管理接口 |

### 8.4 Agent 服务

`core/services/agent.py` 的 `AgentService`：

| 方法 | 说明 |
|------|------|
| `get_tools()` | 获取启用工具列表（从 ToolConfig 读取） |
| `execute_tool(name, args, conv_id)` | 执行工具（30s 超时 + RTK 过滤） |
| `run(initial_messages, conv_id)` | Agent 主循环 |

内置工具（7 个）：`search_memory`, `web_search`, `query_oni_wiki`, `oni_rag_search`, `fetch_url`, `system_time`, `rtk_filter`（非注册工具）。

### 8.5 LLM 服务

`core/services/llm.py` 的 `OpenAIService`：

| 方法 | 说明 |
|------|------|
| `call(messages, model?, temperature?)` | 简单对话 |
| `call_with_tools(messages, tools)` | 工具调用 |
| `close()` | 关闭连接池 |

### 8.6 错误层次结构

```
JstartError
├── ServiceError
│   └── ServiceNotFoundError    — 服务未注册
├── RateLimitError
│   └── RateLimitExceeded       — 全局限流
├── CircuitBreakerError
│   └── CircuitBreakerOpenError — 熔断器打开
├── NonRetryableError
│   ├── BaiduAuditFailureError   — 审核拒绝
│   ├── BaiduImageInvalidError   — 图片无效
│   ├── BaiduPermissionError     — 权限错误
│   └── BaiduParamError          — 参数错误
└── ConfigError                   — 配置校验失败
```
