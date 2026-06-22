# ADR-0008: OneBot 图片发送的 file:// URI 方案与协议适配

- **Date**: 2026-06-22
- **Status**: Accepted
- **Deciders**: Jstart Team

## Context

Jstart 需要将 LLM 回复中的 Mermaid 图表渲染为 PNG 图片后发送到 QQ 群/私聊。发送途径 TwoBot 协议（OneBot V11），通过 NoneBot2 的 `MessageSegment.image(file=...)` 接口。

图片发送面临两个核心问题：

1. **OneBot 实现的兼容性差异**：主流的 OneBot 实现（NapCat、go-cqhttp、Lagrange）对图片传输方式的支持存在差异。`base64://` 在普通消息中通常工作正常，但在**合并转发**（Forward Message）的节点中，部分实现无法渲染 `base64://` 图片，导致图片静默丢失。
2. **容器部署的路径可见性**：Jstart 与 OneBot 实现可能处于不同的运行时环境（宿主机 vs Docker 容器），图片文件的磁盘路径在容器中可能不可达。

## Decision

### 方案选择：`file://` URI（替代 `base64://`）

放弃 `base64://` 内嵌方案，改用 `file://` URI 协议发送本地图片文件。

**改动范围**（`pipeline/message_sender.py`）：

- 分段发送 `_do_send_segment()`：移除 `img_path.read_bytes()` + `base64.b64encode()`，改用 `Path(seg["content"]).as_uri()`
- 合并转发 `_do_send_forward()`：同上，移除 base64 编码，改用 `file://` URI
- 段解析 `_resolve_and_filter_segments()`：Mermaid 图片段和表情包图片段都通过 `get_container_path()` 进行容器路径映射，`content` 存放容器可读路径，`host_path` 存放宿主机绝对路径用于存在性校验

### 容器路径映射策略

```
宿主机路径 (host_path)  ─── 文件存在性校验 ──→  分段/转发使用 content
                           ↓
                get_container_path()
                           ↓
容器内路径 (content)  ─── file:// URI ──→  OneBot 实现
```

- 当 Jstart 和 OneBot 在同一宿主机运行时：`get_container_path()` 返回原路径，`file://` 直接可用
- 当 OneBot 在 Docker 容器中运行时：通过 `container_host_home_map` 配置宿主机 home → 容器 home 的映射，`get_container_path()` 自动转换路径

### `_should_use_forward()` 决策规则不变

消息文本长度超过 `forward_threshold`（默认 150 字符）时使用合并转发，不因包含图片而禁用。因为改造为 `file://` URI 后，合并转发节点中的图片也能正常渲染。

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

`_ProtocolSendStrategy`（用于非 OneBot 协议适配器）直接传递 `seg["content"]`（即映射后的路径），由底层 `BotProtocol.send_message()` 自行处理路径到消息格式的转换。该模式不涉及 `file://` URI 的构造。

## Consequences

### 正向影响

1. **合并转发图片正常渲染**：NapCat、go-cqhttp、Lagrange 等 OneBot 实现在合并转发节点中均支持 `file://` URI，解决了 `base64://` 的兼容性问题。
2. **大幅减小消息体**：`file://` 路径仅几十字节，而 base64 编码的 PNG 图片可达数 MB。减小了 NoneBot → OneBot 的 HTTP 请求体大小，降低网络延迟。
3. **路径映射统一**：Mermaid 图片和表情包图片使用同一套 `get_container_path()` 容器路径映射逻辑，减少维护成本。

### 负向影响

1. **文件系统依赖**：OneBot 实现必须能够读取 `file://` URI 指向的文件。Docker 部署时需要正确挂载缓存目录，否则图片无法渲染。
2. **无文件存在性校验**：合并转发不再先读取文件内容，因此无法在构造节点时校验文件是否存在（但仍可通过检查 `img_path.exists()` 做外部的路径有效性验证，不存在时 return False 触发降级）。
3. **图片体积限制**：部分 OneBot 实现可能对 `file://` 读取的图片有单文件大小限制，超大图片（如 20MB+）可能失败。当前 Mermaid 图表通常 < 100KB，暂不影响。

### 对于新增协议适配器的要求

实现 `BotProtocol` 接口的新适配器需注意：

- `send_message()` 的 `OutgoingMessage.image(path)` 参数约定为容器内可读的**绝对路径**
- 适配器应自行决定如何将路径转换为目标平台所接受的图片格式（`file://` URI、base64、URL 上传等）
- 适配器不应假设路径一定可读，应做好异常处理

## Related

- PR: Mermaid 图表渲染的图片未能发送至 QQ（`file://` URI 改造）
- [二次开发指南 → Mermaid 图表渲染扩展](../dev-guide.md#11-mermaid-图表渲染扩展)
- `pipeline/message_sender.py` — `_OneBotSendStrategy`、`_ProtocolSendStrategy`、`MessageSender`
- `utils/text/meme_utils.py` — `get_container_path()`
