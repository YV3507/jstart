#!/usr/bin/env python3
"""
插件行为验证工具 — 在隔离环境中测试插件的各钩子方法。

开发者无需启动完整 Agent 即可验证插件行为，
提前发现异常、超时或未预期的副作用。

功能：
  - 从路径加载插件（支持包格式和单模块格式）
  - 顺序测试 5 个钩子，模拟真实输入
  - 验证返回值、副作用（消息注入、参数修改）
  - 异常和超时检测
  - 可选只测指定钩子

用法（插件唯一位置：core/plugins/builtin/）：
    uv run python scripts/test_plugin.py core/plugins/builtin/my_plugin/
    uv run python scripts/test_plugin.py core/plugins/builtin/my_plugin/ --verbose
    uv run python scripts/test_plugin.py core/plugins/builtin/my_plugin/ --hook on_before_llm
    uv run python scripts/test_plugin.py core/plugins/builtin/my_plugin/ --timeout 3.0

返回码：
    0  — 全部通过
    1  — 部分失败或加载失败
"""

import argparse
import asyncio
import importlib
import importlib.util
import inspect
import sys
import time
from pathlib import Path
from typing import Any

# ── 项目路径 ────────────────────────────────────────────────────

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.plugins.base import AgentPlugin

# ═══════════════════════════════════════════════════════════════════
# 插件加载
# ═══════════════════════════════════════════════════════════════════

def load_plugin_from_path(plugin_path: str) -> AgentPlugin:
    """从路径加载插件，返回第一个 AgentPlugin 实例。

    Args:
        plugin_path: 插件目录或 .py 文件的路径

    Returns:
        插件实例

    Raises:
        FileNotFoundError: 路径不存在
        ValueError: 路径中未找到合法的插件类
        ImportError: 导入失败
    """
    path = Path(plugin_path).resolve()
    if not path.exists():
        raise FileNotFoundError(f"路径不存在: {path}")

    parent_dir = str(path.parent)
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)

    if path.is_dir():
        # 包格式：plugin_name/__init__.py
        init_file = path / "__init__.py"
        if not init_file.exists():
            raise FileNotFoundError(
                f"插件目录 {path} 中未找到 __init__.py"
            )
        module = _import_package(path)
    elif path.suffix == ".py":
        # 单文件格式：plugin_name.py
        module = _import_file(path)
    else:
        raise ValueError(f"不支持的文件类型: {path.suffix}")

    plugin = _find_plugin_in_module(module)
    if plugin is None:
        raise ValueError(
            f"在 {path} 中未找到 AgentPlugin 子类。"
            f" 请确保导出类并继承 AgentPlugin。"
        )
    return plugin


def _import_package(pkg_path: Path):
    """导入包（目录含 __init__.py）。"""
    parent = str(pkg_path.parent)
    if parent not in sys.path:
        sys.path.insert(0, parent)

    pkg_name = pkg_path.stem
    # 清除缓存确保重新加载
    if pkg_name in sys.modules:
        del sys.modules[pkg_name]
    return importlib.import_module(pkg_name)


def _import_file(filepath: Path):
    """导入单文件模块。"""
    module_name = filepath.stem
    if module_name in sys.modules:
        del sys.modules[module_name]

    spec = importlib.util.spec_from_file_location(module_name, filepath)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法加载模块: {filepath}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _find_plugin_in_module(module) -> AgentPlugin | None:
    """在模块中找到第一个 AgentPlugin 实例。"""
    for name in dir(module):
        obj = getattr(module, name)
        if (
            inspect.isclass(obj)
            and issubclass(obj, AgentPlugin)
            and obj is not AgentPlugin
        ):
            instance = obj()
            if not instance.name:
                instance.name = name.replace("Plugin", "").lower()
            return instance
    return None


# ═══════════════════════════════════════════════════════════════════
# 模拟输入数据
# ═══════════════════════════════════════════════════════════════════

def _make_sample_messages(with_history: bool = True) -> list[dict[str, Any]]:
    """构建模拟的消息序列。"""
    msgs = [
        {"role": "system", "content": "你是一个友好的助手。"},
        {"role": "user", "content": "今天天气怎么样？"},
    ]
    if with_history:
        msgs.append({"role": "assistant", "content": "当前晴朗，25°C。"})
        msgs.append({"role": "user", "content": "那明天呢？"})
    return msgs


def _make_sample_ctx(**extra) -> dict[str, Any]:
    """构建模拟的 ctx 上下文。"""
    ctx = {
        "conversation_id": "test_conv",
        "iteration": 1,
        "plugin_data": {},
    }
    ctx.update(extra)
    return ctx


# ═══════════════════════════════════════════════════════════════════
# 单钩子测试
# ═══════════════════════════════════════════════════════════════════

class HookResult:
    """单个钩子的测试结果。"""

    def __init__(self, hook_name: str):
        self.hook_name = hook_name
        self.passed = False
        self.duration: float = 0.0
        self.error: str | None = None
        self.detail: str = ""


async def test_after_compaction(plugin: AgentPlugin, timeout: float) -> HookResult:
    """测试 on_after_compaction。"""
    result = HookResult("on_after_compaction")
    try:
        messages = _make_sample_messages(with_history=True)
        ctx = _make_sample_ctx()
        before_count = len(messages)

        t0 = time.time()
        await asyncio.wait_for(
            plugin.on_after_compaction(messages, ctx), timeout=timeout
        )
        result.duration = time.time() - t0

        after_count = len(messages)
        if after_count != before_count:
            result.detail = f"消息数变化: {before_count} → {after_count}"
        else:
            result.detail = "未修改消息序列"
        result.passed = True
    except asyncio.TimeoutError:
        result.error = f"超时 ({timeout}s)"
    except Exception as e:
        result.error = f"异常: {e}"
    return result


async def test_before_llm(plugin: AgentPlugin, timeout: float) -> HookResult:
    """测试 on_before_llm。"""
    result = HookResult("on_before_llm")
    try:
        messages = _make_sample_messages(with_history=False)
        ctx = _make_sample_ctx()
        before_count = len(messages)

        t0 = time.time()
        await asyncio.wait_for(
            plugin.on_before_llm(messages, ctx), timeout=timeout
        )
        result.duration = time.time() - t0

        after_count = len(messages)
        if after_count > before_count:
            result.detail = f"注入了 {after_count - before_count} 条消息"
        elif after_count < before_count:
            result.detail = f"移除了 {before_count - after_count} 条消息"
        else:
            result.detail = "未修改消息序列"
        result.passed = True
    except asyncio.TimeoutError:
        result.error = f"超时 ({timeout}s)"
    except Exception as e:
        result.error = f"异常: {e}"
    return result


async def test_before_tool(plugin: AgentPlugin, timeout: float) -> HookResult:
    """测试 on_before_tool。"""
    result = HookResult("on_before_tool")
    try:
        arguments = {"query": "test", "max_results": 10}
        ctx = _make_sample_ctx()
        original = dict(arguments)

        t0 = time.time()
        await asyncio.wait_for(
            plugin.on_before_tool("search", arguments, ctx), timeout=timeout
        )
        result.duration = time.time() - t0

        if arguments != original:
            changed_keys = [
                k for k in arguments
                if k not in original or arguments[k] != original[k]
            ]
            result.detail = f"修改了参数: {', '.join(changed_keys)}"
        else:
            result.detail = "未修改参数"
        result.passed = True
    except asyncio.TimeoutError:
        result.error = f"超时 ({timeout}s)"
    except Exception as e:
        result.error = f"异常: {e}"
    return result


async def test_after_tool(plugin: AgentPlugin, timeout: float) -> HookResult:
    """测试 on_after_tool。"""
    result = HookResult("on_after_tool")
    try:
        original_result = "这是工具返回的原始结果，用于测试。"
        ctx = _make_sample_ctx()

        t0 = time.time()
        modified = await asyncio.wait_for(
            plugin.on_after_tool("search", original_result, ctx),
            timeout=timeout,
        )
        result.duration = time.time() - t0

        if modified is None:
            result.detail = "返回 None（使用原始结果）"
        elif modified == original_result:
            result.detail = "返回等同原始结果（内容未改变）"
        elif len(modified) != len(original_result):
            result.detail = (
                f"返回替换结果 (长度 {len(original_result)} → {len(modified)})"
            )
        else:
            result.detail = "返回替换结果（长度相同）"
        result.passed = True
    except asyncio.TimeoutError:
        result.error = f"超时 ({timeout}s)"
    except Exception as e:
        result.error = f"异常: {e}"
    return result


async def test_before_output(plugin: AgentPlugin, timeout: float) -> HookResult:
    """测试 on_before_output。"""
    result = HookResult("on_before_output")
    try:
        messages = [
            {"role": "assistant", "content": "这是最终回复。"},
        ]
        ctx = _make_sample_ctx(final_answer="这是最终回复。")
        before_content = messages[-1].get("content", "")

        t0 = time.time()
        await asyncio.wait_for(
            plugin.on_before_output(messages, ctx), timeout=timeout
        )
        result.duration = time.time() - t0

        after_content = messages[-1].get("content", "") if messages else ""
        if after_content != before_content:
            result.detail = f"修改了最终回复 (长度 {len(before_content)} → {len(after_content)})"
        else:
            result.detail = "未修改最终回复"
        result.passed = True
    except asyncio.TimeoutError:
        result.error = f"超时 ({timeout}s)"
    except Exception as e:
        result.error = f"异常: {e}"
    return result


# ═══════════════════════════════════════════════════════════════════
# 报告
# ═══════════════════════════════════════════════════════════════════

def print_report(
    plugin: AgentPlugin,
    results: list[HookResult],
    verbose: bool,
):
    """打印测试报告。"""
    total = len(results)
    passed = sum(1 for r in results if r.passed)

    print()
    print(f"=== 插件测试报告: {plugin.name} ===")
    print(f"  版本: {plugin.version}")
    print(f"  描述: {plugin.description or '（无描述）'}")
    print(f"  类型: {type(plugin).__name__}")
    print()

    # 检测哪些钩子被实际重写（非默认空实现）
    implemented = []
    for hook_name in [
        "on_after_compaction",
        "on_before_llm",
        "on_before_tool",
        "on_after_tool",
        "on_before_output",
    ]:
        method = getattr(type(plugin), hook_name, None)
        if method is not None:
            # 检查是否被重写（比较代码对象）
            base_method = getattr(AgentPlugin, hook_name, None)
            if base_method is None or method.__code__ is not base_method.__code__:
                implemented.append(hook_name)

    if implemented:
        print(f"  已实现的钩子: {', '.join(implemented)}")
    else:
        print("  警告: 未实现任何钩子（插件无实际功能）")
    print()

    for r in results:
        icon = "✓" if r.passed else "✗"
        dur = f"{r.duration:.3f}s" if r.duration >= 0.001 else "<0.001s"
        if r.passed:
            detail = f" — {r.detail}" if r.detail else ""
            if verbose:
                print(f"  {icon} {r.hook_name} ({dur}){detail}")
            else:
                print(f"  {icon} {r.hook_name} ({dur})")
        else:
            print(f"  {icon} {r.hook_name} ({dur}) — {r.error}")

    print()
    if passed == total:
        print(f"  结果: {passed}/{total} 通过 ✓")
    else:
        print(f"  结果: {passed}/{total} 通过 ({total - passed} 失败) ✗")
    print()


# ═══════════════════════════════════════════════════════════════════
# 主流程
# ═══════════════════════════════════════════════════════════════════

HOOK_TESTS = {
    "on_after_compaction": test_after_compaction,
    "on_before_llm": test_before_llm,
    "on_before_tool": test_before_tool,
    "on_after_tool": test_after_tool,
    "on_before_output": test_before_output,
}


def parse_args(argv: list[str]) -> argparse.Namespace:
    """解析命令行参数。

    Args:
        argv: 命令行参数列表（不含程序名）

    Returns:
        解析后的参数命名空间
    """
    parser = argparse.ArgumentParser(
        description="Agent 插件行为验证工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例：
  %(prog)s core/plugins/builtin/my_plugin/
  %(prog)s core/plugins/builtin/my_plugin/ --verbose
  %(prog)s core/plugins/builtin/my_plugin/ --hook on_before_llm
  %(prog)s core/plugins/builtin/my_plugin/ --timeout 3.0
        """,
    )
    parser.add_argument(
        "plugin_path",
        help="插件路径（core/plugins/builtin/ 下的插件包目录或 .py 模块）",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="显示详细输出（如消息注入详情）",
    )
    parser.add_argument(
        "--hook",
        choices=list(HOOK_TESTS.keys()),
        help="只测试指定的钩子（默认测试全部）",
    )
    parser.add_argument(
        "--timeout", "-t",
        type=float,
        default=5.0,
        help="每个钩子的超时秒数（默认 5.0）",
    )
    return parser.parse_args(argv[1:])


async def main_async(args: argparse.Namespace) -> int:
    """异步主流程。"""
    print(f"插件路径: {args.plugin_path}")

    # 加载插件
    try:
        plugin = load_plugin_from_path(args.plugin_path)
    except (FileNotFoundError, ValueError, ImportError) as e:
        print(f"错误: 加载插件失败 — {e}")
        return 1

    print(f"已加载: {plugin.name} v{plugin.version}")

    # 确定要测试的钩子
    hook_names = [args.hook] if args.hook else list(HOOK_TESTS.keys())

    # 执行测试
    results: list[HookResult] = []
    for hook_name in hook_names:
        test_func = HOOK_TESTS[hook_name]
        result = await test_func(plugin, args.timeout)
        results.append(result)

    # 输出报告
    print_report(plugin, results, verbose=args.verbose)

    # 返回码
    return 0 if all(r.passed for r in results) else 1


def main():
    """命令行入口：解析参数、运行钩子测试，并按测试结果设置退出码。"""
    args = parse_args(sys.argv)
    try:
        exit_code = asyncio.run(main_async(args))
    except KeyboardInterrupt:
        print("\n已取消")
        exit_code = 1
    except Exception as e:
        print(f"意外错误: {e}")
        exit_code = 1
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
