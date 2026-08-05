# TODO

## 一、重构与技术债清理（已完成 2026-08-01）

> P0 基线提交（c81730b）+ P1 四项修复 + P2 ①~⑦ 重构 + 小项 1.5~1.10 清理
> 已全部完成，收敛详情见 git 提交历史。以下保持现状、不纳入重构：
> - `core/plugins/`（~500 行）不从 core 剥离——与 `agent_hook_mixin` 桥接层紧密耦合
> - `core/tools/` 不从 core 剥离——`agent.py` 硬编码注册全部工具，工具即 Agent 编排面的一部分
> - `agent` 三件套（agent.py + agent_compaction.py + agent_hook_mixin.py，~1,700 行）不顶层剥离——属于同一业务单元的职责拆分，可原地子包化 `core/services/agent/`

## 二、Numen Proxy — Minecraft AI 代理入口

为 Minecraft Numen Mod 提供 OpenAI 兼容的 LLM 代理端点，Jstart 作为中间层完成**认证 → 限流 → 记忆注入 → 上游透传**。

### 架构总览

```
Numen (MC Agent Loop)
  │
  │ POST /chat/completions
  │ Authorization: Bearer <proxy_api_key>  ← Numen 玩家在客户端配置
  │ Body: { messages, tools, stream, ... }
  ▼
┌──────────────────────────────────────────────────────┐
│ Numen Proxy 端点                                      │
│                                                      │
│ ① Auth — API Key 校验                                 │
│    └─ 匹配 NUMEN_PROXY_API_KEYS                       │
│                                                      │
│ ② Rate Limit — 三层限流                               │
│    ├─ TokenBucket (Layer 1, 突发控制)                  │
│    ├─ check_global_rate_limit (Layer 2, 上游)          │
│    └─ DailyTokenBudget (Layer 3, 成本控制)             │
│                                                      │
│ ③ 记忆注入（可选）— 见 6.3 节（仅非流式 + 流开始前）     │
│    └─ 从消息提取 query → 搜索记忆 → 去重注入             │
│                                                      │
│ ④ 判断 stream 模式                                    │
│    ├─ stream=false → 缓冲转发（标准请求/响应）           │
│    └─ stream=true  → SSE 逐 chunk 透传（默认路径）      │
│                                                      │
│ ⑤ 透传转发到上游 LLM                                  │
│    └─ httpx.AsyncClient / AsyncOpenAI                 │
│                                                      │
│ ⑥ 返回响应                                           │
│    ├─ 非流式 → JSONResponse                           │
│    └─ 流式   → StreamingResponse (text/event-stream)  │
└──────────────────────────────────────────────────────┘

> **关键信息**：Numen 的 LLM 客户端（`NumenLlmClient`）默认使用 SSE 流式（`stream: true`），
> 且**不发送 `X-Session-Id` 自定义头**。Session 隔离通过 API Key 映射实现。
> 路径：Numen 组装 URL 为 `{base_url}/chat/completions`，玩家将 `base_url` 设为
> `http://<jstart>:<port>/api/numen-proxy/v1` 即可指向代理。
```

### 6.1 配置字段

**文件**: `config/fields/numen_proxy.py`（新增）

| 字段 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| `NUMEN_PROXY_ENABLED` | bool | False | 总开关 |
| `NUMEN_PROXY_API_KEYS` | list[str] | [] | 允许访问的 API Key 列表（每个 Key 可映射不同上游） |
| `NUMEN_PROXY_UPSTREAM_BASE` | str | `https://api.deepseek.com/beta` | 默认上游 LLM 地址（Numen 实际 DeepSeek base） |
| `NUMEN_PROXY_UPSTREAM_API_KEY` | str | `sk-xxx` | 默认上游密钥 |
| `NUMEN_PROXY_UPSTREAM_MODEL` | str | `""` | 覆盖模型名，留空用请求自带 |
| `NUMEN_PROXY_INJECT_MEMORY` | bool | False | 是否注入长期记忆 |
| `NUMEN_PROXY_INJECT_PREFIX` | str | `""` | 注入到 messages 头部的固定提示 |
| `NUMEN_PROXY_RATE` | float | 3.0 | TokenBucket 恢复速率（令牌/秒） |
| `NUMEN_PROXY_BURST` | int | 15 | TokenBucket 桶容量 |
| `NUMEN_PROXY_CONCURRENCY` | int | 5 | 最大并发数 |
| `NUMEN_PROXY_DAILY_BUDGET` | int | 10_000_000 | 每日 Token 预算上限（0=不限制） |
| `NUMEN_PROXY_MEMORY_SESSION_TTL` | int | 600 | 记忆去重 session 超时（秒） |
| `NUMEN_PROXY_MEMORY_MAX_INJECT` | int | 5 | 每次请求最多注入的记忆条数 |
| `NUMEN_PROXY_STREAM_TIMEOUT` | int | 120 | 流式请求最大持续时间（秒） |
| `NUMEN_PROXY_MAX_STREAMING_TOKENS` | int | 4096 | 单次流式请求最大生成 token 数 |
| `NUMEN_PROXY_UPSTREAM_PROVIDER_MAP` | dict | `{}` | API Key 到 provider 的映射，格式见说明 |

### 6.2 TokenBucket 限流器

**文件**: `utils/throttle/token_bucket.py`（新增）

与现有 `check_global_rate_limit`（滑动窗口）的关系：

| 特性 | TokenBucket（新增） | check_global_rate_limit（现有） |
|------|-------------------|-------------------------------|
| 作用 | 突发容忍（Numen 专用） | 上游总流量保护（所有路径） |
| 算法 | 令牌桶 | 滑动窗口 |
| 适用范围 | Numen Proxy 路径 | 所有上游 LLM 调用 |
| 超限行为 | 429 + Retry-After: 1s | 429 / RateLimitExceeded |
| 是否需要改动 | 新增 | 提高限额 `30/30s → 60/30s` |

**流经顺序**（Numen Proxy）：
```
TokenBucket.acquire() → check_global_rate_limit() → 上游 LLM
    突发门                上游保护
```

### 6.3 记忆注入与去重（核心设计）

#### 问题

Numen 的 Agent Loop 在一个玩家指令周期内会发起 **5~15 次 LLM 调用**（串行）。每次调用都通过 Proxy 转发。如果每次都注入记忆，会出现：

1. **同一段记忆反复注入**：第一轮注入了"小雨喜欢红色"，第二轮 Agent 还在处理同个指令，又注入同样的记忆
2. **记忆膨胀**：多轮下来 messages 中塞满重复记忆，浪费 token
3. **上下文混乱**：记忆片段堆积在 system prompt 区，影响 LLM 理解

#### 解决方案：Session 级 Hash 去重

```
每个 Numen API Key 对应一个 Session
Session 内有 seen_hashes: Dict[content_hash, timestamp]

每一轮注入流程:
  1. 从 messages 中提取 query
     → 取第一条 role=user 的消息 content（而非最后一条，因为 Agent Loop 会
       将原始 query 拆解后混入大量 tool/assistant 消息）
  2. 调用 MemoryService.search_adaptive(query, effort="low")
     → 返回 List[str]，每段记忆是纯文本
  3. 对每段记忆做 content_hash = sha256(content[:200])[:16]
  4. 过滤: content_hash 不在 seen_hashes 中 → 新记忆 → 保留
           content_hash 在 seen_hashes 中且未过期 → 跳过（去重）
           content_hash 在 seen_hashes 中但已过期 → 视为新记忆
  5. 新记忆格式化为 system 消息注入到 messages 头部
  6. 新记忆的 hash 写入 seen_hashes，更新 timestamp
  7. 定期清理 expired hashes（超过 MEMORY_SESSION_TTL 的）

> **流式限制**：当请求 `stream=true`（Numen 默认行为）时，记忆注入必须在
> SendingResponse 开始之前完成。注入发生在步骤 ③（见架构图），早于
> 步骤 ④ 的流式转发判断。流开始后不能再修改 messages。

#### 去重粒度

| 维度 | 策略 | 原因 |
|------|------|------|
| 同 session 同轮 | 精确 hash 去重 | 同一轮中不会注入相同文本 |
| 同 session 跨轮 | hash + TTL 600s | Agent Loop 在 ~30s 内完成，跨轮不应重复 |
| 不同 session | 不做跨 session 去重 | 不同玩家/不同实例的记忆独立 |
| 不同 query | hash 去重（不依赖 query） | 同一段记忆被不同 query 召回时也不重复 |

#### 注入位置

```python
# 注入后的 messages 结构
[
    {"role": "system", "content": "<Numen 自带的 system prompt>"},
    # ↓ 注入位置（紧随原有 system prompt）
    {"role": "system", "content": "[记忆上下文]\n- 玩家小雨昨天在下界采集了 12 块石英\n- 玩家小雨喜欢红色"},
    # ↓ 原有对话
    {"role": "user", "content": "去挖一组石英回来"},
    {"role": "assistant", "content": "让我看看工具可用情况..."},
    {"role": "assistant", "tool_calls": [...]},
    {"role": "tool", "content": "执行结果..."},
]
```

#### Session ID 来源

> **重要**：Numen 的 LLM 客户端**不发送** `X-Session-Id` 自定义头。
> Session 隔离映射方式：

| 来源 | 获取方式 | 适用场景 |
|------|----------|----------|
| API Key | `Authorization` header | 主要方案。每个 Numen 玩家配置不同的 API Key 到 Proxy，自动隔离 |
| 客户端 IP | `request.client.host` | 兜底（多个玩家共享同一 API Key 时的退化方案）|

#### 接口定义

```python
# webui/api/numen_proxy.py

class MemoryInjector:
    """记忆注入器，管理 session 级去重。"""
    
    _sessions: Dict[str, "_SessionState"] = {}  # session_id → state
    _lock = asyncio.Lock()
    
    class _SessionState:
        seen_hashes: Dict[str, float]  # hash → timestamp
        last_access: float
    
    async def inject(
        self,
        session_id: str,
        messages: List[Dict],
        query: str,
        top_k: int = 5,
    ) -> List[Dict]:
        """
        将相关记忆注入到 messages 中（去重后）。
        
        Args:
            session_id: 会话标识（API Key hash / 客户端 IP）
            messages: 原始消息列表（会被修改）
            query: 搜索查询（从用户消息提取）
            top_k: 最大检索条数
            
        Returns:
            修改后的 messages（原地修改 + 返回）
        """
        # 1. 清理过期 session
        # 2. 检索记忆
        # 3. Hash 去重
        # 4. 格式化 + 注入
        # 5. 记录新 hash
```

#### 完整流程示例

```
Numen (玩家"小雨"): "去挖一组石英回来"

Round 1  （LLM 调用 #1）
  messages 结构: [user("去挖一组石英回来")]
  query = 取第一条 role=user → "去挖一组石英回来"
  search → ["小雨喜欢红色", "小雨昨天在下界采集了12块石英", "小雨的基地坐标是..." ]
  dedup → 以上 3 条都是新记忆 → 全部注入
  seen_hashes = {hash("小雨喜欢红色"): t0, hash("小雨昨天在下界..."): t0, hash("小雨的基地坐标"): t0}
  → LLM 回复: use MoveTo tool → 小雨移动

Round 2  （LLM 调用 #2，携 Tool 结果）
  messages 结构: ...
                 [user("去挖一组石英回来"), assistant(tool_calls), tool(result)]
  query = 取第一条 role=user → "去挖一组石英回来"（与 Round 1 相同，但没关系）
  search → ["小雨昨天在下界采集了12块石英", "下界传送门在坐标...", "石英矿常见于下界地狱岩层"]
  dedup → "小雨昨天在下界采集了12块石英" 已存在 → 跳过
           "下界传送门在坐标..." 新 → 注入
           "石英矿常见于下界..." 新 → 注入
  seen_hashes 更新 → +2
  → LLM 回复: arrived at nether portal

Round 3  （LLM 调用 #3，携 Tool 结果）
  messages 结构: ...
                 [user("去挖一组石英回来"), ..., tool(执行结果)]
  query = 取第一条 role=user → "去挖一组石英回来"
  search → ["石英矿常见于下界地狱岩层"]
  dedup → 已存在 → 跳过
  → 本轮零记忆注入
  → LLM 回复: found quartz vein, mining now

结果:
  - 第 1 轮: 3 条记忆注入（全量）
  - 第 2 轮: 2 条新记忆注入（去重 1 条）
  - 第 3 轮: 0 条新记忆（全部去重）
  - 总计注入 5 条，而非 3×3=9 条
```

### 6.4 限流全路径

```
                              ┌─────────────────────────┐
                              │  Numen Proxy            │
                              │  /api/numen-proxy/v1     │
                              │  /chat/completions       │
                              └────────────┬────────────┘
                                           │
                              ┌────────────▼────────────┐
                              │ ① Auth: API Key 校验     │
                              │    → 匹配 NUMEN_PROXY_   │
                              │      API_KEYS            │
                              │    → 根据 Key 选择上游    │
                              │      provider 映射        │
                              └────────────┬────────────┘
                                           │
                              ┌────────────▼────────────┐
                              │ ② TokenBucket           │  ← 新增
                              │  rate=3/s, burst=15     │
                              │  超限 → 429             │
                              └────────────┬────────────┘
                                           │
                              ┌────────────▼────────────┐
                              │ ③ Semaphore             │  ← 新增
                              │  max_concurrent=5       │
                              │  超限 → 503             │
                              └────────────┬────────────┘
                                           │
                              ┌────────────▼────────────┐
                              │ ④ Memory Inject         │  ← 新增（可选）
                              │  search + dedup + inject │
                              │  仅在流开始前执行         │
                              └────────────┬────────────┘
                                           │
                              ┌────────────▼────────────┐
                              │ ⑤ check_global_rate_    │  ← 现有，限额提升
                              │    limit (60/30s)        │
                              │  超限 → RateLimitExceeded│
                              └────────────┬────────────┘
                                           │
                              ┌────────────▼────────────┐
                              │ ⑥ Budget Track          │  ← 新增
                              │  DailyTokenBudget        │
                              │  超限 → 429 + 告警       │
                              └────────────┬────────────┘
                                           │
                              ┌────────────▼────────────┐
                              │ ⑦ Stream 模式判断       │  ← 新增
                              │  ┌────stream=false────┐  │
                              │  │ 缓冲转发:          │  │
                              │  │ AsyncOpenAI.create │  │
                              │  └────────┬───────────┘  │
                              │  ┌────stream=true─────┐  │
                              │  │ SSE 逐 chunk 透传:  │  │
                              │  │ httpx 流式读取 →    │  │
                              │  │ StreamingResponse  │  │
                              │  └────────┬───────────┘  │
                              └────────────┬────────────┘
                                           │
                              ┌────────────▼────────────┐
                              │ ⑧ 返回响应              │
                              │  流式 → SSE stream       │
                              │  非流式 → JSON           │
                              └─────────────────────────┘
```

### 6.5 文件清单

| 文件 | 类型 | 职责 |
|------|------|------|
| `config/fields/numen_proxy.py` | 新增 | 代理配置字段（含 SSE / provider 映射） |
| `utils/throttle/token_bucket.py` | 新增 | TokenBucket 限流器 |
| `utils/numen_proxy/sse_handler.py` | 新增 | SSE 流式透传：逐 chunk 转发 + 超时控制 |
| `utils/numen_proxy/provider_map.py` | 新增 | API Key → 上游 provider 映射解析 |
| `webui/api/numen_proxy.py` | 新增 | 代理端点 + 记忆注入器（核心入口） |
| `webui/server.py` | 修改 | 挂载 numen 路由（`/api/numen-proxy/v1`） |
| `base/config_views/service_configs.py` | 修改 | 注册 `NumenProxyConfig` |
| `core/config_view.py` | 修改 | 导出 `NumenProxyConfig` |
| `config/fields/ratelimit.py` | 修改 | `GLOBAL_RATELIMIT_REQUESTS = 60` |

### 6.6 实施步骤

| 步骤 | 内容 | 预估 |
|------|------|------|
| 6.1 | `config/fields/numen_proxy.py` — 配置字段（含 SSE / provider 映射字段） | 0.5h |
| 6.2 | `NumenProxyConfig` + config_view 注册 | 0.5h |
| 6.3 | `utils/throttle/token_bucket.py` — TokenBucket | 1h |
| 6.4 | `utils/numen_proxy/provider_map.py` — API Key → 上游映射解析 | 0.5h |
| 6.5 | `utils/numen_proxy/sse_handler.py` — SSE 流式透传（逐 chunk 转发 + 超时 + budget 扣减） | 2h |
| 6.6 | `webui/api/numen_proxy.py` — 代理端点（含 auth + 限流 + 转发 + 流式/非流式分支） | 2.5h |
| 6.7 | `webui/api/numen_proxy.py` — MemoryInjector（检索 + 去重 + 注入，适配流式限制） | 2h |
| 6.8 | `webui/server.py` — 路由挂载（`/api/numen-proxy/v1`） | 0.5h |
| 6.9 | `config/fields/ratelimit.py` — 限额调整 | 0.5h |
| 6.10 | 测试：mock Numen 请求（含流式/非流式），验证限流/记忆/去重/转发全链路 | 2h |
| | **合计** | **~10h** |

### 6.7 不纳入（保持简单）

| 特性 | 排除原因 |
|------|----------|
| 记忆写入（`MemoryService.add`） | Numen 侧已有自己的记忆/日志机制，Jstart 不应写 Numen 的上下文 |
| 跨 session 记忆共享 | 不同 MC 玩家的记忆不应互相干扰 |
| AI 增强检索 | 记忆注入设计为轻量检索（`effort=low`），不做迭代/AI 分析 |
| 上下文裁剪 | Numen 的 agent loop 上下文由 Numen 自行管理，Jstart 不做裁剪 |
| SSE 事件改写/过滤 | 流式透传保持原样，不在 chunk 级别做内容修改或过滤 |
| 多 provider 动态路由（一期） | API Key → provider 映射为静态配置；动态根据 `model` 字段路由留作二期 |

---

## 三、技术债待办（2026-08-05）

### 3.1 WECHAT_DEGRADE_MODE 门控实现

**现状**：`config/fields/wechat.py` 定义了 `WECHAT_DEGRADE_MODE`（`normal` / `text_only`）两种模式，
但发送链路（`adapters/wechat/bot.py` → `onebot_message_to_text()` + `degrade_reply()`）**恒定执行降级**，
该配置当前仅用于 WebUI 状态展示，两种取值不改变发送行为（文档已按此如实描述，见 quick-start.md §11.4）。

**待办**：在发送链路按 `wechat_degrade_mode` 分支门控：

| 模式 | 预期行为 |
|------|----------|
| `normal` | 保留 `[表情:标签]` 标记，非文本段替换为文字描述 |
| `text_only` | 所有 CQ 码替换为 `[图片]`、`[语音]`、`[表情]` 等文字标记 |

**涉及文件**：`adapters/wechat/bot.py`、`adapters/wechat/degrade.py`、`config/fields/wechat.py`
（完成后同步回写 quick-start.md §11.4 与 wechat.py docstring）。

### 3.2 ruff 基线 lint 错误治理

**现状**：HEAD 基线 `ruff check .` 存在约 1099 个错误（多为 E501 长中文 docstring、ANN 缺失类型标注等），
CI 的 `Lint with ruff` 步骤实际处于失败状态。

**待办（二选一或结合）**：
- **修复**：按模块渐进清理（`config/fields/` → `pipeline/` → `core/` → `utils/` → `adapters/`），
  优先处理非 E501 的实质问题（未使用变量、未定义名称等）。
- **忽略**：在 `pyproject.toml` 的 `[tool.ruff.lint]` 中配置 `ignore` / `per-file-ignores`，
  对中文长 docstring 类 E501 与存量类型标注缺口统一豁免，使 CI 恢复绿色，再渐进清零。

---

## 四、APK 移动端应用（webui-mobile，2026-08-05）

> **定位**：`webui-mobile/` 是 Jstart 的移动端管理前端，最终形态为 **Android APK**（非网站）。
> 当前以 React Web 形式开发，经 Capacitor 壳打包为 APK 分发。桌面端 `webui-frontend/` 保持不变。
> 详细文档见 `docs/webui-mobile.md`。

### 4.1 已完成

| 阶段 | 内容 | 状态 |
|------|------|------|
| Phase 1 App 化三件套 | ① `request.ts` 服务器地址运行时配置（localStorage，`saveServerUrl`）；② 登录页服务器地址输入；③ `WEBUI_CORS_ORIGINS` 默认放行 `https://localhost` / `capacitor://localhost`；④ AndroidManifest `usesCleartextTraffic="true"` | ✅ |
| Phase 3 Capacitor 壳工程 | `cap init`（`com.jstart.mobile` / Jstart / webDir=dist）+ `cap add android`；debug APK 产出（4.27 MB）；后端 webui+config 94 测试全绿 | ✅ |

**环境备注（本机）**：Node 22.23.2（nvm，Capacitor CLI 要求 ≥22）；Gradle wrapper 已改腾讯云镜像
（[gradle-wrapper.properties](../webui-mobile/android/gradle/wrapper/gradle-wrapper.properties)，
国内 `services.gradle.org` SSL 证书校验失败）；Android SDK 位于 `D:\Android\Sdk`。

### 4.2 关键决策

- **技术路线**：Capacitor（零重写，现有 React 代码原样打包）。
- **OTA 方案已废弃**：壳内远程加载服务器托管的前端资源会导致 Jstart 运行机器 OOM（低配服务器静态资源负担）→
  改为 **纯离线 APK**：前端资源构建期内联，运行时仅 API JSON 往返。
- **分发对象**：其他 Jstart 使用者，用户自主配置服务器地址（app 内输入），需 release 签名与版本管理。
- **与本体同步**：`/api/config/` 后端数据驱动已保证配置项同步；前端双端（frontend/mobile）的
  fieldConfig/services/types 需收敛为单一代码源（见 4.3 Phase 2）。

### 4.3 剩余工作

| 阶段 | 内容 | 优先级 |
|------|------|--------|
| Phase 4 分发就绪 | ① release keystore 签名（生成 keystore + `signingConfigs` + CI/脚本）；② APK 版本号与 Jstart 版本（`pyproject.toml` `0.1.0`）同步（脚本写入 `versionCode/versionName`）；③ 轻量版本检查接口（app 内检测新版本，一个 JSON 接口，不构成 OOM 风险）；④ 分发渠道（GitHub Releases / 直链，服务器零参与） | P0 |
| Phase 2 共享层收敛 | 抽 `webui-shared`（services API 层 / types / fieldConfig 渲染逻辑 / request 拦截器）为单一代码源，双端引用；消除双端 40 个同路径文件（5364 LOC）分叉 | P1 |
| Phase 5 打磨 | ① 应用图标 / 启动屏定制（当前 Capacitor 默认）；② back 键行为（`@capacitor/app`）；③ 扫码配置（桌面端出二维码 → app 扫码填地址，`qrcode.react` 已在依赖）；④ 首启引导复用 ConnectionTest 面板做连通性校验 | P2 |

**涉及文件**：`webui-mobile/`（React + Vite + antd-mobile + Capacitor）、`config/fields/webui.py`、
`webui/server.py`（版本检查接口）、`docs/webui-mobile.md`、`webui-mobile/README.md`。
