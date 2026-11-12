# ADR-0014: RTK 实时冗余裁剪（Real-Time Tokenization Filter）

- **Date**: 2026-06-22
- **Last reviewed**: 2026-07-14
- **Status**: Accepted
- **Deciders**: Jstart Team

> **修订（2026-09-15，[ADR-0019](0019-context-paradigm-and-plugin-tree.md)）**：**定位调整**：RTK 裁剪由「硬编码在 `execute_tool` 内」降为 `tool/after` 事件的**默认实现**，可被组件观察、替换或关闭；裁剪算法与阈值不变。

## Context

Agent 工具调用产生的输出可能包含大量冗余内容：
- 网页抓取的 HTML 残留空白
- API 返回的格式化冗长
- Markdown 渲染产生的连续空行和缩进

这些冗余内容直接送入 LLM 上下文会浪费 Token（尤其是中文场景，每 Token 约 1.5-2 字符）。上游工具服务的输出格式不受 Jstart 控制，需要在消费侧做通用裁剪。

## Decision

在工具执行管线中嵌入**实时冗余裁剪（RTK）** 环节。

### 架构位置

```
tool.execute(**kwargs)
       ↓
  raw_result
       ↓
  BaseTool.output_filter()  ← RTK 在此处
       ↓
  filtered_result → LLM
```

### 两种控制粒度

1. **工具级别**: `BaseTool.enable_rtk = True`（默认开启），子类可关闭。
2. **调用级别**: `output_filter()` 方法，子类可覆盖实现自定义过滤。

### 默认裁剪规则

| 规则 | 正则 | 替换为 |
|------|------|--------|
| 3+ 连续空行 | `\n{3,}` | `\n\n` |
| 2+ 连续空格/制表符 | `[ \t]{2,}` | 单空格 |
| 2+ 连续省略号 | `…{2,}` | `…` |
| 4+ 连续点号 | `\.{4,}` | `...` |
| 行首空白 | `^[ \t]+\n` | 空字符串 |
| 行尾空白 | `\n[ \t]+$` | 空字符串 |
| 全分隔线行 | `^\s*[-–—]+\s*$` | 空字符串 |

### 使用示例

```python
class SearchMemoryTool(BaseTool):
    enable_rtk = True  # 默认行为，可省略

    async def execute(self, **kwargs) -> str:
        # 返回原始结果，不需要自行裁剪
        return raw_result

class CustomTool(BaseTool):
    enable_rtk = False  # 关闭默认裁剪

    def output_filter(self, result: str) -> Tuple[str, int]:
        # 自定义裁剪逻辑
        result = result.replace("===", "")
        return result, len(original) - len(result)
```

### Token 节省估算

`estimate_tokens_saved()` 按不同语言的字/Token 比估算（中文 1.5-2，英文 4），用于日志观察，不作为精确计费依据。

## Consequences

### 正向影响

1. **透明省 Token**：所有工具输出自动裁剪，Agent 开发者无需关注。
2. **可插拔**：通过 `enable_rtk` 和 `output_filter()` 覆盖支持自定义。
3. **正则高效**：预编译 pattern，单次过滤通常在 0.1ms 以内。

### 负向影响

1. **纯语法裁剪**：仅基于正则做格式清理，不做语义级去重或摘要，可能保留语义冗余。
2. **中文特殊性**：中英文混合场景下，正则对中文空格的处理可能不够精确（如全角空格未被覆盖）。
3. **长度恢复不可逆**：过滤后原始信息丢失，无法用于调试（可在日志中按需记录原始长度）。

## Related

- `utils/text/rtk_filter.py` — RTK 核心实现
- `base/tool_base.py` — `BaseTool.output_filter()` 和 `enable_rtk`
- `core/services/agent.py` — Agent 执行管线的 RTK 调用点

## Updates

| Date | Change |
|------|--------|
| 2026-06-22 | 初始采纳 |
