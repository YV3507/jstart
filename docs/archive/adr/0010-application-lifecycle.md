# ADR-0010: 应用生命周期管理

- **Date**: 2026-06-22
- **Last reviewed**: 2026-07-14
- **Status**: Accepted（cache cleaner 登记部分已由 ADR-0019 取代）
- **Deciders**: Jstart Team

> **修订（2026-09-15，[ADR-0019](0019-context-paradigm-and-plugin-tree.md)）**：**副作用回退机制被取代**：`register_cache_cleaner()` 的「人工登记清理器」约定由**可回退 effect 自动追踪**取代（`ctx.effect` 在组件卸载时按 LIFO 回退，漏登记不再静默泄漏）；启动/关闭时序改由组件树生命周期承载。过渡期 cleaner 保留为逃生舱，一个版本周期后删除。

## Context

`bot.py` 长期作为扁平的模块级启动入口，启动逻辑散布在各模块导入路径中，存在以下问题：

1. **隐式顺序依赖**：NoneBot 初始化必须在服务注册之前，WebUI 必须在服务之后，微信桥接必须在 WebUI 之后——全靠维护者脑记。
2. **降级策略不明确**：某个服务（如 LLM）初始化失败时，是崩掉整个进程还是降级运行？同一服务在不同场景下的降级行为未定义。
3. **热重载状态残留**：`/重载服务` 或 `/重启` 时，全局缓存（限流计数器、信号量、TTL 缓存等）可能残留旧状态，缺乏统一的清理机制。

## Decision

### 一、八阶段显式启动生命周期

`Application` 类管理完整的启动流程：

```
 阶段 0: bootstrap()       前置初始化
         ├─ 同步 WebUI 可编辑字段
         ├─ 设置日志级别
         └─ 校验入口配置（admin_ids 等）

 阶段 1: init_nonebot()    NoneBot 初始化 + 适配器注册
         ├─ nonebot.init()
         ├─ 注册 OneBot V11 适配器
         └─ 绑定连接/断开事件回调

 阶段 2: init_services()   服务初始化
         ├─ 按固定顺序注册 8 个核心服务（OCR → 审核 → LLM → 记忆 → 表情包 → 图像描述 → Agent → 微信）
         └─ 支持降级（LLM 失败 → Mock 替身，其余跳过）

 阶段 3: validate_config() 运行时配置校验
         └─ 校验字段可见性、索引一致性等

 阶段 4: bind_handlers()   事件处理器绑定
         └─ dispatcher → NoneBot matchers

 阶段 5: mount_webui()     WebUI 管理界面（可选）
         └─ FastAPI + 静态文件服务

 阶段 6: mount_wechat()    微信桥接（可选）
         └─ WeChatBot SDK 启动 + 心跳

 阶段 7: run()             注册全局异常处理器，进入 NoneBot 事件循环（阻塞）
```

**设计原则**：
- 每个阶段有明确的职责和异常处理
- 阶段 5、6 可根据配置跳过
- 各阶段可单独调用，便于测试和调试

### 二、服务降级策略

> **⚠ 场景限定**：本节描述**启动时**（`Application.run()`）的降级行为。热重载时（`/重载服务`）采用不同的策略——LLM 失败时完整回滚到旧服务，详见 [`architecture.md §2.4`](../../architecture.md#24-配置管理与热重载)。

服务初始化按固定顺序执行（`core/init_modules.py`），分为三类：

| 类别 | 服务 | 失败行为 |
|------|------|----------|
| **核心** | LLM | 必须注册。失败时注册 `MockLLMService` 替身，返回友好的不可用提示，保证后续调用不崩溃 |
| **可选** | OCR、审核、记忆、表情包、图像描述、Agent | 配置缺失或初始化失败时记录日志并跳过，不阻断启动 |
| **条件** | 微信桥接 | 只有 `WECHAT_ENABLE=true` 且 SDK 可用时才尝试注册，否则跳过 |

`MockLLMService` 实现了与真实 LLM 服务相同的接口（`call`、`call_with_tools`、`adaptive_router`），确保下游代码无需条件判断即可调用。

注册的 8 个服务的完整清单定义在 `core/init_modules.py` 的 `_SERVICE_TABLE` 中：OCR → 审核 → LLM → 记忆 → 表情包 → 图像描述 → Agent → 微信桥接。

### 三、热重载与全局缓存清理

**问题**：全局可变状态分散在各模块模块级变量中（限流队列、信号量、TTL 缓存等），`/重载服务` 时需逐一清理。

**方案**：统一缓存注册表（`cache_registry.py`）

```python
# 注册（模块初始化时）
register_cache_cleaner(_clear_my_cache)

# 清理（热重载时统一调用）
clear_all_caches()  # 遍历所有注册的 cleaner 并执行
```

已注册的清理器覆盖：
- 短期上下文缓存（`manager.py`）
- 限流计数器（`throttle.py`）
- 消息解析 TTL 缓存（`parser.py`）
- 媒体下载/OCR 信号量（`media.py`）
- Agent 压缩追踪（`compaction.py`）

**热重载事务**（`reload_services_transactional`）：
1. 创建新服务实例
2. 注册到 `ServiceRegistry`（新请求走新实例）
3. 关闭旧服务（等待进行中的请求完成）
4. 清理所有缓存注册表

## Consequences

### 正向影响

1. **启动顺序显式化**：7 阶段一目了然，新增阶段不会打乱已有顺序。
2. **优雅降级**：LLM 服务不可用时机器人仍可运行（返回"AI服务暂时不可用"），而非进程崩溃。
3. **可测试性**：各阶段可独立调用、mock，集成测试可跳过不需要的阶段。
4. **热重载安全**：统一清理机制避免状态残留，`register_cache_cleaner` 成为新增全局状态的标准步骤。

### 负向影响

1. **启动时间增加**：各阶段间存在顺序依赖，无法并行初始化阶段 2（服务初始化内部可并行）。
2. **注册表心智负担**：新增全局缓存的模块需知道 `register_cache_cleaner` 的存在，否则热重载时可能遗留状态。
3. `Application` 类的 `bootstrap()` 阶段仍依赖模块级 `config` 导入，第一阶段之前的副作用无法完全消除。

## Related

- `core/application.py` — Application 生命周期管理器
- `core/init_modules.py` — 服务初始化与降级逻辑
- `utils/infra/cache_registry.py` — 缓存注册表
- `utils/state/cache_cleaners.py` — 清理器集合

## Updates

| Date | Change |
|------|--------|
| 2026-06-22 | 初始采纳 |
