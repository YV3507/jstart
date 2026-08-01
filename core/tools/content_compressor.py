# core/tools/content_compressor.py
"""
Pipeline 内容类型感知压缩——将现有的 RTK 简单模式匹配升级为内容类型驱动的压缩管线。

将工具输出根据内容类型（JSON/日志/代码/HTML 等）选择专用压缩器，
实现比通用模式匹配更高的压缩比，同时保留关键语义信息。

设计原则（来自 Firefly）：
  - 所有压缩都是启发式，不调用 LLM
  - No-downgrade 规则：结构化压缩优先于无脑截断
  - 输出压缩比标记供上层系统引用

用法：
    compressor = PipelineCompressor()
    result = compressor.compress(long_json_output)
    print(result.compressed)
    print(f"压缩比: {result.ratio:.0%}，策略: {result.strategy}")

与 rtk_filter.py 的关系：
  - rtk_filter: 通用模式匹配，去除空白/空行等冗余（轻量前置）
  - content_compressor: 内容类型感知压缩，按类型选策略（重型管线）
  - 两者互补：先 rtk_filter 再 content_compressor 效果最佳
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path

from utils.infra.logger import logger

# BeautifulSoup 可选导入，用于 HTML 压缩
try:
    from bs4 import BeautifulSoup
    HAS_BS4 = True
except ImportError:
    HAS_BS4 = False
    logger.warning("beautifulsoup4 未安装，HTML 压缩将使用正则回退")


# =============================================================================
# 常量与配置
# =============================================================================

# 短内容阈值（字符数），低于此跳过压缩
SHORT_CONTENT_THRESHOLD = 100

# JSON 数组截断阈值——保留的前 N 项
JSON_ARRAY_MAX_ITEMS = 20

# JSON Key 缩写映射（长 key → 简短 key）
JSON_KEY_SHORTHAND: dict[str, str] = {
    "conversation_id": "cid",
    "timestamp": "ts",
    "message": "msg",
    "message_id": "mid",
    "user_id": "uid",
    "group_id": "gid",
    "content": "ct",
    "created_at": "ca",
    "updated_at": "ua",
    "description": "desc",
    "parameters": "params",
    "function": "fn",
    "arguments": "args",
    "response": "rsp",
    "request": "req",
    "status_code": "sc",
    "error_code": "ec",
    "error_message": "err",
    "exception": "exc",
    "metadata": "meta",
    "properties": "props",
    "configuration": "config",
    "additional": "addl",
    "identifier": "id",
    "username": "uname",
    "nickname": "nname",
    "avatar": "av",
    "signature": "sig",
}

# Diff 连续上下文行保留上限
DIFF_CONTEXT_KEEP_LINES = 3

# 搜索结果的连续行合并阈值
SEARCH_MERGE_THRESHOLD = 2

# HeadTail 策略：保留头占比
HEADTAIL_HEAD_RATIO = 0.50
# HeadTail 策略：保留尾占比
HEADTAIL_TAIL_RATIO = 0.25

# 数据文件输出目录
DATA_RESULTS_DIR = Path("data/tool-results")

# 压缩效果阈值：压缩比高于此值时视为"无效压缩"，回退原始内容
INEFFECTIVE_COMPRESSION_RATIO = 0.95


# =============================================================================
# 数据类型
# =============================================================================

@dataclass
class CompressResult:
    """压缩结果数据类。"""
    compressed: str        # 压缩后的内容
    original_size: int     # 原始字符数
    compressed_size: int   # 压缩后字符数
    ratio: float           # 压缩比 (0.0~1.0)，越小压缩越多
    strategy: str          # 策略名：json_minifier / html_extract / 等
    content_type: str      # 检测到的内容类型

    def __post_init__(self):
        """确保 ratio 始终正确反映实际压缩比。"""
        if self.original_size > 0 and self.compressed_size >= 0:
            self.ratio = self.compressed_size / self.original_size
        else:
            self.ratio = 1.0

    @property
    def compressed_notice(self) -> str:
        """生成压缩标记，供上层系统识别。"""
        return (
            f"<compressed: {self.ratio:.0%} via {self.strategy}, "
            f"ref(id): {self.content_type}>"
        )


# =============================================================================
# 内容类型检测
# =============================================================================

# --- 检测用正则 ---

_LOG_TIMESTAMP_PATTERN = re.compile(
    r"\d{4}[-/]\d{2}[-/]\d{2}[ T]\d{2}:\d{2}(:\d{2})?"
)
_LOG_LEVEL_PATTERN = re.compile(
    r"\b(INFO|DEBUG|WARN(ING)?|ERROR|CRITICAL|TRACE|FATAL)\b"
)

_HTML_TAG_PATTERN = re.compile(
    r"<(html|!DOCTYPE|div|span|table|a\s+|img|p|h[1-6]|body|head|title|meta|link|script|style)[>\s]",
    re.IGNORECASE,
)

_DIFF_HEADER_PATTERN = re.compile(
    r"^(diff --git |--- [abc]/|\+\+\+ [bc]/|@@ -\d+,\d+ \+\d+,\d+ @@)",
    re.MULTILINE,
)

_CODE_FUNC_PATTERN = re.compile(
    r"^(def |class |function |async def |export function |"
    r"export default |const \w+ = \(|var \w+ = |let \w+ = |"
    r"\w+ = function)",
    re.MULTILINE,
)
_CODE_LANG_PATTERN = re.compile(
    r"^(import |from |using |namespace |#include|"
    r"pub (fn|struct|enum|impl|trait|mod)|"
    r"fn |int main|public class|private |protected |"
    r"void main|static void)",
    re.MULTILINE,
)

_GREP_RESULT_PATTERN = re.compile(
    r"^([^:]+?)"
    r":(\d+)"
    r"[: ]"
    r"(.+)$",
    re.MULTILINE,
)

_COMMAND_PATTERNS = [
    re.compile(r"^(npm (test|run|install|build)|pip (list|install|show)|"
               r"cargo (build|test|run|check)|go (build|test|run|mod)|"
               r"yarn (test|run|install)|pnpm (test|run|install)|"
               r"poetry (install|add|update)|"
               r"pytest|mvn test|gradle build)", re.MULTILINE),
    re.compile(r"^(git (log|diff|status|branch|commit|push|pull|checkout|"
               r"rebase|merge|stash|clone|add|reset))", re.MULTILINE),
    # git log raw output (commit lines)
    re.compile(r"^commit\s+[a-f0-9]{7,40}\b", re.MULTILINE),
    re.compile(r"^[$❯>]\s"),  # shell prompt ($, ❯, >)
]


def detect_content_type(content: str) -> str:
    """检测内容类型。

    通过正则和启发式动态判定，无需 LLM。
    检测优先级：json > html > diff > command > log > code > search_result > text

    Returns:
        内容类型：json / html / diff / command / log / code / search_result / text
    """
    if not content:
        return "text"

    stripped = content.strip()

    # 1. JSON 检测：以 { 或 [ 开头，且可被 json.loads 解析
    if stripped and stripped[0] in ("{", "["):
        try:
            json.loads(stripped)
            return "json"
        except (json.JSONDecodeError, ValueError):
            pass

    # 2. HTML 检测：在前 500 字符内包含明显 HTML 标签
    if _HTML_TAG_PATTERN.search(stripped[:500]):
        return "html"

    # 3. Diff 检测：包含 unified diff 格式头部
    if _DIFF_HEADER_PATTERN.search(stripped[:1000]):
        return "diff"

    # 4. Command 检测：在 log 之前，因为命令输出可能也包含日志特征
    if _match_command_pattern(content):
        return "command"

    # 5. Log 检测：时间戳或日志级别出现多次
    first_20_lines = "\n".join(stripped.split("\n")[:20])
    ts_count = len(_LOG_TIMESTAMP_PATTERN.findall(first_20_lines))
    level_count = len(_LOG_LEVEL_PATTERN.findall(first_20_lines))
    if ts_count >= 2 or level_count >= 2:
        return "log"

    # 6. Code 检测：函数/类定义或语言关键词
    if _CODE_FUNC_PATTERN.search(stripped[:1000]) or _CODE_LANG_PATTERN.search(stripped[:1000]):
        return "code"

    # 7. Search result 检测：grep/glob 输出格式（路径:行号:内容）
    if _GREP_RESULT_PATTERN.search(stripped[:500]):
        return "search_result"

    # 8. 默认 text
    return "text"


def _match_command_pattern(content: str) -> bool:
    """检测内容是否包含命令输出特征。"""
    lines = content.split("\n")[:10]
    for line in lines:
        stripped_line = line.strip()
        if not stripped_line:
            continue
        for pattern in _COMMAND_PATTERNS:
            if pattern.search(stripped_line):
                return True
    return False


# =============================================================================
# 专用压缩器
# =============================================================================


def compress_json(content: str) -> tuple[str, str]:
    """JSON 精简化压缩。

    策略：
    1. 去除 JSON 中的空白和换行（compact 序列化）
    2. Key 缩写映射（长 key → 短 key）
    3. 数组截断：超过 N 项的数组只保留前 N 项 + 省略计数

    Returns:
        (压缩后的内容, 策略名)
    """
    try:
        data = json.loads(content)
    except (json.JSONDecodeError, ValueError):
        return content, "json_minifier"

    def _shorten_keys(obj):
        """递归缩写字典 key。"""
        if isinstance(obj, dict):
            return {
                JSON_KEY_SHORTHAND.get(k, k): _shorten_keys(v)
                for k, v in obj.items()
            }
        if isinstance(obj, list):
            return [_shorten_keys(item) for item in obj]
        return obj

    def _truncate_arrays(obj, max_items=JSON_ARRAY_MAX_ITEMS):
        """递归截断过长的数组。"""
        if isinstance(obj, dict):
            return {k: _truncate_arrays(v, max_items) for k, v in obj.items()}
        if isinstance(obj, list):
            if len(obj) > max_items:
                truncated = [_truncate_arrays(item, max_items) for item in obj[:max_items]]
                truncated.append(f"... ({len(obj) - max_items} items omitted)")
                return truncated
            return [_truncate_arrays(item, max_items) for item in obj]
        return obj

    shortened = _shorten_keys(data)
    truncated = _truncate_arrays(shortened)
    result = json.dumps(truncated, ensure_ascii=False, separators=(",", ":"))

    return result, "json_minifier"


def compress_html(content: str) -> tuple[str, str]:
    """HTML 压缩——提取纯文本。

    注意：已有的 FetchUrlTool 已用 BeautifulSoup 提取过文本，
    此处处理的是原始 HTML raw 内容。

    目标：缩小 40-70%

    Returns:
        (压缩后的内容, 策略名)
    """
    if HAS_BS4:
        # type: ignore[possibly-undefined] — HAS_BS4 保证 BeautifulSoup 已导入
        soup = BeautifulSoup(content, "html.parser")  # type: ignore[name-defined]
        for tag in soup(["script", "style", "noscript", "iframe", "svg", "canvas"]):
            tag.decompose()
        text = soup.get_text(separator="\n", strip=True)
    else:
        # 正则回退：先移除 script/style 内容
        text = re.sub(
            r"<script[^>]*>.*?</script>",
            "",
            content,
            flags=re.DOTALL | re.IGNORECASE,
        )
        text = re.sub(
            r"<style[^>]*>.*?</style>",
            "",
            text,
            flags=re.DOTALL | re.IGNORECASE,
        )
        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"&nbsp;|&lt;|&gt;|&amp;|&quot;", " ", text)
        text = re.sub(r"\s+", " ", text).strip()

    # 压缩多余空行
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = text.strip()

    return text, "html_extract"


def compress_command(content: str) -> tuple[str, str]:
    """命令输出结构化摘要。

    识别常见命令输出格式并提取结构化摘要：
    - git log: 提取 commit hash + message 摘要，省略 diff 细节
    - npm test / pytest: 提取 test 统计（pass/fail/skip 计数）
    - pip list: 转换为表格摘要（package name + version）
    - 未知命令格式：回退到 HeadTail 策略

    Returns:
        (压缩后的内容, 策略名)
    """
    stripped = content.strip()

    # --- git log ---
    git_commits = re.findall(r"^commit\s+([a-f0-9]{7,40})", stripped, re.MULTILINE)
    if git_commits and len(git_commits) >= 1:
        return _compress_git_log(stripped, git_commits), "command_summary"

    # --- pip list ---
    if (re.search(r"^Package\s+Version", content, re.MULTILINE)
            and re.search(r"^---+\s+---", content, re.MULTILINE)):
        return _compress_pip_list(content), "command_summary"

    # --- pytest / npm test ---
    test_summary = _extract_test_summary(content)
    if test_summary:
        return test_summary, "command_summary"

    # 回退到 HeadTail
    return compress_text(content)


def _compress_git_log(content: str, commits: list[str]) -> str:
    """压缩 git log 输出：提取 commit hash + message 摘要。"""
    lines = content.split("\n")
    result_parts = []
    current_commit = ""
    current_msg: list[str] = []

    for line in lines:
        m = re.match(r"^commit\s+([a-f0-9]{7,40})", line)
        if m:
            if current_commit and current_msg:
                msg = " ".join(current_msg).strip()
                result_parts.append(f"{current_commit[:8]}  |  {msg[:120]}")
            current_commit = m.group(1)
            current_msg = []
        elif re.match(r"^Merge:", line) or re.match(r"^Author:", line) or re.match(r"^Date:", line):
            continue  # 跳过元数据
        elif line.startswith("    "):
            msg_line = line.strip()
            if msg_line and not msg_line.startswith(("Signed-off-by", "Reviewed-by", "Co-authored-by")):
                current_msg.append(msg_line)

    if current_commit and current_msg:
        msg = " ".join(current_msg).strip()
        result_parts.append(f"{current_commit[:8]}  |  {msg[:120]}")

    result_parts.append(f"\n(+{len(commits)} commits)")
    return "\n".join(result_parts)


def _compress_pip_list(content: str) -> str:
    """压缩 pip list 输出为简洁格式。"""
    lines = content.split("\n")
    packages = []
    in_table = False
    header_skipped = False

    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        if "Package" in stripped and "Version" in stripped:
            in_table = True
            continue
        if in_table and not header_skipped:
            if stripped.startswith("---"):
                header_skipped = True
            continue
        if in_table and header_skipped:
            parts = stripped.split()
            if len(parts) >= 2:
                packages.append(f"{parts[0]}=={parts[1]}")

    if not packages:
        return content

    packages.sort()
    if len(packages) > 30:
        return (
            f"Installed packages: {len(packages)} total\n"
            f"{packages[0]}\n...\n{packages[-1]}"
        )
    return "\n".join(packages)


def _extract_test_summary(content: str) -> str | None:
    """提取测试统计信息。"""
    # pytest 详细格式: 10 passed, 2 failed, 1 skipped in 2.34s
    m = re.search(
        r"(\d+\s+passed.*?\d+\s+failed.*?in\s+\d+\.\d+s)",
        content,
    )
    if m:
        return f"Test Summary: {m.group(1)}"

    # pytest 简单格式: 10 passed in 2.34s
    m = re.search(r"(\d+\s+passed.*?in\s+\d+\.\d+s)", content)
    if m:
        return f"Test Summary: {m.group(1)}"

    # npm test 格式: Tests: 10 passed, 10 total
    m = re.search(r"Tests:\s+(\d+\s+passed.*?total)", content, re.IGNORECASE)
    if m:
        return f"Test Summary: {m.group(1)}"

    # 通用的 pass/fail 汇总行（最后几行）
    lines = content.strip().split("\n")
    summary_lines = []
    for line in lines[-10:]:
        if any(kw in line.lower() for kw in ["passed", "failed", "error", "skipped"]):
            summary_lines.append(line.strip())
    if summary_lines:
        return "Test Summary: " + " | ".join(summary_lines[-3:])

    return None


def compress_log(content: str) -> tuple[str, str]:
    """日志模板压缩。

    策略：
    1. 识别重复的行模式（去除时间戳和日志级别前缀后归一化）
    2. 重复行合并为 [pattern] × N
    3. 保留时间戳序列中的趋势信息（保留不同模板）

    Returns:
        (压缩后的内容, 策略名)
    """
    lines = content.split("\n")

    def _normalize(line: str) -> str:
        """去除时间戳和日志级别前缀，提取内容模板。"""
        # 去除开头时间戳: 2024-01-01 12:00:00,123
        line = re.sub(
            r"^\d{4}[-/]\d{2}[-/]\d{2}[ T]\d{2}:\d{2}(:\d{2})?(,\d{3})?\s*",
            "",
            line,
        )
        # 去除日志级别: [INFO] [ERROR] (INFO) ...
        line = re.sub(
            r"^\[?(INFO|DEBUG|WARN(ING)?|ERROR|CRITICAL|TRACE|FATAL)\]?\s*",
            "",
            line,
            flags=re.IGNORECASE,
        )
        return line.strip()

    # 统计每种模板的出现次数
    template_counts: dict[str, list[int]] = {}
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        normalized = _normalize(stripped)
        if normalized:
            if normalized not in template_counts:
                template_counts[normalized] = []
            template_counts[normalized].append(i)

    # 构建压缩结果
    result_lines = []
    total_lines = sum(len(v) for v in template_counts.values())

    if total_lines <= 3:
        return content, "log_dedup"

    for template in sorted(template_counts, key=lambda t: -len(template_counts[t])):
        positions = template_counts[template]
        count = len(positions)
        if count <= 2:
            for idx in positions:
                result_lines.append(lines[idx].strip())
        else:
            result_lines.append(f"[pattern] × {count}  |  {template[:120]}")

    return "\n".join(result_lines), "log_dedup"


def compress_diff(content: str) -> tuple[str, str]:
    """Diff 压缩。

    策略：
    1. 保留上下文行（但限制连续无变化行数）
    2. 去除大段无变化的噪音
    3. 标记统计：(+N/-M lines across K files)

    Returns:
        (压缩后的内容, 策略名)
    """
    lines = content.split("\n")
    result_lines = []
    touched_files: set[str] = set()
    total_add = 0
    total_del = 0

    i = 0
    while i < len(lines):
        line = lines[i]

        # 文件头部
        header_match = re.match(r"^diff --git a/(.+) b/(.+)$", line)
        if header_match:
            touched_files.add(header_match.group(2))
            result_lines.append(line)
            i += 1
            continue

        # Hunk 头部
        hunk_match = re.match(r"^@@ -\d+,\d+ \+\d+,\d+ @@", line)
        if hunk_match:
            result_lines.append(line)
            i += 1
            hunk_lines = []
            context_count = 0
            omitted_context = 0
            while i < len(lines) and not (
                re.match(r"^(diff --git |@@ -)", lines[i])
            ):
                cl = lines[i]
                if cl.startswith("+"):
                    total_add += 1
                    context_count = 0
                    hunk_lines.append(cl)
                elif cl.startswith("-"):
                    total_del += 1
                    context_count = 0
                    hunk_lines.append(cl)
                else:
                    context_count += 1
                    if context_count <= DIFF_CONTEXT_KEEP_LINES:
                        hunk_lines.append(cl)
                    else:
                        omitted_context += 1
                i += 1
            if omitted_context > 0:
                hunk_lines.append(f"  ... ({omitted_context} context lines omitted)")
            result_lines.extend(hunk_lines)
            continue

        i += 1

    # 追加统计行
    files_count = len(touched_files)
    result_lines.append(f"(+{total_add}/-{total_del} lines across {files_count} file(s))")

    result = "\n".join(result_lines)
    if result.strip() == content.strip():
        return content, "diff_context"
    return result, "diff_context"


def compress_code(content: str) -> tuple[str, str]:
    """代码压缩——去除注释和多余空行，保留结构。

    策略：
    1. 去除多行注释（/* */）
    2. 去除单行注释（#、//），避开字符串内的注释标记
    3. 去除多余空行（合并超过 1 行的连续空行）
    4. 保留结构（函数签名、类定义、控制流）

    Returns:
        (压缩后的内容, 策略名)
    """
    # 去除多行注释 /* ... */
    cleaned = re.sub(r"/\*[\s\S]*?\*/", "", content)

    # 逐行处理
    lines = cleaned.split("\n")
    result_lines = []

    for line in lines:
        stripped = line.strip()

        # 保留 shebang
        if stripped.startswith("#!/"):
            result_lines.append(line)
            continue

        # 跳过纯注释行（仅 # 开头的行或仅 // 开头的行，但不是字符串）
        if re.match(r"^\s*#", line) or re.match(r"^\s*//", line):
            continue

        # 去除行内注释（从 # 或 // 截断），注意避开字符串
        cleaned_line = _strip_inline_comment(line)
        result_lines.append(cleaned_line)

    # 合并多余空行（保留最多 1 行连续空行）
    content = "\n".join(result_lines)
    content = re.sub(r"\n{3,}", "\n\n", content)

    return content.strip(), "code_strip"


def _strip_inline_comment(line: str) -> str:
    """去除代码行中的行内注释，注意避开字符串字面量。"""
    in_single_quote = False
    in_double_quote = False
    escape_next = False

    for i, ch in enumerate(line):
        if escape_next:
            escape_next = False
            continue
        if ch == "\\":
            escape_next = True
            continue
        if ch == "'" and not in_double_quote:
            in_single_quote = not in_single_quote
            continue
        if ch == '"' and not in_single_quote:
            in_double_quote = not in_double_quote
            continue
        if ch == "#" and not in_single_quote and not in_double_quote:
            return line[:i].rstrip()
        # 处理 // 注释（避开字符串）
        if ch == "/" and i + 1 < len(line) and line[i + 1] == "/":
            if not in_single_quote and not in_double_quote:
                return line[:i].rstrip()

    return line


def compress_search_result(content: str) -> tuple[str, str]:
    """搜索结果压缩。

    策略：
    1. 提取文件路径 + 匹配行摘要
    2. 合并同一文件的连续匹配
    3. 格式：path/file.py:10-15  |  def foo(...)

    Returns:
        (压缩后的内容, 策略名)
    """
    lines = content.split("\n")

    # 匹配 grep -rn 格式：path/file:line:content
    grep_pattern = re.compile(r"^([^:]+):(\d+):(.*)$")

    files: dict[str, list[tuple[int, str]]] = {}
    for line in lines:
        stripped = line.strip()
        m = grep_pattern.match(stripped)
        if m:
            filepath = m.group(1)
            lineno = int(m.group(2))
            text = m.group(3).strip()
            if filepath not in files:
                files[filepath] = []
            files[filepath].append((lineno, text))

    if not files:
        return content, "search_summary"

    result_parts = []
    for filepath in sorted(files.keys()):
        matches = sorted(files[filepath], key=lambda x: x[0])

        # 合并连续匹配
        merged = []
        current_group: list[tuple[int, str]] = [matches[0]]
        for m in matches[1:]:
            if m[0] <= current_group[-1][0] + SEARCH_MERGE_THRESHOLD:
                current_group.append(m)
            else:
                merged.append(current_group)
                current_group = [m]
        merged.append(current_group)

        for group in merged:
            start = group[0][0]
            end = group[-1][0]
            if start == end:
                line_range = str(start)
            else:
                line_range = f"{start}-{end}"

            # 最多取前 3 行内容摘要
            summaries = []
            for _, text in group[:3]:
                summaries.append(text[:80])
            summary = "  |  ".join(summaries)
            if len(group) > 3:
                summary += f"  |  ... (+{len(group) - 3} lines)"

            result_parts.append(f"{filepath}:{line_range}  |  {summary}")

    return "\n".join(result_parts), "search_summary"


def compress_text(content: str) -> tuple[str, str]:
    """通用文本压缩——HeadTail 策略。

    保留头 50% + 尾 25% 的内容，中间用省略标记替换。

    Returns:
        (压缩后的内容, 策略名)
    """
    lines = content.split("\n")
    total = len(lines)

    if total <= 5:
        return content, "headtail"

    head_count = max(1, int(total * HEADTAIL_HEAD_RATIO))
    tail_count = max(1, int(total * HEADTAIL_TAIL_RATIO))

    if head_count + tail_count >= total:
        return content, "headtail"

    head = lines[:head_count]
    tail = lines[-tail_count:]
    middle_omitted = total - head_count - tail_count

    result = "\n".join(head)
    result += f"\n... ({middle_omitted} lines omitted) ...\n"
    result += "\n".join(tail)

    return result, "headtail"


# =============================================================================
# 压缩器注册表
# =============================================================================

_CONTENT_COMPRESSORS: dict[str, object] = {
    "json": compress_json,
    "html": compress_html,
    "command": compress_command,
    "log": compress_log,
    "diff": compress_diff,
    "code": compress_code,
    "search_result": compress_search_result,
    "text": compress_text,
}

_CONTENT_STRATEGIES: dict[str, str] = {
    "json": "json_minifier",
    "html": "html_extract",
    "command": "command_summary",
    "log": "log_dedup",
    "diff": "diff_context",
    "code": "code_strip",
    "search_result": "search_summary",
    "text": "headtail",
}

# No-downgrade 规则适用的结构化类型
_STRUCTURED_TYPES = frozenset({
    "json", "html", "command", "log", "diff", "code", "search_result",
})


# =============================================================================
# PipelineCompressor 编排器
# =============================================================================

class PipelineCompressor:
    """Pipeline 内容类型感知压缩编排器。

    工作流程：
      内容类型检测（自动或指定）→ 选择专用压缩器 → 执行压缩 → 输出结果

    No-downgrade 规则（借鉴 Firefly）：
      结构化压缩（JSON/日志/代码等）的候选优先级高于截断——
      有可靠的压缩结果时，绝不退回到无脑截断。
    """

    def __init__(self, offload_dir: Path | None = None):
        """
        Args:
            offload_dir: 数据文件输出目录，默认为 data/tool-results/
        """
        self.offload_dir = offload_dir or DATA_RESULTS_DIR

    def compress(
        self,
        content: str,
        content_type: str | None = None,
    ) -> CompressResult:
        """执行内容感知压缩。

        Args:
            content: 原始内容
            content_type: 指定内容类型（可选），不指定则自动检测

        Returns:
            CompressResult 包含压缩结果和元数据
        """
        # === 空内容处理 ===
        if not content:
            return CompressResult(
                compressed=content,
                original_size=0,
                compressed_size=0,
                ratio=1.0,
                strategy="passthrough",
                content_type=content_type or "text",
            )

        original_size = len(content)

        # === 短内容跳过压缩 ===
        if original_size < SHORT_CONTENT_THRESHOLD:
            detected_type = content_type or detect_content_type(content)
            return CompressResult(
                compressed=content,
                original_size=original_size,
                compressed_size=original_size,
                ratio=1.0,
                strategy="passthrough",
                content_type=detected_type,
            )

        # === 检测内容类型 ===
        detected_type = content_type or detect_content_type(content)

        # === 选择压缩器 ===
        compressor_fn = _CONTENT_COMPRESSORS.get(detected_type, compress_text)

        # === 执行压缩 ===
        try:
            compressed, strategy = compressor_fn(content)  # type: ignore[call-arg]
        except Exception:
            logger.exception("内容压缩失败（type=%s），回退到原始内容", detected_type)
            return CompressResult(
                compressed=content,
                original_size=original_size,
                compressed_size=original_size,
                ratio=1.0,
                strategy="passthrough",
                content_type=detected_type,
            )

        compressed_size = len(compressed)
        ratio = compressed_size / original_size if original_size > 0 else 1.0

        # === No-downgrade 规则 ===
        # 对非结构化类型，如果压缩效果不好（ratio > 0.95），回退原始
        if detected_type not in _STRUCTURED_TYPES and ratio > INEFFECTIVE_COMPRESSION_RATIO:
            logger.debug(
                "压缩效果不佳（ratio=%.2f, type=%s），回退到原始内容",
                ratio,
                detected_type,
            )
            return CompressResult(
                compressed=content,
                original_size=original_size,
                compressed_size=original_size,
                ratio=1.0,
                strategy="passthrough",
                content_type=detected_type,
            )

        return CompressResult(
            compressed=compressed,
            original_size=original_size,
            compressed_size=compressed_size,
            ratio=ratio,
            strategy=strategy,
            content_type=detected_type,
        )

    def compress_with_notice(
        self,
        content: str,
        content_type: str | None = None,
        ref_id: str | None = None,
    ) -> str:
        """压缩并生成带压缩标记的输出。

        如果压缩后仍然超过阈值，将完整内容卸载到数据文件
        并生成 ref 引用标记。

        Args:
            content: 原始内容
            content_type: 指定内容类型
            ref_id: ref 标识符，不指定时自动生成

        Returns:
            压缩后的内容（含压缩标记）
        """
        result = self.compress(content, content_type)

        # 压缩有效：返回压缩内容 + 标记
        if result.strategy != "passthrough" and result.ratio < INEFFECTIVE_COMPRESSION_RATIO:
            return result.compressed + "\n" + result.compressed_notice

        # 压缩无效但内容较大（超过默认阈值的 10 倍），卸载到文件
        if len(content) > SHORT_CONTENT_THRESHOLD * 10:
            ref_id = ref_id or f"content_{len(content)}_{abs(hash(content)) % 10000}"
            file_path = self._offload(content, ref_id)
            notice = (
                f"<compressed: {result.ratio:.0%} via {result.strategy}, "
                f"ref(id): {file_path}>"
            )
            return result.compressed + "\n" + notice

        return result.compressed

    def _offload(self, content: str, ref_id: str) -> Path:
        """将完整内容卸载到数据文件。

        Args:
            content: 完整内容
            ref_id: 文件标识符

        Returns:
            写入的文件路径
        """
        self.offload_dir.mkdir(parents=True, exist_ok=True)
        file_path = self.offload_dir / f"{ref_id}.txt"
        file_path.write_text(content, encoding="utf-8")
        logger.info("内容已卸载到 %s（%d chars）", file_path, len(content))
        return file_path


# =============================================================================
# 便捷函数
# =============================================================================

_default_compressor = PipelineCompressor()


def compress(
    content: str,
    content_type: str | None = None,
) -> CompressResult:
    """便捷函数——使用默认 PipelineCompressor 进行压缩。

    Args:
        content: 原始内容
        content_type: 指定内容类型（可选），不指定则自动检测

    Returns:
        CompressResult
    """
    return _default_compressor.compress(content, content_type)
