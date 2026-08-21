# ADR-0008: OneBot 图片发送路径传递方案与协议适配

- **Date**: 2026-06-22
- **Last reviewed**: 2026-07-14
- **Status**: Accepted
- **Deciders**: Jstart Team

## Context

Jstart 需要将 LLM 回复中的 Mermaid 图表渲染为 PNG 图片后发送到 QQ 群/私聊。发送途径 TwoBot 协议（OneBot V11），通过 NoneBot2 的 `MessageSegment.image(file=...)` 接口。

图片发送面临两个核心问题：

1. **OneBot 实现的兼容性差异**：主流的 OneBot 实现（NapCat、go-cqhttp、Lagrange）对图片传输方式的支持存在差异。`base64://` 在普通消息中通常工作正常，但在**合并转发**（Forward Message）的节点中，部分实现无法渲染 `base64://` 图片，导致图片静默丢失。
2. **容器部署的路径可见性**：Jstart 与 OneBot 实现可能处于不同的运行时环境（宿主机 vs Docker 容器），图片文件的磁盘路径在容器中可能不可达。

## Decision

### 方案选择：直接传递路径（替代 `base64://`）

放弃 `base64://` 内嵌方案，改为将文件**绝对路径**作为 `file` 参数直接传递给 OneBot 的 `MessageSegment.image()`。底层的 OneBot 实现（NapCat、go-cqhttp、Lagrange 等）自行负责路径到 `file://` URI 或文件读取的转换。

**改动范围**（`pipeline/message_sender.py`、`adapters/onebot_v11/message.py`）：

- `_do_send_segment()`：不构造 base64 编码，直接使用 `seg["content"]` 路径传递给 `OutgoingMessage.image()`
- `_do_send_forward()`：同上，直接传递路径
- 段解析 `_resolve_and_filter_segments()`：Mermaid 图片段和表情包图片段都通过 `get_container_path()` 进行容器路径映射，`content` 存放容器可读路径，`host_path` 存放宿主机绝对路径用于存在性校验
- 适配器层 `segment_to_onebot()`：将 `OutgoingSegment.data["file"]` 原样填入 OneBot `MessageSegment.image(file=...)`

### 容器路径映射策略

```
宿主机路径 (host_path)  ─── 文件存在性校验 ──→  分段/转发使用 content
                           ↓
                get_container_path()
                           ↓
   容器内路径 (content)  ─── OneBot 实现内部转换为 file:// URI 或直接读取
```

- 当 Jstart 和 OneBot 在同一宿主机运行时：`get_container_path()` 返回原路径，OneBot 实现直接读取
- 当 OneBot 在 Docker 容器中运行时：通过 `container_host_home_map` 配置宿主机 home → 容器 home 的映射，`get_container_path()` 自动转换路径

### `_should_use_forward()` 决策规则不变

消息文本长度超过 `forward_threshold`（默认 150 字符）时使用合并转发，不因包含图片而禁用。因为改为路径传递后，合并转发节点中的图片也能正常渲染。

### 降级链

```
send_reply()
  ├─ _resolve_and_filter_segments()
  │    ├─ 缓存命中 → 正常构造 image 段
  │    ├─ 缓存未命中（内存+磁盘均无）→ 降级为 [Mermaid: UUID] 文本占位
  │    └─ 容器路径映射：content = get_container_path(abs_path)
  │
  ├─ _should_use_forward() == True
  │    └─ _do_send_forward()
  │         ├─ 文件不存在 → return False → send_segments()
  │         └─ 成功 → 发送合并转发
  │
  └─ _should_use_forward() == False
       └─ send_segments() → _do_send_segment()
            ├─ 图片文件读取出错/API返回错误 → break 跳过该段
            └─ 成功 → 发送该段
```

### 协议前置模式的处理

`_ProtocolSendStrategy`（用于非 OneBot 协议适配器）直接传递 `seg["content"]`（即映射后的路径），由底层 `BotProtocol.send_message()` 自行处理路径到消息格式的转换。该模式不涉及 OneBot 特有参数。

## Consequences

### 正向影响

1. **合并转发图片正常渲染**：NapCat、go-cqhttp、Lagrange 等 OneBot 实现均支持从路径读取图片文件，解决了 `base64://` 的兼容性问题。
2. **大幅减小消息体**：路径字符串仅几十字节，而 base64 编码的 PNG 图片可达数 MB。减小了 NoneBot → OneBot 的 HTTP 请求体大小，降低网络延迟。
3. **路径映射统一**：Mermaid 图片和表情包图片使用同一套 `get_container_path()` 容器路径映射逻辑，减少维护成本。

### 负向影响

1. **文件系统依赖**：OneBot 实现必须能够读取路径指向的文件。Docker 部署时需要正确挂载缓存目录，否则图片无法渲染。
2. **无文件存在性校验**：合并转发不再先读取文件内容，因此无法在构造节点时校验文件是否存在（但仍可通过检查 `img_path.exists()` 做外部的路径有效性验证，不存在时 return False 触发降级）。
3. **路径格式差异**：不同 OneBot 实现（NapCat vs go-cqhttp）可能对路径分隔符或格式有隐式假设，需要实际测试。当前基于 NapCat 测试正常。

### 对于新增协议适配器的要求

实现 `BotProtocol` 接口的新适配器需注意：

- `send_message()` 的 `OutgoingMessage.image(path)` 参数约定为容器内可读的**绝对路径**
- 适配器应自行决定如何将路径转换为目标平台所接受的图片格式（`file://` URI、base64、URL 上传等）
- 适配器不应假设路径一定可读，应做好异常处理

## 实现要点

- 路径传递在 `adapters/onebot_v11/message.py` 的 `segment_to_onebot()` 中完成：直接使用 `seg.data.get("file", "")` 作为 OneBot `MessageSegment.image(file=...)` 的 `file` 参数
- Mermaid 图片路径在 `_resolve_and_filter_segments()` 中通过 `get_container_path()` 完成容器路径映射
- 宿主机路径用于 `img_path.exists()` 校验，容器路径用于实际发送

## 与其他 ADR 的关系

- **ADR-0009（协议前置架构）**：`_ProtocolSendStrategy` 的行为由该 ADR 约束，所有协议共用 `OutgoingMessage` 抽象
- **ADR-0011（弹性工程）**：发送失败时的重试和降级策略

## Related

- PR: Mermaid 图表渲染的图片未能发送至 QQ（路径传递改造）
- [二次开发指南 → Mermaid 图表渲染与图片发送](../../dev-guide.md#mermaid-图表渲染与图片发送)
- `pipeline/message_sender.py` — `_OneBotSendStrategy`、`_ProtocolSendStrategy`、`MessageSender`
- `utils/text/meme_utils.py` — `get_container_path()`
- `adapters/onebot_v11/message.py` — `segment_to_onebot()`
