# ADR-0012: Agent 并发安全提交协议

- **Date**: 2026-06-22
- **Last reviewed**: 2026-07-14
- **Status**: Accepted
- **Deciders**: Jstart Team

> **修订（2026-09-15，[ADR-0019](0019-context-paradigm-and-plugin-tree.md)）**：**新增约束**：所有组件生命周期 transition 必须经**全局编排队列 + per-fiber 锁**串行化，状态写入拆 `edit` 与 `Ψ` 两步；换件必须落在**静默点**；会话级激活变更只在**对话的下一轮边界**提交（复用本 ADR 的 per-conversation 锁）。既有提交协议不变。

## Context

Agent 模式下，LLM 可能多次调用工具（搜索、查 Wiki、抓网页等），生成多轮中间回复后才能产生最终回复。这些中间过程产生的大量对话历史需要在发送最终回复后**一次性提交**到全局上下文，而非逐轮写入。

这带来了并发安全问题：
- 同一会话可能同时收到多条用户消息（用户连续发送）
- 如果 Agent 历史在 `generate_reply()` 过程中就写入全局上下文，后续步骤失败时会留下脏数据
- 如果两条消息的 Agent 历史同时提交，可能互相覆盖

## Decision

采用**三步提交协议**，将 Agent 历史写入延迟到 `send_reply()` 成功之后，并使用 per-conversation 锁保护：

### 协议流程

```
步骤 9: generate_reply()
         ├─ Agent 循环调工具，产生中间消息
         └─ 仅返回本地历史副本，不写入全局上下文

步骤 12: send_reply()
         ├─ 发送最终回复到目标平台
         └─ 发送成功后返回

[步骤 13]: commit_agent_history()  ← 由 handler 在管线外调用
            ├─ per-conversation 锁保护
            └─ 将本地历史 append 到全局上下文
```

### 三个关键保证

1. **原子性**：`send_reply()` 失败 → 不提交历史，全局上下文无脏数据。
2. **可见性**：`commit_agent_history()` 使用 per-conversation 的 `asyncio.Lock`，同一会话的两条并发消息串行提交。
3. **隔离性**：步骤 9 中 Agent 对全局上下文是**只读**的（读取历史做 RAG），写入全在步骤 13 完成。

### 代码结构

```python
# pipeline/message_context.py
class MessageContext:
    async def generate_reply(self) -> ReplyResult:
        # Agent 模式：返回 (reply_text, pending_history)
        # 不修改 self.data.conversation_id 对应的全局上下文
        ...

    async def send_reply(self, reply, send_func):
        # 发送成功 → return True
        ...

# 调用方（handler）— pipeline/manager 的顶层函数
from pipeline.manager import commit_agent_history

result = await ctx.generate_reply()
# ... 可能做输出审核 ...
reply = build_reply(result)
if await ctx.send_reply(reply, send_func):
    await commit_agent_history(ctx.conversation_id, result.pending_history)  # per-conversation 锁
```

## Consequences

### 正向影响

1. **脏数据防护**：`send_reply()` 失败时全局上下文不受污染，用户重试不会看到半成品历史。
2. **并发安全**：per-conversation 锁确保同一会话的 Agent 提交串行化，不同会话无竞争。
3. **职责清晰**：管线步骤只做"读取 + 生成"，"写入"后置到 handler 层。

### 负向影响

1. **延迟写入**：Agent 生成的中间推理步骤在 `send_reply()` 前不可见，如果回复发送成功但 `commit_agent_history()` 失败，该轮 Agent 历史永久丢失。（当前处理：记录 error 日志，不阻塞用户流程。）
2. **handler 层责任**：调用方 handler 必须记得在 `send_reply` 成功后调用 `commit_agent_history`，忘记调用会导致 Agent 历史"蒸发"。
3. **非 Agent 模式不受影响**：普通对话（单轮生成）直接在步骤 9 写入全局上下文，因为不存在多轮提交问题。

## Related

- `pipeline/message_context.py` — `generate_reply()`、`send_reply()`
- `pipeline/manager.py` — `commit_agent_history()`（顶层函数）、全局上下文的 per-conversation 锁
- `pipeline/steps/reply_generation.py` — Agent 模式的回复生成
- `handlers/message.py` — 调用方 handler 中 `commit_agent_history` 的实际调用点
- `handlers/wechat_bridge.py` — 微信桥接 handler 中 `commit_agent_history` 的实际调用点

## Updates

| Date | Change |
|------|--------|
| 2026-06-22 | 初始采纳 |
