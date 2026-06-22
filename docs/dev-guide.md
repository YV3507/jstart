# 二次开发指南

> **相关 ADR**：[ADR-0009: 协议前置架构](adr/0009-protocol-first-architecture.md)、[ADR-0010: 应用生命周期管理](adr/0010-application-lifecycle.md)、[ADR-0012: Agent 并发安全提交协议](adr/0012-agent-concurrency-safety.md)、[ADR-0014: RTK 实时冗余裁剪](adr/0014-rtk-filter.md)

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

### 关联配置（添加新服务时必填）

新服务所需的配置项应在 `config/fields/` 下对应文件中定义（如 LLM 相关放 `llm.py`，消息相关放 `message.py`）。请确认：

- [ ] 在 `config/fields/*.py` 中添加了新的配置常量及其注释（类型、默认值、作用描述）
- [ ] 在 `base/config_views/` 中添加了对应的 ConfigView（`_FIELD_NAMES` 引用新字段）
- [ ] 如果新配置项影响 WebUI 展示，检查 `webui-frontend/src/pages/Settings/fieldConfig.ts` 是否需要添加对应渲染配置
- [ ] 如果新配置项是敏感字段（API Key 等），在 ConfigView 中标记 `write_only=True`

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
| `fetch_url` | `fetch_url.py` | URL 网页内容获取与结构化文本提取（curl_cffi TLS 指纹模拟 → httpx 降级 → BeautifulSoup 提取 → 编码检测） | ❌（提取内容不适合 RTK） |
| `system_time` | `system_time.py` | 服务器系统时间查询 | ✅ |
| `rtk_filter` | `rtk_filter.py` | RTK 实时冗余裁剪（工具而非注册工具） | — |

**可选特性**：

| 特性 | 如何启用 |
|------|----------|
| RTK 输出过滤 | 覆写 `output_filter()` 方法 |
| 缓存预热 | 设置 `warm_cache_chars_threshold` 阈值 |
| 会话 ID 注入 | 设置 `requires_conversation_id=True` |

### 关联配置（添加新工具时必填）

如果新工具依赖外部 API 或服务，需要关联配置项：

- [ ] 在 `config/fields/llm.py`（或对应文件）中添加工具相关的配置常量（如 API Key、端点地址、超时等）
- [ ] 在 `base/config_views/service_configs.py` 的 `AgentConfig` 中添加 `_FIELD_NAMES` 引用（如果工具需要全局配置）
- [ ] 如果工具有启用/关闭开关，确保 `core/services/agent.py` 的 `_tool_registry` 中 `register` 时检查对应配置项
- [ ] 内置工具参考表中的 RTK 启用状态，新工具如需 RTK 裁剪，设置 `enable_rtk = True`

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

**私聊名单模式**（`private_chat_list_mode`）的行为详见[命令参考 - 权限机制](commands.md#三权限机制)。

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

### 关联配置（添加新命令时必填）

如果新命令需要权限控制或配置项支持，请确认：

- [ ] 如果命令涉及群聊范围控制，确认 `ALLOWED_GROUP_IDS` / `ALLOWED_FRIEND_IDS` 配置是否需更新
- [ ] 如果命令有独立开关或参数，在 `config/fields/core.py`（或对应文件）中添加配置常量
- [ ] 如果命令使用外部 API（如查询天气、翻译等），在 `config/fields/llm.py` 中添加 API Key 和端点配置
- [ ] 在 `commands.md` 中添加新命令的说明和用法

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

## 七、Agent 上下文压缩与缓存管理

Agent 服务通过 `core/services/agent_compaction.py`（`AgentCompactionMixin`）管理长对话上下文。分层水位检测（green/yellow/red）、消息序列稳定化、缓存预热与追踪的完整实现见 `core/services/agent_compaction.py` 和 `utils/state/cache_usage.py`、`utils/state/compaction.py` 源码。

---

## 八、外部服务集成规范

### 8.1 LLM API（兼容 OpenAI 接口）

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

### 8.2 百度云 OCR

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

### 8.3 百度云内容审核

| 项目 | 值 |
|------|-----|
| 端点 | `https://aip.baidubce.com/rest/2.0/solution/v1/text_censor/v2/user_defined` |
| 认证 | 与 OCR 共享 `BaiduTokenManager` |

响应中 `conclusionType`: 1=合规, 2=不合规, 3=疑似。

### 8.4 DashScope Rerank

| 项目 | 值 |
|------|-----|
| 端点 | `https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank` |
| 认证 | `Authorization: Bearer {rerank_api_key}` |
| 超时 | 10s |

请求体示例：
```json
{"model": "gte-rerank-v2", "input": {"query": "...", "documents": [...]}, "parameters": {"top_n": 5}}
```

### 8.5 阿里云 IQS（联网搜索）

| 项目 | 值 |
|------|-----|
| 端点 | `https://cloud-iqs.aliyuncs.com/search/unified` |
| 认证 | `Authorization: Bearer {aliyun_iqs_api_key}` |
| 超时 | `web_search_request_timeout`（默认 10s） |

---

## 九、核心 API 速查

> 方法签名是代码的 SSOT。以下仅列出关键 API 路径供快速检索，详细参数和返回值请直接阅读源码。

| 服务 | 文件 | 关键方法 |
|------|------|---------|
| 协议抽象 | `base/bot_protocol.py` | `send_message()`, `get_self_info()` |
| 消息模型 | `base/message.py` | `IncomingMessage`, `OutgoingMessage` 及其工厂方法 |
| 事件模型 | `base/events.py` | `MessageEvent` |
| 管线编排 | `pipeline/message_context.py` | 12 步处理管线：`initialize` → `check_permission` → ... → `send_reply` |
| 记忆后端 | `memory/file_backend.py` | `add()`, `search()`, `search_adaptive()`, `get_personality_text()` |
| Agent 服务 | `core/services/agent.py` | `get_tools()`, `execute_tool()`, `run()` |
| LLM 服务 | `core/services/llm.py` | `call()`, `call_with_tools()` |

---

## 十、实用脚本工具（scripts/）

详见 `scripts/` 目录下各脚本的头部注释。关键脚本：`mask_log.py`（日志脱敏）、`check_doc_coverage.py`（代码-文档同步检查）、`migrate_chromadb_to_file.py` / `migrate_file_to_chromadb.py`（记忆后端迁移）。
